"""把 CI 各项检查的结果汇总到 GitHub Actions 的运行摘要（Step Summary）。

由 .github/workflows/test.yml 在最后一步调用：
  uv run --no-sync python scripts/ci_report.py >> "$GITHUB_STEP_SUMMARY"

输入：
- 环境变量 RUFF / RUFF_FORMAT / MYPY / UNITTEST / COVERAGE：对应步骤的 outcome
  （success / failure / skipped / cancelled）；
- 当前目录下的日志文件：ruff.log / ruff-format.log / mypy.log / unittest.log /
  coverage.log（各步骤用 tee/重定向生成，失败时也保留输出）。

输出：Markdown 摘要（表格 + 失败项日志尾部）。任一检查未通过时返回 1，让 job 失败。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Optional

# Windows 控制台默认编码可能不是 UTF-8；与其它脚本保持一致
for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is None:
        continue
    try:
        _reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

# (展示名, outcome 环境变量, 日志文件名)
CHECKS = (
    ("ruff lint", "RUFF", "ruff.log"),
    ("ruff format", "RUFF_FORMAT", "ruff-format.log"),
    ("mypy", "MYPY", "mypy.log"),
    ("单元测试", "UNITTEST", "unittest.log"),
    ("覆盖率门禁", "COVERAGE", "coverage.log"),
)

_RAN_RE = re.compile(r"^Ran (\d+) tests?", re.MULTILINE)
_OK_RE = re.compile(r"^(OK|FAILED)(?:\s*\((.*)\))?\s*$", re.MULTILINE)


def _read_log(directory: Path, name: str) -> str:
    path = directory / name
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _tail(text: str, limit: int = 80) -> str:
    lines = text.rstrip().splitlines()
    return "\n".join(lines[-limit:])


def _label(outcome: str) -> str:
    if outcome == "success":
        return "通过"
    if outcome == "skipped":
        return "未执行"
    return "失败"


def _unittest_detail(log: str) -> str:
    """从 unittest 输出里提取用例数、跳过数与失败用例名。"""
    if not log:
        return ""
    parts: list[str] = []
    ran = _RAN_RE.search(log)
    status = _OK_RE.search(log)
    if ran:
        parts.append(f"Ran {ran.group(1)} tests")
    if status:
        parts.append(status.group(0).strip())
    names = [line.strip() for line in log.splitlines() if line.startswith(("FAIL:", "ERROR:"))]
    if names:
        parts.append("问题用例：" + "；".join(names[:10]))
    return "，".join(parts)


def _coverage_detail(log: str) -> str:
    for line in log.splitlines():
        if line.strip().startswith("TOTAL"):
            return " ".join(line.split())
    return ""


def _details(title: str, log: str, limit: int = 80) -> list[str]:
    body = _tail(log, limit)
    if not body:
        return []
    return [
        f"<details><summary>{title}</summary>",
        "",
        "```text",
        body,
        "```",
        "",
        "</details>",
        "",
    ]


def build_report(directory: Path) -> tuple[str, bool]:
    """返回 (Markdown 文本, 是否全部通过)。"""
    rows: list[str] = []
    sections: list[str] = []
    failed: list[str] = []

    for name, env_key, log_name in CHECKS:
        outcome = os.environ.get(env_key, "skipped")
        log = _read_log(directory, log_name)
        label = _label(outcome)
        detail = ""
        if name == "单元测试":
            detail = _unittest_detail(log)
        elif name == "覆盖率门禁":
            detail = _coverage_detail(log)
        cell = label + (f"（{detail}）" if detail else "")
        rows.append(f"| {name} | {cell} |")
        if outcome != "success":
            failed.append(name)
            sections.extend(_details(f"{name} 输出（尾部）", log))

    lines = [
        "## 测试与静态检查结果",
        "",
        "| 检查项 | 结果 |",
        "|---|---|",
        *rows,
        "",
    ]
    if failed:
        lines.append("**结论**：失败项 " + "、".join(failed))
    else:
        lines.append("**结论**：全部通过")
    lines.append("")
    lines.extend(sections)
    return "\n".join(lines), not failed


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="生成 CI 运行摘要")
    parser.add_argument("--dir", default=".", help="日志所在目录（默认当前目录）")
    args = parser.parse_args(argv)

    report, ok = build_report(Path(args.dir))
    print(report)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
