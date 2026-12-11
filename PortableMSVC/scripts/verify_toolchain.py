"""产物自检：验证生成的便携工具链能真正编译、构建与签名。

只依赖标准库，供 build_headless.py（--verify）与 CI 复用。检查项：

1. 每个目标架构：``setup_<arch>.bat`` 能设置环境，且 ``cl.exe`` 指向工具链内；
2. 用 ``cl`` 编译并运行 hello.cpp（arm64 目标只编译不运行，宿主无法执行）；
3. CMake + Ninja 能配置并构建同一个 hello（仅在选了 x64/x86 目标时执行）；
4. ``signtool`` 与 ``nmake`` 可正常调用。

任一检查失败抛 VerifyError；main() 返回非 0，避免把不可用产物发出去。

实现细节：临时批处理只包含 ASCII 文本，工具链路径通过环境变量 ``PM_ROOT``
传入（Windows 环境块是 Unicode，含中文/空格的路径不会在 bat 里被编码破坏）。

用法：
  python scripts/verify_toolchain.py --dir output/x64_x86/PortableMSVC --targets x64,x86
"""

from __future__ import annotations

import argparse
import locale
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Optional

# Windows 控制台默认编码可能是 cp1252/GBK，print 中文会抛 UnicodeEncodeError；
# 与 build_headless.py 保持一致，统一重配为 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is None:
        continue
    try:
        _reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

LogCallback = Callable[[str], None]

# 单步超时（秒）：编译与 CMake 构建在 CI 机器上通常几秒，留足余量
STEP_TIMEOUT = 600

HELLO_SOURCE = """#include <cstdio>
int main() {
    std::puts("portable-msvc-verify-ok");
    return 0;
}
"""

CMAKE_LISTS = """cmake_minimum_required(VERSION 3.20)
project(portable_msvc_verify CXX)
add_executable(hello hello.cpp)
"""


class VerifyError(Exception):
    """产物自检失败。"""


