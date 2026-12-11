"""检测 MSVC 最新版本，并与 GitHub 上已发布的最新 Release 对比，判断是否需要重新构建。

用于 GitHub Actions 的每月例行检查（.github/workflows/release.yml 的 check job）。
核心逻辑复用 app.core.manifest.VSCatalog，无 GUI / 平台依赖，可在任何 runner 上运行。

输出（写入 $GITHUB_OUTPUT；非 CI 环境打印到 stdout）：
  updated    三态：true（有新版本）/ false（无更新）/ error（检查失败）
  msvc_full  最新 MSVC 完整版本号（如 14.42.34433）
  sdk_build  Windows SDK build 号（如 26100）

判定逻辑：
  1. 解析 VS 稳定通道清单（aka.ms/vs/stable/channel），取最新 MSVC 工具链包，
     以其包的 version 字段作为"清单组件版本"（前三段，如 14.52.37032）；
     注意它与包内实际工具链目录（如 14.52.37025）可能不同：
  2. Release tag 用的是**包内工具链版本**（用户 `cl` 能核对），因此比对不能看 tag，
     而是读 Release 备注里的机器可读标记 <!-- msvc-manifest: <清单组件版本> -->；
     历史 Release 没有该标记时，回退为把 tag 里的版本当作清单组件版本；
  3. 标准架构组合（x64,x86 / x64,arm64）里，凡该清单版本没有对应 Release 的即为
     "缺失组合"：清单版本 > 已发布最大版本时两个组合都缺；版本相同则只缺没发成功的
     那几个（失败重试/补建即依赖这一判断）；
  4. 有缺失 => updated=true，并把缺失组合以 JSON 数组写入 missing，供 workflow matrix 使用；
     全部齐备 => updated=false（不消耗 Windows runner）；
  5. 网络 / 清单解析 / 未知异常 => updated=error 并打印原因（不误判为"无更新"），
     同时以非零退出码结束，让 Actions 的 check job 标红，避免故障被静默掩盖。
"""

from __future__ import annotations

import json
import os
import re
import sys
import traceback
import urllib.error
import urllib.request
from pathlib import Path

# Windows 控制台默认编码可能是 cp1252/GBK，print 中文会抛 UnicodeEncodeError；
# 统一重配为 UTF-8（errors=replace 兜底）。虽然 check job 默认跑 ubuntu，
# 保持一致防御，避免未来换平台/本地调试踩坑。
for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is None:
        continue
    try:
        _reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

# 项目根（scripts/ 的上一级）加入 import 路径，复用 app.core 模块
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.common import USER_AGENT, version_key  # noqa: E402
from app.core.manifest import ManifestError, VSCatalog  # noqa: E402
from app.core.models import ALL_VS  # noqa: E402

TAG_PREFIX = "msvc-"  # Release tag 前缀，如 msvc-14.42.34433
API = "https://api.github.com"

# 自动发布的两个架构组合（与 .github/workflows/release.yml 的默认矩阵一致）
STANDARD_COMBOS = ("x64,x86", "x64,arm64")
# 早期 tag 没有架构后缀，等价于 x64,x86（兼容历史 Release）
LEGACY_COMBO = "x64,x86"
TAG_RE = re.compile(rf"^{TAG_PREFIX}(\d+(?:\.\d+)+)(?:-[a-z0-9_]+)?$", re.IGNORECASE)
# Release 备注里的清单组件版本标记：<!-- msvc-manifest: 14.52.37032 -->
MANIFEST_MARKER_RE = re.compile(r"<!--\s*msvc-manifest:\s*(\d+(?:\.\d+)+)\s*-->")


