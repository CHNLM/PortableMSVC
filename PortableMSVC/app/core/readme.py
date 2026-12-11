"""README 顶部「下载」表格的生成与更新（供 CI 在发版后自动同步）。

按目标架构拆成两张表（x64+x86 / x64+arm64），每张表只保留最近 keep 个版本；
版本不足时对应行留空，绝不用别的版本或架构填充。表格用 HTML 注释标记定位，
只替换标记之间的内容，README 其余部分保持不动：

    <!-- releases-table:x64_x86:start -->
    **x64 + x86**

    | VC | Windows SDK | ... |
    <!-- releases-table:x64_x86:end -->

同一 tag 的行会被新行替换而不是追加，因此重复执行是幂等的。
"""

from __future__ import annotations

import json
import re

from .common import version_key

# 两个标准架构组合，各自一张表；其它组合按是否含 arm64 归入其中一张
TABLE_COMBOS = ("x64,x86", "x64,arm64")
DEFAULT_KEEP = 3  # 每张表保留的版本数
DEFAULT_TARGETS = "x64,x86"
TABLE_HEADER = "| VC | Windows SDK | Visual Studio | 架构 | 体积 | 打包日期 | 下载 |"
TABLE_DIVIDER = "|---|---|---|---|---|---|---|"

_TAG_RE = re.compile(r"/releases/tag/([^)\s]+)")


def _split_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def table_combo(targets: str) -> str:
    """把任意目标组合归到两张标准表之一（含 arm64 的归 arm64 表，其余归 x86 表）。"""
    items = [t.strip() for t in targets.replace(" ", ",").split(",") if t.strip()]
    return "x64,arm64" if "arm64" in items else "x64,x86"


def table_markers(combo: str) -> tuple[str, str]:
    """组合 → 该表格的起止标记（x64,x86 → releases-table:x64_x86）。"""
    slug = combo.replace(",", "_")
    return f"<!-- releases-table:{slug}:start -->", f"<!-- releases-table:{slug}:end -->"


class ReadmeTableError(Exception):
    """README 中缺少表格标记，无法定位替换范围。"""


def format_size(num_bytes: int) -> str:
    """字节数 → 表格中的体积（MiB，取整）。"""
    return f"{max(int(num_bytes), 0) / (1024 * 1024):.0f} MB"


def format_targets(targets: str) -> str:
    """目标架构组合 → 表格中的展示形式（"x64,x86" → "x64 + x86"）。"""
    items = [t.strip() for t in targets.replace(" ", ",").split(",") if t.strip()]
    return " + ".join(items) if items else format_targets(DEFAULT_TARGETS)


def vs_display_name(msvc_version: str, channel: str = "") -> str:
    """按 MSVC 主次版本推断对应的 Visual Studio 名称。

    14.2x → VS2019，14.3x / 14.4x → VS2022，14.5x 及以上 → VS2026；
    版本号无法解析时回退到通道名。用版本号而非通道名判断，是因为自动发布
    通常走 latest 通道，拿不到 "2026" / "2022" 这样的具体名称。
    """
    parts = msvc_version.split(".")
    if len(parts) >= 2 and parts[0] == "14" and parts[1].isdigit():
        minor = int(parts[1])
        if minor >= 50:
            return "Visual Studio 2026"
        if minor >= 30:
            return "Visual Studio 2022"
        return "Visual Studio 2019"
    if channel and channel != "latest":
        return f"Visual Studio {channel}"
    return "Visual Studio"


def build_row(
    tag: str,
    sdk_build: str,
    size_bytes: int,
    date: str,
    channel: str = "",
    targets: str = DEFAULT_TARGETS,
) -> str:
    """生成一行表格（列顺序与 TABLE_HEADER 一致）。

    tag 可能带架构后缀（msvc-14.51.36231-x64_arm64），VC 列只展示版本号部分。
    """
    version = tag.removeprefix("msvc-").split("-")[0]
    return (
        f"| v{version} | v10.0.{sdk_build} | {vs_display_name(version, channel)}"
        f" | {format_targets(targets)} | {format_size(size_bytes)} | {date}"
        f" | [.7z](../../releases/tag/{tag}) |"
    )


