"""CI 脚本：把刚发布的 Release 写进 README 顶部的「下载」表格。

由 .github/workflows/release.yml 在发布成功后调用；按目标架构分表更新，
写标记之间对应架构的表格，同 tag 重复执行结果不变，便于 CI 用 git diff
判断是否需要提交。

用法：
  python scripts/update_readme_releases.py --readme README.md \
      --tag msvc-14.51.36231 --sdk 28000 --size 152043520 \
      --date 2026/12/10 --vs latest --targets x64,x86
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 允许直接以脚本方式运行（与 check_update.py 相同的 sys.path 处理）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.readme import (  # noqa: E402
    DEFAULT_KEEP,
    DEFAULT_TARGETS,
    build_badge_json,
    build_row,
    tag_version,
    update_download_table,
)


def main() -> int:
    ap = argparse.ArgumentParser(description="更新 README 下载表格（保留最近 N 个版本）")
    ap.add_argument("--readme", required=True, help="README 路径")
    ap.add_argument("--tag", required=True, help="Release tag，如 msvc-14.51.36231-x64_x86")
    ap.add_argument("--sdk", required=True, help="Windows SDK build 号，如 28000")
    ap.add_argument("--size", required=True, type=int, help="归档字节数")
    ap.add_argument("--date", required=True, help="打包日期，如 2026/12/10")
    ap.add_argument("--vs", default="", help="VS 通道（latest/2026/2022），仅用于兜底推断")
    ap.add_argument(
        "--targets",
        default=DEFAULT_TARGETS,
        help=f"目标架构组合，如 x64,x86（默认 {DEFAULT_TARGETS}）",
    )
    ap.add_argument("--keep", type=int, default=DEFAULT_KEEP)
    ap.add_argument(
        "--known-tags",
        default="",
        help="仓库中实际存在的 Release tag（逗号分隔）；提供后剔除死链行",
    )
    ap.add_argument(
        "--badge",
        default="",
        help="徽章 JSON 路径；提供后写入纯版本号，供 shields endpoint 徽章读取",
    )
    args = ap.parse_args()

    path = Path(args.readme)
    text = path.read_text(encoding="utf-8")
    row = build_row(args.tag, args.sdk, args.size, args.date, args.vs, args.targets)
    known = {t.strip() for t in args.known_tags.split(",") if t.strip()} or None
    try:
        updated = update_download_table(
            text, row, targets=args.targets, keep=args.keep, known_tags=known
        )
    except Exception as exc:  # noqa: BLE001 —— CLI 边界：打印可读错误并返回非 0
        print(f"[readme] 更新失败: {exc}", file=sys.stderr)
        return 1

    if args.badge:
        badge = Path(args.badge)
        wanted = build_badge_json(tag_version(args.tag))
        current = badge.read_text(encoding="utf-8") if badge.exists() else ""
        if current != wanted:
            badge.parent.mkdir(parents=True, exist_ok=True)
            badge.write_text(wanted, encoding="utf-8")
            print(f"[readme] 已更新徽章: {badge} → {tag_version(args.tag)}")

    if updated == text:
        print("[readme] 表格已是目标状态，无需修改")
        return 0
    path.write_text(updated, encoding="utf-8")
    print(f"[readme] 已更新下载表格: {row}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
