"""pipeline 模块 P0 修复回归测试。

覆盖：
- _prepare_output：重复执行前旧工具链目录备份、新目录重建；
- _download_sdk：cab 以清单 payloads 为权威来源下载，MSI 引用交叉校验，
  清单缺失的引用降级跳过，且无 cab 时中断报错。
"""

from __future__ import annotations

import base64
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core import pipeline as pipeline_mod
from app.core.models import CancelledError, PipelineConfig
from app.core.pipeline import Pipeline


def _make_pipeline(tmp: Path) -> Pipeline:
    cfg = PipelineConfig(output_dir=tmp, targets=["x64"])
    return Pipeline(cfg)


class PrepareOutputTest(unittest.TestCase):
    """P0-2：重复执行不清理旧目录 → 备份重建。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_p0_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_existing_dir_creates(self):
        p = _make_pipeline(self.tmp)
        p._prepare_output()
        self.assertTrue(p.msvc_dir.is_dir())
        self.assertEqual(list(self.tmp.glob("PortableMSVC.bak-*")), [])

    def test_existing_dir_backed_up(self):
        p = _make_pipeline(self.tmp)
        p.msvc_dir.mkdir(parents=True)
        (p.msvc_dir / "stale.txt").write_text("old-content")
        p._prepare_output()
        # 旧目录被整体备份，内容保留
        backups = list(self.tmp.glob("PortableMSVC.bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "stale.txt").read_text(), "old-content")
        # 新目录已重建且为空
        self.assertTrue(p.msvc_dir.is_dir())
        self.assertEqual(list(p.msvc_dir.iterdir()), [])

    def test_twice_yields_two_backups(self):
        """连续两次 _prepare_output 应各生成一个备份，不互相覆盖。"""
        p = _make_pipeline(self.tmp)
        p.msvc_dir.mkdir(parents=True)
        (p.msvc_dir / "a.txt").write_text("1")
        p._prepare_output()
        (p.msvc_dir / "b.txt").write_text("2")
        p._prepare_output()
        backups = sorted(self.tmp.glob("PortableMSVC.bak-*"))
        self.assertEqual(len(backups), 2)
        self.assertEqual((backups[0] / "a.txt").read_text(), "1")
        self.assertEqual((backups[1] / "b.txt").read_text(), "2")

    def test_third_run_keeps_only_latest_two(self):
        """P2-5：第三次执行时清理最旧备份，只保留最近 2 份。"""
        p = _make_pipeline(self.tmp)
        p.msvc_dir.mkdir(parents=True)
        (p.msvc_dir / "a.txt").write_text("1")
        p._prepare_output()
        (p.msvc_dir / "b.txt").write_text("2")
        p._prepare_output()
        (p.msvc_dir / "c.txt").write_text("3")
        p._prepare_output()
        backups = sorted(self.tmp.glob("PortableMSVC.bak-*"))
        self.assertEqual(len(backups), 2, f"应只保留 2 份备份: {backups}")
        # 最新备份包含第三次的内容
        latest = max(backups, key=lambda b: b.stat().st_mtime)
        self.assertEqual((latest / "c.txt").read_text(), "3")

    def test_downloads_dir_untouched(self):
        """备份只影响工具链目录，downloads 缓存保留（断点续传）。"""
        p = _make_pipeline(self.tmp)
        p.msvc_dir.mkdir(parents=True)
        p.downloads_dir.mkdir(parents=True)
        (p.downloads_dir / "cache.part").write_bytes(b"x")
        p._prepare_output()
        self.assertTrue((p.downloads_dir / "cache.part").exists())

    def test_refuses_project_source_dir(self):
        """安全阀：<输出>/PortableMSVC 若指向项目源码，必须拒绝而非备份重建。"""
        p = _make_pipeline(self.tmp)
        src = p.msvc_dir
        (src / "app" / "core").mkdir(parents=True)
        (src / "app" / "core" / "pipeline.py").write_text("# source")
        with self.assertRaises(RuntimeError):
            p._prepare_output()
        self.assertTrue((src / "app" / "core" / "pipeline.py").exists(), "源码目录不得被搬走或清空")


# ------------------------------------------------------------------ SDK cab 下载

SDK_PKG = {
    "dependencies": {},
    "payloads": [
        {
            "fileName": "Installers/Windows SDK for Windows Store Apps Tools-x86_en-us.msi",
            "url": "https://x/1.msi",
            "sha256": "a" * 64,
        },
        {"fileName": "Installers/sdk_cab1.cab", "url": "https://x/c1", "sha256": "b" * 64},
        {"fileName": "Installers/sdk_cab2.cab", "url": "https://x/c2", "sha256": "c" * 64},
    ],
}


class _FakeCatalog:
    def __init__(self, pkg: dict, extras: dict | None = None):
        self._pkg = pkg
        self._extras = extras or {}

    def package(self, pid, lang=None):
        return self._pkg

    def find_payload(self, pid, name_contains):
        needle = name_contains.lower()
        for payload in self._extras.get(pid, []):
            if needle in payload["fileName"].lower():
                return payload
        return None


class SdkCabDownloadTest(unittest.TestCase):
    """P0-1：cab 以清单 payloads 为权威来源，MSI 引用仅交叉校验。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_p0_"))
        self.p = _make_pipeline(self.tmp)
        self.p._prepare_output()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cabs_from_manifest_downloaded(self):
        """清单中的 cab payload 全部下载；MSI 引用但清单缺失者跳过并告警。"""
        downloaded: list[str] = []

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            downloaded.append(dest.name)
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch(
                "app.core.pipeline.get_msi_cabs", return_value=["sdk_cab2.cab", "ghost.cab"]
            ),
            mock.patch("app.core.pipeline.extract_msi"),
            mock.patch("app.core.pipeline.move_windows_kits_up"),
        ):
            self.p._download_sdk(_FakeCatalog(SDK_PKG), "sdk")

        self.assertIn("sdk_cab1.cab", downloaded)
        self.assertIn("sdk_cab2.cab", downloaded)
        self.assertNotIn("ghost.cab", downloaded)  # 清单缺失 → 跳过
        self.assertIn("Windows SDK for Windows Store Apps Tools-x86_en-us.msi", downloaded)

    def test_msi_scan_failure_does_not_break_cab_download(self):
        """即使 get_msi_cabs 提取失败（返回空），清单枚举仍能拿到全部 cab。"""
        downloaded: list[str] = []

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            downloaded.append(dest.name)
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch("app.core.pipeline.get_msi_cabs", return_value=[]),
            mock.patch("app.core.pipeline.extract_msi"),
            mock.patch("app.core.pipeline.move_windows_kits_up"),
        ):
            self.p._download_sdk(_FakeCatalog(SDK_PKG), "sdk")

        self.assertIn("sdk_cab1.cab", downloaded)
        self.assertIn("sdk_cab2.cab", downloaded)

    def test_no_cab_in_manifest_raises(self):
        """清单与 MSI 都找不到任何 cab 时中断，而不是静默继续产生残缺 SDK。"""
        pkg_no_cab = {
            "dependencies": {},
            "payloads": [
                {"fileName": "Installers/foo.msi", "url": "u", "sha256": "a" * 64},
            ],
        }
        with (
            mock.patch("app.core.pipeline.download_to_file"),
            mock.patch("app.core.pipeline.get_msi_cabs", return_value=[]),
        ):
            with self.assertRaises(RuntimeError):
                self.p._download_sdk(_FakeCatalog(pkg_no_cab), "sdk")

    def test_cab_download_reports_progress(self):
        """P1-2：cab 下载期间必须上报进度（80-84 区间），进度条不再卡死 80%。"""
        progress: list[int] = []
        cfg = PipelineConfig(output_dir=self.tmp, targets=["x64"])
        p = Pipeline(cfg, on_progress=progress.append)
        p._prepare_output()

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            if on_progress:
                on_progress(50.0)  # 模拟下载到一半
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch("app.core.pipeline.get_msi_cabs", return_value=[]),
            mock.patch("app.core.pipeline.extract_msi"),
            mock.patch("app.core.pipeline.move_windows_kits_up"),
        ):
            p._download_sdk(_FakeCatalog(SDK_PKG), "sdk")

        self.assertTrue(any(80 <= v < 84 for v in progress), f"未在 80-84 区间上报进度: {progress}")

    def test_missing_sdk_pkg_raises(self):
        """P1-2：SDK 包缺失必须中断（raise），而不是告警后继续执行。"""

        class _NoPkgCatalog:
            def package(self, pid, lang=None):
                return None

        with self.assertRaises(RuntimeError) as ctx:
            self.p._download_sdk(_NoPkgCatalog(), "sdk-missing-pid")
        self.assertIn("Windows SDK", str(ctx.exception))
        self.assertIn("sdk-missing-pid", str(ctx.exception))