def emit(key: str, value: str):
    """写入 GITHUB_OUTPUT（CI）或打印（本地调试）。"""
    out = os.environ.get("GITHUB_OUTPUT")
    line = f"{key}={value}"
    if out:
        try:
            with open(out, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            print(line)
    else:
        print(line)


def latest_msvc_full(catalog: VSCatalog) -> str:
    """取清单中最新 MSVC 的完整版本号（如 14.42.34433），解析不到时回退两段号。"""
    display, pid = catalog.resolve_msvc("")
    pkg = catalog.package(pid)
    if pkg:
        raw = pkg.get("version") or ""
        digits = [seg for seg in raw.split(".") if seg.isdigit()]
        if digits:
            return ".".join(digits[:3])
    return display  # 防御：包 version 字段缺失时回退到两段显示版本


def latest_sdk_build(catalog: VSCatalog) -> str:
    """取清单中最新 Windows SDK 的 build 号（如 26100）。"""
    pid = catalog.resolve_sdk("")
    return pid.split(".")[-1]


def fetch_releases(repo: str, token: str) -> list[dict]:
    """拉取仓库 Release 列表（最近 100 个）。

    每月发布 1 个 release 的情况下，100 条上限可覆盖约 8 年，足够；
    若未来 release 数逼近上限，可改为按页遍历或改用 releases/latest。
    公开仓库匿名可读，CI 带上 token 以避免限流。
    """
    req = urllib.request.Request(
        f"{API}/repos/{repo}/releases?per_page=100",
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as res:
        return json.loads(res.read().decode("utf-8"))


def release_combo(release: dict) -> str:
    """Release tag 里的架构组合（x64_x86 → x64,x86）；无后缀的历史 tag 视为 x64,x86。"""
    tag = (release.get("tag_name") or "").strip()
    m = TAG_RE.match(tag)
    if not m:
        return ""
    suffix = tag[m.end(1) :].lstrip("-")
    return suffix.replace("_", ",") if suffix else LEGACY_COMBO


def manifest_version(release: dict) -> str:
    """Release 备注里的清单组件版本标记；历史 Release 无标记时回退到 tag 里的版本号。"""
    m = MANIFEST_MARKER_RE.search(release.get("body") or "")
    if m:
        return m.group(1)
    tag = (release.get("tag_name") or "").strip()
    tm = TAG_RE.match(tag)
    return tm.group(1) if tm else ""


def published_by_manifest(releases: list[dict]) -> dict[str, set[str]]:
    """清单组件版本 → 已发布的架构组合集合（无法解析的条目忽略）。"""
    if not isinstance(releases, list):
        # GitHub API 异常响应（如限流 403）是 dict 而非 list，显式报错而非裸崩
        raise RuntimeError(f"GitHub API 返回了非预期的响应类型: {type(releases).__name__}")
    published: dict[str, set[str]] = {}
    for rel in releases:
        if not isinstance(rel, dict):
            continue
        version = manifest_version(rel)
        combo = release_combo(rel)
        if version and combo:
            published.setdefault(version, set()).add(combo)
    return published


def missing_combos(
    version: str, published: dict[str, set[str]], combos=STANDARD_COMBOS
) -> list[str]:
    """该清单版本还缺哪些架构组合的 Release。

    按备注标记里的清单组件版本归组，与 tag 里的工具链版本无关。
    """
    have = published.get(version, set())
    return [combo for combo in combos if combo not in have]


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="检测 MSVC 版本更新（CI 用）")
    # 通道选项取自 models.ALL_VS（单一事实来源，与 workflow 的 inputs 保持一致）
    parser.add_argument(
        "--vs", default="latest", choices=list(ALL_VS), help="VS 通道（默认 latest）"
    )
    args = parser.parse_args(argv)

    try:
        catalog = VSCatalog(args.vs, preview=False)
        msvc_full = latest_msvc_full(catalog)
        sdk_build = latest_sdk_build(catalog)
    except (ManifestError, urllib.error.URLError) as exc:
        # 预期异常：清单获取/解析失败，信息清晰，不误判为"无更新"
        print(f"[check_update] 清单解析失败: {exc}", file=sys.stderr)
        emit("updated", "error")
        return 1  # 非零退出让 job 标红，避免每月 cron 静默失败
    except Exception:  # noqa: BLE001 —— 未知异常（如清单结构变化）打印完整堆栈
        traceback.print_exc()
        emit("updated", "error")
        return 1

    print(f"[check_update] 清单最新 MSVC v{msvc_full} / SDK build {sdk_build}")

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not repo:
        # 非 CI 环境（本地调试）：没有可对比的 Release，视为首次发布
        print("[check_update] 非 CI 环境（无 GITHUB_REPOSITORY），按首次发布处理")
        emit("updated", "true")
        emit("missing", json.dumps(list(STANDARD_COMBOS), ensure_ascii=False))
        emit("msvc_full", msvc_full)
        emit("sdk_build", sdk_build)
        return 0

    try:
        published = published_by_manifest(fetch_releases(repo, os.environ.get("GITHUB_TOKEN", "")))
    except (urllib.error.URLError, RuntimeError) as exc:
        print(f"[check_update] 查询 GitHub Releases 失败: {exc}", file=sys.stderr)
        emit("updated", "error")
        emit("msvc_full", msvc_full)
        emit("sdk_build", sdk_build)
        return 1  # 同上：非零退出，让故障可见
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        emit("updated", "error")
        emit("msvc_full", msvc_full)
        emit("sdk_build", sdk_build)
        return 1

    latest_published = max(published, key=version_key) if published else ""
    if latest_published:
        print(f"[check_update] 已发布最大清单版本: {latest_published}")

    # 计算该版本还缺哪些架构组合（失败重试 / 补建就靠这里）
    if not latest_published or version_key(msvc_full) > version_key(latest_published):
        missing = list(STANDARD_COMBOS)  # 新版本：两个组合都要构建
    elif version_key(msvc_full) < version_key(latest_published):
        missing = []  # 清单比已发布旧：不构建
    else:
        missing = missing_combos(msvc_full, published)

    if not missing:
        print("[check_update] 该版本的标准架构组合均已发布，无更新，跳过构建")
        emit("updated", "false")
        emit("missing", "[]")
        emit("msvc_full", msvc_full)
        emit("sdk_build", sdk_build)
        return 0

    print(f"[check_update] 需要构建的组合: {', '.join(missing)}")
    emit("updated", "true")
    emit("missing", json.dumps(missing, ensure_ascii=False))
    emit("msvc_full", msvc_full)
    emit("sdk_build", sdk_build)
    return 0


if __name__ == "__main__":
    sys.exit(main())