def row_tag(line: str) -> str:
    """取表格行末列链接中的 Release tag（无链接时为空串）。"""
    cells = _split_cells(line)
    match = _TAG_RE.search(cells[-1]) if cells else None
    return match.group(1) if match else ""


def tag_version(tag: str) -> str:
    """Release tag → 版本号（msvc-14.52.37025-x64_x86 → 14.52.37025）。"""
    return tag.removeprefix("msvc-").split("-")[0]


def build_badge_json(version: str, label: str = "release", color: str = "2ea043") -> str:
    """生成 shields.io endpoint 徽章 JSON（纯版本号，不带 tag 前缀与架构后缀）。

    直接使用 github/v/release 徽章只能显示最新 Release 的 tag，而每个版本会
    发两个 tag（x64_x86 / x64_arm64），徽章会在两者间漂移且带架构噪音；
    改为由 CI 在发版时写入本 JSON，徽章只展示版本号本身。
    """
    payload = {"schemaVersion": 1, "label": label, "message": version, "color": color}
    return json.dumps(payload, ensure_ascii=False) + "\n"


def empty_row(columns: int) -> str:
    """占位空行：列数与表头一致，所有单元格留空（用于释放不足时占位）。"""
    return "|" + "|".join(["  "] * max(columns, 1)) + "|"


def _table_head(block: str, combo: str) -> tuple[str, str, str]:
    """取标记区间内的表标题、表头与分隔行（中/英等语言版本保持各自原样）。"""
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    label = lines[0] if lines and not lines[0].startswith("|") else f"**{format_targets(combo)}**"
    table_lines = [ln for ln in lines if ln.startswith("|")]
    header = table_lines[0] if table_lines else TABLE_HEADER
    divider = table_lines[1] if len(table_lines) > 1 else TABLE_DIVIDER
    return label, header, divider


def _data_rows(block: str, header: str) -> list[str]:
    """从表格块中取出数据行（跳过表头、分隔行、占位空行与列数不符的旧格式行）。"""
    columns = len(_split_cells(header))
    rows = []
    for raw in block.splitlines():
        line = raw.strip()
        if not line.startswith("|") or set(line) <= set("|- "):
            continue
        if line == header:  # 表头
            continue
        cells = _split_cells(line)
        if len(cells) != columns:
            continue
        if not any(cells):  # 占位空行（tab 等空白字符未被上一条件过滤时兜底）
            continue  # pragma: no cover
        rows.append(line)
    return rows


def update_download_table(
    text: str,
    new_row: str,
    targets: str = DEFAULT_TARGETS,
    keep: int = DEFAULT_KEEP,
    known_tags: set[str] | None = None,
) -> str:
    """把 new_row 写入对应架构的表格，按版本倒序排列并只保留前 keep 个版本。

    - 只改动 targets 所属的那张表，另一张表原样保留；
    - known_tags 非空时，链接指向不存在 Release 的行会被剔除（避免死链）；
    - 实际版本不足 keep 个时补空行占位，不做任何填充；
    - 表标题、表头与分隔行沿用 README 中已有的写法（中/英各自保持自己的语言）；
      标记缺失时抛 ReadmeTableError（宁可报错也不静默写坏 README）。
    """
    combo = table_combo(targets)
    start, end = table_markers(combo)
    if start not in text or end not in text:
        raise ReadmeTableError(f"README 中缺少表格标记 {start} / {end}")
    head, rest = text.split(start, 1)
    block, tail = rest.split(end, 1)

    label, header, divider = _table_head(block, combo)
    columns = len(_split_cells(header))
    new_tag = row_tag(new_row)

    rows = [r for r in _data_rows(block, header) if row_tag(r)]
    if known_tags is not None:
        rows = [r for r in rows if row_tag(r) in known_tags]
    if new_tag:
        rows = [r for r in rows if row_tag(r) != new_tag]
        rows.append(new_row)
    # 表格展示「最新 N 个版本」：按版本号倒序，避免依赖发布先后顺序
    rows.sort(key=lambda r: version_key(tag_version(row_tag(r))), reverse=True)

    keep = max(int(keep), 1)
    rows = rows[:keep]
    rows += [empty_row(columns)] * (keep - len(rows))

    table = "\n".join([label, "", header, divider, *rows])
    return f"{head}{start}\n{table}\n{end}{tail}"