# ------------------------------------------------------------------ 脚本渲染


class SetupBatRenderTest(unittest.TestCase):
    """P1-1：卸载脚本不得 DeleteValue 整条环境变量；渲染参数正确替换。"""

    def test_uninstall_bat_protects_path_vars(self):
        """P1-1：卸载脚本对 PATH/INCLUDE/LIB 等路径型变量用 SetValue 而非
        DeleteValue（防止误删导致系统命令不可用）；DeleteValue 仅允许用于
        WindowsSDKVersion 的精确匹配删除（该变量不能留空值）。"""
        self.assertIn("SetValue", pipeline_mod._PS_UNINSTALL)
        self.assertIn("ExpandString", pipeline_mod._PS_UNINSTALL)
        # 路径型变量处理：按前缀过滤 + SetValue（安全），不 DeleteValue
        self.assertIn("Remove-EnvPath 'PATH'", pipeline_mod._PS_UNINSTALL)
        # WindowsSDKVersion：精确匹配后 DeleteValue（干净删除，不留空值）
        self.assertIn("Remove-EnvValue 'WindowsSDKVersion'", pipeline_mod._PS_UNINSTALL)
        self.assertIn("DeleteValue", pipeline_mod._PS_UNINSTALL)

    def test_uninstall_bat_renders_valid_encoded_command(self):
        content = pipeline_mod._render_env_uninstall_bat("x64", "14.42", "10.0.26100.0")
        self.assertIn("powershell", content)
        self.assertIn("EncodedCommand", content)
        self.assertNotIn("DeleteValue", content)  # bat 外层只负责调用，逻辑全在 PS 内

    def test_setup_bat_renders_versions(self):
        content = pipeline_mod._render_setup_bat("x64", "x86", "14.42", "10.0.26100.0")
        self.assertIn('set "VCToolsVersion=14.42"', content)
        self.assertIn('set "WindowsSDKVersion=10.0.26100.0\\"', content)
        # 与真实工具链目录一致：bin\Hostx64（大写 H 小写 x）
        self.assertIn(r"bin\Hostx64\x86", content)

    def test_setup_bat_paths_are_quoted(self):
        """P2-9：所有 set 赋值用引号包裹，路径含 & 等 cmd 元字符时不被错误解析。"""
        for name, content in [
            ("setup", pipeline_mod._render_setup_bat("x64", "x86", "14.42", "10.0.26100.0")),
            (
                "install",
                pipeline_mod._render_env_install_bat("x64", "x86", "14.42", "10.0.26100.0"),
            ),
            ("uninstall", pipeline_mod._render_env_uninstall_bat("x86", "14.42", "10.0.26100.0")),
        ]:
            for line in content.splitlines():
                line = line.strip()
                if line.startswith("set ") and "=" in line:
                    self.assertTrue(line.startswith('set "'), f"{name}: 未加引号 -> {line}")
                    self.assertTrue(line.endswith('"'), f"{name}: 未闭合引号 -> {line}")

    def test_config_default_pack_level(self):
        cfg = PipelineConfig(output_dir=Path("."))
        self.assertEqual(cfg.pack_level, 5)
        self.assertEqual(cfg.validate(), [])

    def test_arm32_target_rejected(self):
        """清单中不存在 32 位 ARM 工具集，arm 已从可选目标移除。"""
        cfg = PipelineConfig(output_dir=Path("."), targets=["arm"])
        self.assertIn("arm", "；".join(cfg.validate()))
        # arm64 仍然可用
        self.assertEqual(PipelineConfig(output_dir=Path("."), targets=["arm64"]).validate(), [])

    def test_pack_level_out_of_range_invalid(self):
        """P2-7：压缩级别超出 1-9 应在校验阶段被拦截。"""
        for bad in (0, 10, -1):
            cfg = PipelineConfig(output_dir=Path("."), pack_level=bad)
            self.assertIn("压缩级别", "；".join(cfg.validate()), f"pack_level={bad} 应校验失败")

    def test_env_scripts_broadcast_setting_change(self):
        """P2-5：安装/卸载脚本写完注册表后必须广播 WM_SETTINGCHANGE。"""
        self.assertIn("SendMessageTimeout", pipeline_mod._PS_INSTALL)
        self.assertIn("SendMessageTimeout", pipeline_mod._PS_UNINSTALL)
        self.assertIn("0x001A", pipeline_mod._PS_INSTALL)  # WM_SETTINGCHANGE
        self.assertIn("0x001A", pipeline_mod._PS_UNINSTALL)

    def test_uninstall_render_signature(self):
        """P1：卸载脚本渲染需要 target / msvcv / sdkv（精确匹配删除版本型变量）。"""
        import inspect

        sig = inspect.signature(pipeline_mod._render_env_uninstall_bat)
        self.assertEqual(list(sig.parameters), ["target", "msvcv", "sdkv", "vcpkg"])

    def test_install_bat_writes_sdk_and_toolchain_vars(self):
        """P1-3：安装脚本必须写入 WindowsSDKVersion（Nuitka 判定 SDK 的关键变量）
        以及 VCToolsInstallDir / WindowsSdkBinPath，否则打包工具探测不到 SDK。"""
        content = pipeline_mod._render_env_install_bat("x64", "x86", "14.42", "10.0.26100.0")
        enc = re.search(r"EncodedCommand ([A-Za-z0-9+/=]+)", content).group(1)
        ps = base64.b64decode(enc).decode("utf-16-le")
        self.assertIn("Set-EnvValue 'WindowsSDKVersion' ('10.0.26100.0\\')", ps)
        self.assertIn("Set-EnvValue 'VCToolsVersion' '14.42'", ps)
        self.assertIn("Set-EnvValue 'VCToolsInstallDir'", ps)
        self.assertIn("Set-EnvValue 'WindowsSdkBinPath'", ps)

    def test_env_scripts_write_same_toolchain_vars(self):
        """会话脚本与永久安装脚本必须写入同一组工具链变量，避免两种用法语义不一致。"""
        setup = pipeline_mod._render_setup_bat("x64", "x86", "14.42", "10.0.26100.0")
        install = pipeline_mod._render_env_install_bat("x64", "x86", "14.42", "10.0.26100.0")
        enc = re.search(r"EncodedCommand ([A-Za-z0-9+/=]+)", install).group(1)
        ps = base64.b64decode(enc).decode("utf-16-le")
        for var in (
            "VCToolsVersion",
            "VCToolsInstallDir",
            "WindowsSDKVersion",
            "WindowsSdkBinPath",
        ):
            self.assertIn(f'set "{var}=', setup, var)
            self.assertIn(f"'{var}'", ps, var)

    def test_install_bat_array_items_are_parenthesized(self):
        """回归：PowerShell 逗号优先级高于 +，数组元素不加括号会被拼成一个
        空格分隔的字符串（实测让 PATH/INCLUDE/LIB 只写入一条无效路径）。
        括号存在时每个元素才独立求值，-join ';' 才能得到真正的多条目。"""
        content = pipeline_mod._render_env_install_bat("x64", "x86", "14.42", "10.0.26100.0")
        enc = re.search(r"EncodedCommand ([A-Za-z0-9+/=]+)", content).group(1)
        ps = base64.b64decode(enc).decode("utf-16-le")
        self.assertIn("$paths=@(($t+", ps)
        self.assertIn("$includes=@(($t+", ps)
        self.assertIn("$libs=@(($t+", ps)
        # 逗号后必须紧跟括号，否则就是“字符串 + 数组”的错误拼接
        self.assertNotIn(",$t+", ps)

    def test_uninstall_bat_matches_sdk_version_exactly(self):
        """P1-3：卸载脚本按 __SDKV__\\ 精确匹配删除 WindowsSDKVersion，
        不会误删其它 SDK 版本的值，也不会留下空值（Nuitka int('') 会崩溃）。"""
        content = pipeline_mod._render_env_uninstall_bat("x64", "14.42", "10.0.26100.0")
        enc = re.search(r"EncodedCommand ([A-Za-z0-9+/=]+)", content).group(1)
        ps = base64.b64decode(enc).decode("utf-16-le")
        self.assertIn("Remove-EnvValue 'WindowsSDKVersion' ('10.0.26100.0\\')", ps)
        self.assertIn("Remove-EnvValue 'VCToolsVersion' '14.42'", ps)
        self.assertIn("Remove-EnvPath 'VCToolsInstallDir'", ps)
        self.assertIn("Remove-EnvPath 'WindowsSdkBinPath'", ps)