def _read_text(path: Path) -> str:
    """读取命令行工具写出的日志：优先 UTF-8，其次系统编码，最后兜底。"""
    data = path.read_bytes()
    for enc in ("utf-8", locale.getpreferredencoding(False), "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _tail(text: str, limit: int = 2000) -> str:
    text = text.strip()
    return text if len(text) <= limit else "…" + text[-limit:]


def _run(
    cmd: list[str],
    cwd: Path,
    timeout: float = STEP_TIMEOUT,
    env: Optional[dict[str, str]] = None,
) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise VerifyError(f"命令执行超时（>{timeout:.0f}s）: {cmd[0]}") from exc
    except OSError as exc:
        raise VerifyError(f"无法启动命令 {cmd[0]}: {exc}") from exc
    return proc.returncode, proc.stdout or ""


def _write_bat(path: Path, lines: list[str]) -> None:
    """按 cmd 的要求以 CRLF + ASCII 写出临时批处理（路径经环境变量传入）。"""
    path.write_text("\r\n".join(lines) + "\r\n", encoding="ascii", newline="")


def _check_where(work: Path, filename: str, root: Path, tool: str) -> None:
    """校验 where 输出：首个命中必须位于工具链目录内。"""
    path_file = work / filename
    if not path_file.exists():
        raise VerifyError(f"PATH 中找不到 {tool}（{filename} 未生成）")
    lines = [ln.strip() for ln in _read_text(path_file).splitlines() if ln.strip()]
    if not lines:
        raise VerifyError(f"PATH 中找不到 {tool}")
    found = Path(lines[0])
    try:
        inside = found.resolve().is_relative_to(root.resolve())
    except OSError:
        inside = False
    if not inside:
        raise VerifyError(f"{tool} 未指向工具链目录（实际找到 {found}）")


def _target_wrapper(target: str, run_exe: bool, with_cmake: bool) -> list[str]:
    """生成单个目标架构的验证脚本（相对路径，纯 ASCII）。

    注意：setup 脚本末尾的 errorlevel 不可靠（最后一条命令可能是 timeout/find），
    因此不判断 call 的返回值，而是用 ``where cl`` 的实际路径来确认环境生效。
    """
    lines = [
        "@echo off",
        "setlocal",
        'call "%PM_ROOT%\\setup_' + target + '.bat" >nul 2>&1',
        "rem environment is validated by the actual where-cl path, not by errorlevel",
        f"where cl > where_cl_{target}.txt 2>nul",
        f"where signtool > where_signtool_{target}.txt 2>nul",
        f"cl /nologo /EHsc /W4 hello.cpp /Fe:hello_{target}.exe > cl_{target}.log 2>&1",
        "if errorlevel 1 exit /b 21",
    ]
    if run_exe:
        lines += [
            f'"hello_{target}.exe" > run_{target}.log 2>&1',
            "if errorlevel 1 exit /b 22",
        ]
    lines += [
        f"signtool /? > signtool_{target}.log 2>&1",
        "if errorlevel 1 exit /b 30",
        f"nmake /? > nmake_{target}.log 2>&1",
        "if errorlevel 1 exit /b 31",
    ]
    if with_cmake:
        lines += [
            "where cmake > where_cmake.txt 2>nul",
            "where ninja > where_ninja.txt 2>nul",
            "cmake -G Ninja -S cmake -B cmake\\build > cmake_configure.log 2>&1",
            "if errorlevel 1 exit /b 40",
            "cmake --build cmake\\build >> cmake_build.log 2>&1",
            "if errorlevel 1 exit /b 41",
        ]
    lines.append("exit /b 0")
    return lines


_FAIL_HINTS = {
    21: ("cl 编译失败", "cl_{target}.log"),
    22: ("生成的 exe 运行失败", "run_{target}.log"),
    30: ("signtool 无法调用", "signtool_{target}.log"),
    31: ("nmake 无法调用", "nmake_{target}.log"),
    40: ("CMake 配置失败", "cmake_configure.log"),
    41: ("CMake/Ninja 构建失败", "cmake_build.log"),
}


def verify_toolchain(
    root: Path,
    host: str = "x64",
    targets: Optional[list[str]] = None,
    on_log: Optional[LogCallback] = None,
) -> None:
    """对工具链目录做可用性自检；失败抛 VerifyError。"""
    log = on_log or (lambda _msg: None)
    root = Path(root).resolve()
    targets = targets or ["x64", "x86"]

    if sys.platform != "win32":
        raise VerifyError("产物自检仅支持在 Windows 上运行")
    if not root.is_dir():
        raise VerifyError(f"工具链目录不存在: {root}")

    msvc_dir = root / "VC" / "Tools" / "MSVC"
    if not msvc_dir.is_dir() or not any(p.is_dir() for p in msvc_dir.glob("*")):
        raise VerifyError(f"工具链目录缺少 MSVC 编译器: {msvc_dir}")

    work = Path(tempfile.mkdtemp(prefix="portablemsvc-verify-"))
    try:
        (work / "hello.cpp").write_text(HELLO_SOURCE, encoding="utf-8")
        (work / "cmake").mkdir()
        (work / "cmake" / "hello.cpp").write_text(HELLO_SOURCE, encoding="utf-8")
        (work / "cmake" / "CMakeLists.txt").write_text(CMAKE_LISTS, encoding="utf-8")

        # CMake/Ninja 只在 x64/x86 目标上验证：arm64 交叉构建的参数因 CMake 版本而异，
        # 不把它变成发布阻塞项（编译器本身仍逐目标验证）。
        cmake_target = next((t for t in targets if t in ("x64", "x86")), None)
        if cmake_target is None:
            log("[verify] 未选择 x64/x86 目标，跳过 CMake/Ninja 检查")

        env = dict(os.environ)
        env["PM_ROOT"] = str(root)

        for target in targets:
            setup_bat = root / f"setup_{target}.bat"
            if not setup_bat.is_file():
                raise VerifyError(f"缺少环境脚本: {setup_bat.name}")
            log(f"[verify] 检查目标架构 {target} …")
            run_exe = target != "arm64" and host == "x64"
            with_cmake = cmake_target == target
            wrapper = work / f"verify_{target}.bat"
            _write_bat(wrapper, _target_wrapper(target, run_exe, with_cmake))

            rc, output = _run(["cmd", "/d", "/c", wrapper.name], work, env=env)
            if rc != 0:
                hint, log_name = _FAIL_HINTS.get(rc, ("未知失败", ""))
                detail = ""
                log_path = work / log_name.format(target=target)
                if log_name and log_path.exists():
                    detail = _tail(_read_text(log_path))
                raise VerifyError(
                    f"{target}: {hint}（exit={rc}）"
                    + (f"\n{detail}" if detail else "")
                    + (f"\n{_tail(output)}" if output.strip() else "")
                )

            _check_where(work, f"where_cl_{target}.txt", root, "cl")
            if with_cmake:
                _check_where(work, "where_cmake.txt", root, "cmake")
                _check_where(work, "where_ninja.txt", root, "ninja")
            log(
                f"[verify] {target}: cl 编译通过"
                + ("，exe 运行通过" if run_exe else "（交叉目标，跳过运行）")
            )

        log("[verify] 全部检查通过")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="验证便携工具链可编译、可构建、可签名")
    parser.add_argument("--dir", required=True, help="工具链根目录（含 setup_<arch>.bat）")
    parser.add_argument("--host", default="x64", choices=["x64", "x86", "arm64"])
    parser.add_argument("--targets", default="x64,x86", help="逗号分隔，如 x64,x86")
    args = parser.parse_args(argv)

    targets = [t.strip() for t in args.targets.split(",") if t.strip()]
    if not targets:
        print("[verify] 至少需要一个目标架构", file=sys.stderr)
        return 2

    try:
        verify_toolchain(Path(args.dir), host=args.host, targets=targets, on_log=print)
    except VerifyError as exc:
        print(f"[verify] 失败: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