# ------------------------------------------------------------------ P1-2 关键包缺失


class CriticalMsvcPkgTest(unittest.TestCase):
    """P1-2：关键 MSVC 包缺失必须中断，可选包缺失仅告警。"""

    def test_critical_classification(self):
        is_crit = pipeline_mod._is_critical_msvc_pkg
        # 关键：编译器本体 / CRT 公共头 / 桌面 CRT 库
        self.assertTrue(is_crit("microsoft.vc.14.42.tools.hostx64.targetx64.base"))
        self.assertTrue(is_crit("microsoft.vc.14.42.tools.hostx64.targetarm64.base"))
        self.assertTrue(is_crit("microsoft.vc.14.42.crt.headers.base"))
        self.assertTrue(is_crit("microsoft.vc.14.42.crt.x64.desktop.base"))
        self.assertTrue(is_crit("microsoft.vc.14.42.crt.arm.desktop.base"))
        # 可选：premium 变体 / res / asan / pgo / store / redist / source
        self.assertFalse(is_crit("microsoft.vc.14.42.premium.tools.hostx64.targetx64.base"))
        self.assertFalse(is_crit("microsoft.vc.14.42.tools.hostx64.targetx64.res.base"))
        self.assertFalse(is_crit("microsoft.vc.14.42.asan.x64.base"))
        self.assertFalse(is_crit("microsoft.vc.14.42.pgo.x64.base"))
        self.assertFalse(is_crit("microsoft.vc.14.42.crt.x64.store.base"))
        self.assertFalse(is_crit("microsoft.vc.14.42.crt.redist.x64.base"))
        self.assertFalse(is_crit("microsoft.vc.14.42.crt.source.base"))
        self.assertFalse(is_crit("microsoft.vc.preview.tools.hostx64.targetx64"))

    def _run_download_msvc(self, missing: set[str], empty_payloads: set[str] | None = None):
        """执行 _download_msvc（mock 网络与解包），返回实际请求的包 id 列表。"""
        cfg = PipelineConfig(
            output_dir=Path(tempfile.mkdtemp(prefix="msvcgui_p12_")), targets=["x64"]
        )
        p = Pipeline(cfg)
        p._prepare_output()

        catalog = _FakeMsvcCatalog(missing, empty_payloads)
        requested: list[str] = []

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            requested.append(url)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch("app.core.pipeline.extract_zip_contents"),
        ):
            p._download_msvc(catalog, "14.42")
        return requested

    def test_missing_critical_raises(self):
        missing = {"microsoft.vc.14.42.tools.hostx64.targetx64.base"}
        with self.assertRaises(RuntimeError) as ctx:
            self._run_download_msvc(missing)
        self.assertIn("tools.hostx64.targetx64.base", str(ctx.exception))

    def test_missing_critical_headers_raises(self):
        missing = {"microsoft.vc.14.42.crt.headers.base"}
        with self.assertRaises(RuntimeError):
            self._run_download_msvc(missing)

    def test_missing_optional_does_not_raise(self):
        missing = {"microsoft.vc.14.42.asan.x64.base", "microsoft.vc.14.42.pgo.x64.base"}
        requested = self._run_download_msvc(missing)  # 不应抛错
        self.assertTrue(requested, "可选包缺失时其余包仍应下载")

    def test_missing_critical_and_optional_reports_critical_only(self):
        missing = {"microsoft.vc.14.42.crt.x64.desktop.base", "microsoft.vc.14.42.asan.x64.base"}
        with self.assertRaises(RuntimeError) as ctx:
            self._run_download_msvc(missing)
        self.assertIn("crt.x64.desktop.base", str(ctx.exception))
        self.assertNotIn("asan", str(ctx.exception))

    def test_critical_pkg_with_empty_payloads_raises(self):
        """P2-1：关键包存在但 payloads 为空（清单结构异常）→ 同样视为缺失并中断。"""
        empty = {"microsoft.vc.14.42.tools.hostx64.targetx64.base"}
        with self.assertRaises(RuntimeError) as ctx:
            self._run_download_msvc(set(), empty_payloads=empty)
        self.assertIn("tools.hostx64.targetx64.base", str(ctx.exception))

    def test_optional_pkg_with_empty_payloads_skipped(self):
        """P2-1：可选包存在但 payloads 为空 → 告警跳过，不中断其余下载。"""
        empty = {"microsoft.vc.14.42.asan.x64.base"}
        requested = self._run_download_msvc(set(), empty_payloads=empty)
        self.assertTrue(requested, "可选包空 payload 不应中断其余包下载")


class _FakeMsvcCatalog:
    """仅用于 _download_msvc 测试：可按 id 模拟缺失包或空 payload 包。"""

    def __init__(self, missing: set[str], empty_payloads: set[str] | None = None):
        self.packages: dict[str, list[dict]] = {}
        self._missing = missing
        self._empty = empty_payloads or set()

    def package(self, pid, lang=None):
        if pid in self._missing:
            return None
        if pid in self._empty:
            return {"payloads": []}  # 包存在但无 payload（清单结构异常）
        return {
            "payloads": [{"fileName": "pkg.zip", "url": "https://x/" + pid, "sha256": "a" * 64}]
        }


# ------------------------------------------------------------------ P1-3 DIA SDK 目录


def _make_post_process_env(
    tmp: Path, host: str = "x64", targets: list[str] | None = None
) -> Pipeline:
    """构造 _post_process 可运行的最小目录树（MSVC 14.42 + SDK 10.0.26100.0）。"""
    cfg = PipelineConfig(output_dir=tmp, host=host, targets=targets or ["x64"])
    p = Pipeline(cfg)
    (p.msvc_dir / "VC/Tools/MSVC/14.42").mkdir(parents=True)
    (p.msvc_dir / "Windows Kits/10/bin/10.0.26100.0").mkdir(parents=True)
    return p


class DiaSdkDeployTest(unittest.TestCase):
    """P1-3：DIA SDK 目录名兼容（DIA SDK / DIA%20SDK 均可识别）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_dia_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_space_name_deployed(self):
        """目录名为 'DIA SDK'（空格）时仍能部署 msdia140.dll 并清理。"""
        p = _make_post_process_env(self.tmp)
        dia = p.msvc_dir / "DIA SDK/bin/amd64"
        dia.mkdir(parents=True)
        (dia / "msdia140.dll").write_bytes(b"DIA-SPACE")
        p._post_process("14.42")
        dst = p.msvc_dir / "VC/Tools/MSVC/14.42/bin/Hostx64/x64/msdia140.dll"
        self.assertTrue(dst.exists(), "msdia140.dll 应被复制到 bin")
        self.assertEqual(dst.read_bytes(), b"DIA-SPACE")
        self.assertFalse((p.msvc_dir / "DIA SDK").exists(), "DIA SDK 目录应被清理")

    def test_encoded_name_deployed(self):
        """目录名为 'DIA%20SDK'（URL 编码）时仍能部署（兼容旧行为）。"""
        p = _make_post_process_env(self.tmp)
        dia = p.msvc_dir / "DIA%20SDK/bin/amd64"
        dia.mkdir(parents=True)
        (dia / "msdia140.dll").write_bytes(b"DIA-ENCODED")
        p._post_process("14.42")
        dst = p.msvc_dir / "VC/Tools/MSVC/14.42/bin/Hostx64/x64/msdia140.dll"
        self.assertTrue(dst.exists())
        self.assertEqual(dst.read_bytes(), b"DIA-ENCODED")
        self.assertFalse((p.msvc_dir / "DIA%20SDK").exists())

    def test_no_dia_dir_logs_warning(self):
        """没有 DIA SDK 目录时不应崩溃，且应有日志告警。"""
        p = _make_post_process_env(self.tmp)
        logs: list[str] = []
        p.on_log = logs.append
        p._post_process("14.42")
        self.assertTrue(any("DIA" in line for line in logs), f"缺少 DIA 告警日志: {logs}")

    def test_dia_dir_without_dll_no_crash(self):
        """DIA SDK 目录存在但缺 msdia140.dll 时不崩溃，目录被清理。"""
        p = _make_post_process_env(self.tmp)
        (p.msvc_dir / "DIA SDK/bin/amd64").mkdir(parents=True)
        logs: list[str] = []
        p.on_log = logs.append
        p._post_process("14.42")
        self.assertTrue(any("msdia140.dll" in line for line in logs))
        self.assertFalse((p.msvc_dir / "DIA SDK").exists())


# ------------------------------------------------------------------ P1-4 取消与进度


class PostProcessCancelProgressTest(unittest.TestCase):
    """P1-4：整理瘦身阶段可取消，且进度推进到 90。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_pp_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cancel_raises_cancelled(self):
        p = _make_post_process_env(self.tmp)
        p.is_cancelled = lambda: True
        with self.assertRaises(CancelledError):
            p._post_process("14.42")

    def test_progress_reaches_90(self):
        progress: list[int] = []
        p = _make_post_process_env(self.tmp)
        p.on_progress = progress.append
        p._post_process("14.42")
        self.assertEqual(progress[-1], 90, f"末次进度应为 90: {progress}")
        self.assertTrue(all(86 <= v <= 90 for v in progress), f"进度应在 86-90 区间: {progress}")

    def test_write_setup_bats_creates_scripts_and_vcpkg_cache(self):
        """每个目标架构生成三份环境脚本，且 vcpkg 缓存预建在工具链内。"""
        p = _make_post_process_env(self.tmp)
        result = pipeline_mod.PipelineResult()
        p._write_setup_bats("14.42", result)
        names = sorted(b.name for b in result.setup_bats)
        self.assertEqual(
            names, ["setup_x64.bat", "setup_x64_install.bat", "setup_x64_uninstall.bat"]
        )
        for bat in result.setup_bats:
            self.assertTrue(bat.is_file(), f"应生成 {bat.name}")
        self.assertTrue(
            (p.msvc_dir / "vcpkg-cache").is_dir(), "vcpkg 二进制缓存应预建在工具链目录内"
        )
        setup = (p.msvc_dir / "setup_x64.bat").read_text(encoding="ascii")
        self.assertIn("14.42", setup)


# ------------------------------------------------------------------ 附加组件

EXTRAS_PAYLOADS = {
    "microsoft.visualstudio.vc.cmake": [
        {
            "fileName": "Microsoft.VisualStudio.VC.CMake.x64.vsix",
            "url": "https://x/cmake-x64",
            "sha256": "a" * 64,
        },
        {
            "fileName": "Microsoft.VisualStudio.VC.CMake.arm64.vsix",
            "url": "https://x/cmake-arm64",
            "sha256": "b" * 64,
        },
    ],
    "microsoft.visualstudio.vc.vcpkg": [
        {"fileName": "payload.vsix", "url": "https://x/vcpkg", "sha256": "c" * 64},
    ],
}


class ExtrasDownloadTest(unittest.TestCase):
    """CMake/Ninja 与 vcpkg：按 host 架构挑变体，vcpkg 可关闭，缺失只告警。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_extra_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, host: str = "x64", vcpkg: bool = True, extras=None):
        cfg = PipelineConfig(output_dir=self.tmp, targets=["x64"], host=host, vcpkg=vcpkg)
        p = Pipeline(cfg)
        p._prepare_output()
        requested: list[str] = []

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            requested.append(url)
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch("app.core.pipeline.extract_zip_contents") as m_extract,
        ):
            p._download_extras(_FakeCatalog({}, EXTRAS_PAYLOADS if extras is None else extras))
        return requested, m_extract

    def test_host_arch_variant_selected(self):
        requested, _ = self._run(host="x64")
        self.assertIn("https://x/cmake-x64", requested)
        self.assertNotIn("https://x/cmake-arm64", requested)

    def test_arm64_host_selects_arm64_variant(self):
        requested, _ = self._run(host="arm64")
        self.assertIn("https://x/cmake-arm64", requested)

    def test_vcpkg_downloaded_by_default(self):
        requested, _ = self._run()
        self.assertIn("https://x/vcpkg", requested)

    def test_vcpkg_can_be_disabled(self):
        requested, _ = self._run(vcpkg=False)
        self.assertIn("https://x/cmake-x64", requested)
        self.assertNotIn("https://x/vcpkg", requested)

    def test_extracted_into_toolchain_dir(self):
        """Vsix 去掉 Contents/ 前缀解包到工具链根目录（与 VS 目录布局一致）。"""
        tmp = Path(tempfile.mkdtemp(prefix="msvcgui_extra2_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        cfg = PipelineConfig(output_dir=tmp, targets=["x64"])
        p = Pipeline(cfg)
        p._prepare_output()

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch("app.core.pipeline.extract_zip_contents") as m_extract,
        ):
            p._download_extras(_FakeCatalog({}, EXTRAS_PAYLOADS))
        for call in m_extract.call_args_list:
            self.assertEqual(call.args[1], p.msvc_dir)

    def test_missing_extra_only_warns(self):
        cfg = PipelineConfig(output_dir=self.tmp, targets=["x64"])
        p = Pipeline(cfg)
        p._prepare_output()
        logs: list[str] = []
        p.on_log = logs.append
        with (
            mock.patch("app.core.pipeline.download_to_file") as m_dl,
            mock.patch("app.core.pipeline.extract_zip_contents"),
        ):
            p._download_extras(_FakeCatalog({}, {}))
        m_dl.assert_not_called()
        self.assertTrue(any("已跳过" in line for line in logs), logs)


class SigntoolMsiTest(unittest.TestCase):
    """signtool 由 Windows SDK Signing Tools MSI 提供；Desktop Tools 提供其余桌面工具。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_signtool_"))
        self.p = _make_pipeline(self.tmp)
        self.p._prepare_output()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _download(self, pkg: dict) -> list[str]:
        downloaded: list[str] = []

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            downloaded.append(dest.name)
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch("app.core.pipeline.get_msi_cabs", return_value=[]),
            mock.patch("app.core.pipeline.extract_msi"),
            mock.patch("app.core.pipeline.move_windows_kits_up"),
        ):
            self.p._download_sdk(_FakeCatalog(pkg), "sdk")
        return downloaded

    def test_desktop_tools_msi_downloaded(self):
        pkg = {
            "dependencies": {},
            "payloads": [
                {
                    "fileName": "Installers/Windows SDK Desktop Tools x64-x86_en-us.msi",
                    "url": "https://x/dtools.msi",
                    "sha256": "a" * 64,
                },
                {"fileName": "Installers/sdk_cab1.cab", "url": "https://x/c1", "sha256": "b" * 64},
            ],
        }
        downloaded = self._download(pkg)
        self.assertIn("Windows SDK Desktop Tools x64-x86_en-us.msi", downloaded)

    def test_signing_tools_msi_downloaded(self):
        """signtool.exe 只存在于 Signing Tools MSI，Desktop Tools 里没有：
        不下载它会导致 README 宣称的 signtool 实际缺失（已实测包内无 signtool）。"""
        pkg = {
            "dependencies": {},
            "payloads": [
                {
                    "fileName": "Installers/Windows SDK Signing Tools-x86_en-us.msi",
                    "url": "https://x/sign.msi",
                    "sha256": "a" * 64,
                },
                {"fileName": "Installers/sdk_cab1.cab", "url": "https://x/c1", "sha256": "b" * 64},
            ],
        }
        downloaded = self._download(pkg)
        self.assertIn("Windows SDK Signing Tools-x86_en-us.msi", downloaded)

    def test_missing_signing_tools_only_warns(self):
        """SDK 版本不提供 Signing Tools 时只告警，不中断整个流程。"""
        pkg = {
            "dependencies": {},
            "payloads": [
                {"fileName": "Installers/sdk_cab1.cab", "url": "https://x/c1", "sha256": "b" * 64},
            ],
        }
        logs: list[str] = []
        self.p.on_log = logs.append
        self._download(pkg)
        self.assertTrue(any("Signing Tools" in line for line in logs), logs)

    def test_missing_desktop_tools_only_warns(self):
        """SDK 版本不提供 Desktop Tools 时只告警，不中断整个流程。"""
        pkg = {
            "dependencies": {},
            "payloads": [
                {"fileName": "Installers/sdk_cab1.cab", "url": "https://x/c1", "sha256": "b" * 64},
            ],
        }
        logs: list[str] = []
        self.p.on_log = logs.append
        downloaded = self._download(pkg)
        self.assertIn("sdk_cab1.cab", downloaded)
        self.assertTrue(any("Desktop Tools" in line for line in logs), logs)


class CmakeKeepTest(unittest.TestCase):
    """瘦身必须保留 Common7 下的 CMake，其余 VS 残留照旧清理。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_cmake_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_common7_keeps_only_cmake(self):
        p = _make_post_process_env(self.tmp)
        cmake_bin = p.msvc_dir / "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin"
        cmake_bin.mkdir(parents=True)
        (cmake_bin / "cmake.exe").write_bytes(b"M")
        sibling = p.msvc_dir / "Common7/IDE/CommonExtensions/Microsoft/Other"
        sibling.mkdir(parents=True)
        (sibling / "junk.dll").write_bytes(b"x")
        (p.msvc_dir / "Common7/Tools/vsdevcmd/core").mkdir(parents=True)

        p._post_process("14.42")

        self.assertTrue((cmake_bin / "cmake.exe").exists(), "CMake 必须保留")
        self.assertFalse(sibling.exists(), "同级的其它扩展目录应删除")
        self.assertFalse((p.msvc_dir / "Common7/Tools").exists(), "Common7/Tools 应删除")

    def test_common7_prunes_stray_files(self):
        """保留链之外的单文件同样要被清理（不只目录）。"""
        p = _make_post_process_env(self.tmp)
        cmake_bin = p.msvc_dir / "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin"
        cmake_bin.mkdir(parents=True)
        (cmake_bin / "cmake.exe").write_bytes(b"M")
        stray = p.msvc_dir / "Common7/IDE/stray.txt"
        stray.write_text("x")

        p._post_process("14.42")

        self.assertFalse(stray.exists(), "保留链之外的散落文件应删除")
        self.assertTrue((cmake_bin / "cmake.exe").exists())

    def test_without_cmake_common7_removed(self):
        p = _make_post_process_env(self.tmp)
        (p.msvc_dir / "Common7/IDE").mkdir(parents=True)
        p._post_process("14.42")
        self.assertFalse((p.msvc_dir / "Common7").exists())


class SetupBatToolsTest(unittest.TestCase):
    """环境脚本需带上 CMake/Ninja/vcpkg 的 PATH 与 vcpkg 变量。"""

    def test_setup_bat_contains_extra_tools(self):
        content = pipeline_mod._render_setup_bat("x64", "x86", "14.42", "10.0.26100.0")
        self.assertIn(r"CommonExtensions\Microsoft\CMake\CMake\bin", content)
        self.assertIn(r"CommonExtensions\Microsoft\CMake\Ninja", content)
        self.assertIn('set "VCPKG_ROOT=%~dp0VC\\vcpkg"', content)
        self.assertIn('set "VCPKG_DEFAULT_BINARY_CACHE=%~dp0vcpkg-cache"', content)

    def test_setup_bat_without_vcpkg(self):
        content = pipeline_mod._render_setup_bat("x64", "x86", "14.42", "10.0.26100.0", vcpkg=False)
        self.assertNotIn("VCPKG_ROOT", content)
        self.assertIn(r"CommonExtensions\Microsoft\CMake\Ninja", content)

    def test_install_bat_registers_extra_tools(self):
        content = pipeline_mod._render_env_install_bat("x64", "x86", "14.42", "10.0.26100.0")
        enc = re.search(r"EncodedCommand ([A-Za-z0-9+/=]+)", content).group(1)
        ps = base64.b64decode(enc).decode("utf-16-le")
        self.assertIn(r"Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin", ps)
        self.assertIn(r"Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja", ps)
        self.assertIn("Set-EnvValue 'VCPKG_ROOT'", ps)
        self.assertIn("Set-EnvValue 'VCPKG_DEFAULT_BINARY_CACHE'", ps)

    def test_uninstall_bat_removes_vcpkg_vars(self):
        content = pipeline_mod._render_env_uninstall_bat("x86", "14.42", "10.0.26100.0")
        enc = re.search(r"EncodedCommand ([A-Za-z0-9+/=]+)", content).group(1)
        ps = base64.b64decode(enc).decode("utf-16-le")
        self.assertIn("Remove-EnvValue 'VCPKG_ROOT'", ps)
        self.assertIn("Remove-EnvValue 'VCPKG_DEFAULT_BINARY_CACHE'", ps)

    def test_config_vcpkg_default_enabled(self):
        self.assertTrue(PipelineConfig(output_dir=Path(".")).vcpkg)


# ------------------------------------------------------------------ 工具方法与解析


class SdkDepScoreTest(unittest.TestCase):
    """P1：SDK 依赖候选打分（非 component、含 installer/sdk、.base 得分更高）。"""

    def test_score_prefers_installer_package(self):
        score = pipeline_mod._sdk_dep_score
        self.assertEqual(score("microsoft.visualstudio.component.other"), 0)
        self.assertGreater(
            score("microsoft.visualstudio.sdk.installer"),
            score("microsoft.visualstudio.component.other"),
        )
        self.assertEqual(score("foo.download.base"), 6)


class PickVersionDirTest(unittest.TestCase):
    """_pick_version_dir：无有效版本目录时必须报错而非猜测。"""

    def test_empty_dir_raises(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(RuntimeError) as ctx:
                Pipeline._pick_version_dir(Path(td), "MSVC 工具")
        self.assertIn("MSVC 工具", str(ctx.exception))


class PrepareOutputCollisionTest(unittest.TestCase):
    """备份目录同名时追加 -x 后缀，避免覆盖上一次备份。"""

    def test_existing_backup_name_uses_suffix(self):
        tmp = Path(tempfile.mkdtemp(prefix="msvcgui_bak_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = _make_pipeline(tmp)
        p.msvc_dir.mkdir(parents=True)
        (p.msvc_dir / "a.txt").write_text("1")

        stamp = "20260101-000000-000000"
        existing = tmp / f"PortableMSVC.bak-{stamp}"
        existing.mkdir()

        class _FakeNow:
            def strftime(self, _fmt):
                return stamp

        with mock.patch("app.core.pipeline.datetime") as m_dt:
            m_dt.now.return_value = _FakeNow()
            p._prepare_output()

        self.assertTrue(existing.is_dir(), "原备份目录不应被覆盖")
        moved = tmp / f"PortableMSVC.bak-{stamp}-x"
        self.assertEqual((moved / "a.txt").read_text(), "1")


# ------------------------------------------------------------------ redist 解析与部署


class _RedistCatalog(_FakeMsvcCatalog):
    """redist 组件带 dependencies，用于验证依赖包被采纳。"""

    DEP_ID = "microsoft.vc.14.42.crt.redist.x64.base"

    def package(self, pid, lang=None):
        if pid == "microsoft.visualcpp.crt.redist.x64":
            return {"dependencies": {self.DEP_ID: "1"}}
        return super().package(pid, lang)


class RedistResolveTest(unittest.TestCase):
    """_download_msvc：redist 组件缺失告警、依赖包被采纳、下载进度上报。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_redist_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _run(self, catalog, p=None):
        p = p or _make_pipeline(self.tmp)
        if not p.msvc_dir.exists():
            p._prepare_output()
        requested: list[str] = []

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            requested.append(url)
            if on_progress:
                on_progress(50.0)
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch("app.core.pipeline.extract_zip_contents"),
        ):
            p._download_msvc(catalog, "14.42")
        return requested

    def test_missing_redist_component_warns_and_continues(self):
        p = _make_pipeline(self.tmp)
        p._prepare_output()
        logs: list[str] = []
        p.on_log = logs.append
        requested = self._run(_FakeMsvcCatalog({"microsoft.visualcpp.crt.redist.x64"}), p)
        self.assertTrue(requested, "其余包仍应下载")
        self.assertTrue(any("缺少 redist" in line for line in logs), logs)

    def test_redist_dependency_package_used(self):
        requested = self._run(_RedistCatalog(set()))
        self.assertIn(f"https://x/{_RedistCatalog.DEP_ID}", requested)

    def test_msvc_download_reports_progress(self):
        progress: list[int] = []
        p = Pipeline(
            PipelineConfig(output_dir=self.tmp, targets=["x64"]), on_progress=progress.append
        )
        p._prepare_output()
        self._run(_FakeMsvcCatalog(set()), p)
        self.assertTrue(any(10 < v < 55 for v in progress), progress)


class _SdkDependencyCatalog:
    """component 带 dependencies，安装包实体在依赖包里。"""

    COMPONENT = "microsoft.visualstudio.component.windows11sdk.26100"
    MSI = "Windows SDK Desktop Libs x64-x86_en-us.msi"
    CAB = "sdk_cab1.cab"

    def __init__(self):
        self._dep_pkg = {
            "dependencies": {},
            "payloads": [
                {"fileName": f"Installers/{self.MSI}", "url": "https://x/libs", "sha256": "a" * 64},
                {"fileName": f"Installers/{self.CAB}", "url": "https://x/cab", "sha256": "b" * 64},
            ],
        }
        self._component = {
            "dependencies": {
                "microsoft.visualstudio.component.other": "1",
                "microsoft.visualstudio.sdk.installer": "1",
            },
            "payloads": [],
        }

    def package(self, pid, lang=None):
        return {
            self.COMPONENT: self._component,
            "microsoft.visualstudio.sdk.installer": self._dep_pkg,
        }.get(pid)

    def find_payload(self, pid, suffix):
        return None


class SdkDependencyResolveTest(unittest.TestCase):
    """_download_sdk：component 依赖里挑选真正的安装包并下载。"""

    def test_picks_best_dependency_package(self):
        tmp = Path(tempfile.mkdtemp(prefix="msvcgui_sdkdep_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = _make_pipeline(tmp)
        p._prepare_output()
        downloaded: list[str] = []

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            downloaded.append(dest.name)
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch("app.core.pipeline.get_msi_cabs", return_value=[]),
            mock.patch("app.core.pipeline.extract_msi"),
            mock.patch("app.core.pipeline.move_windows_kits_up"),
        ):
            p._download_sdk(_SdkDependencyCatalog(), _SdkDependencyCatalog.COMPONENT)

        self.assertIn(_SdkDependencyCatalog.MSI, downloaded)
        self.assertIn(_SdkDependencyCatalog.CAB, downloaded)


class RedistDebugDeployTest(unittest.TestCase):
    """_post_process：debug CRT DLL 移入 bin 目录后清理 VC/Redist。"""

    def test_debug_crt_dll_copied_to_bin(self):
        tmp = Path(tempfile.mkdtemp(prefix="msvcgui_dbgcrt_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = _make_post_process_env(tmp)
        src = p.msvc_dir / "VC/Redist/MSVC/14.42/debug_nonredist/x64"
        src.mkdir(parents=True)
        (src / "ucrtbased.dll").write_bytes(b"dbg")

        p._post_process("14.42")

        dst = p.msvc_dir / "VC/Tools/MSVC/14.42/bin/Hostx64/x64/ucrtbased.dll"
        self.assertTrue(dst.exists(), "debug CRT DLL 应移入 bin")
        self.assertEqual(dst.read_bytes(), b"dbg")
        self.assertFalse((p.msvc_dir / "VC/Redist").exists(), "Redist 目录应清理")


class ExtrasProgressTest(unittest.TestCase):
    """_download_extras 下载期间应上报 83-84 区间进度。"""

    def test_reports_progress(self):
        tmp = Path(tempfile.mkdtemp(prefix="msvcgui_extrap_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        progress: list[int] = []
        cfg = PipelineConfig(output_dir=tmp, targets=["x64"], vcpkg=False)
        p = Pipeline(cfg, on_progress=progress.append)
        p._prepare_output()

        def fake_download(url, dest, sha, on_progress=None, is_cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            if on_progress:
                on_progress(50.0)
            return dest

        with (
            mock.patch("app.core.pipeline.download_to_file", side_effect=fake_download),
            mock.patch("app.core.pipeline.extract_zip_contents"),
        ):
            p._download_extras(_FakeCatalog({}, EXTRAS_PAYLOADS))

        self.assertIn(83, progress, progress)


class PayloadFieldTest(unittest.TestCase):
    """清单字段读取：缺失/为空时给出可读错误，而不是裸 KeyError。"""

    def test_returns_string_field(self):
        self.assertEqual(pipeline_mod._payload_field({"sha256": "abc"}, "sha256", "pkg"), "abc")

    def test_missing_field_raises_clear_error(self):
        with self.assertRaises(RuntimeError) as ctx:
            pipeline_mod._payload_field({"fileName": "a.zip"}, "sha256", "pkg")
        self.assertIn("清单结构异常", str(ctx.exception))
        self.assertIn("sha256", str(ctx.exception))
        self.assertIn("pkg", str(ctx.exception))

    def test_empty_or_non_string_raises(self):
        for bad in ("", None, 123):
            with self.assertRaises(RuntimeError):
                pipeline_mod._payload_field({"url": bad}, "url", "pkg")


if __name__ == "__main__":
    unittest.main()
