"""UI 层冒烟测试（Qt offscreen 模式）。

无 PySide6 的环境会自动跳过；CI 还会设置 PORTABLEMSVC_SKIP_GUI=1 显式跳过
（即使镜像里意外装上了 PySide6 也不会误跑）。本地可用项目 .venv 运行：
    .venv/Scripts/python.exe -m unittest discover -s tests -q
"""

from __future__ import annotations

import os

# 必须在导入 PySide6 之前指定 offscreen 平台插件，避免无显示器环境创建窗口失败
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# CI 显式开关：把“故意不跑 GUI 用例”写成配置，而不是依赖“恰好没装 PySide6”
GUI_DISABLED_BY_ENV = bool(os.environ.get("PORTABLEMSVC_SKIP_GUI"))

try:
    from PySide6.QtWidgets import QApplication

    from app.core.models import EnvCheck, PipelineConfig, PipelineResult
    from app.ui.main_window import STAGES, MainWindow

    HAS_QT = True
except ImportError:  # 未安装 PySide6 或缺少 Qt 系统库：跳过 GUI 冒烟测试
    HAS_QT = False

SKIP_REASON = (
    "CI 显式跳过 GUI 冒烟（PORTABLEMSVC_SKIP_GUI=1）"
    if GUI_DISABLED_BY_ENV
    else "需要 PySide6（本地请用项目 .venv 运行）"
)
HAS_QT = HAS_QT and not GUI_DISABLED_BY_ENV


class _FakeSettings:
    """内存版 QSettings，避免测试读写真实用户配置目录。"""

    IniFormat = 0
    UserScope = 0

    def __init__(self, *args, **kwargs):
        self._data: dict = {}

    def value(self, key, default=None, type=None):
        return self._data.get(key, default)

    def setValue(self, key, value):
        self._data[key] = value

    def sync(self):
        pass


def _ensure_app():
    return QApplication.instance() or QApplication([])


@unittest.skipUnless(HAS_QT, SKIP_REASON)
class MainWindowSmokeTest(unittest.TestCase):
    """主窗口构建、配置收集、运行状态与结果展示的冒烟覆盖。"""

    @classmethod
    def setUpClass(cls):
        cls._app = _ensure_app()

    def setUp(self):
        patcher = mock.patch("app.ui.main_window.QSettings", _FakeSettings)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.win = MainWindow()
        self.addCleanup(self.win.close)

        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_ui_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_constructs_with_defaults(self):
        win = self.win
        self.assertEqual(win.windowTitle(), "便携版 MSVC 工具链")
        self.assertEqual(win.vs_combo.currentData(), "latest")
        self.assertEqual(win.host_combo.currentData(), "x64")
        self.assertTrue(win.target_checks["x64"].isChecked())
        self.assertTrue(win.target_checks["x86"].isChecked())
        self.assertFalse(win.target_checks["arm64"].isChecked())
        self.assertTrue(win.pack_check.isChecked())
        self.assertEqual(win.pack_level_combo.currentData(), 5)
        self.assertTrue(win.vcpkg_check.isChecked())
        self.assertTrue(win.license_check.isChecked())
        self.assertFalse(win.preview_check.isChecked())
        self.assertTrue(win.result_panel.isHidden())
        self.assertTrue(win.cancel_btn.isHidden())
        self.assertEqual(len(win._stage_chips), len(STAGES))

    def test_collect_config_maps_all_fields(self):
        win = self.win
        win.output_edit.setText(str(self.tmp))
        win.vs_combo.setCurrentIndex(win.vs_combo.findData("2022"))
        win.host_combo.setCurrentIndex(win.host_combo.findData("arm64"))
        for arch, check in win.target_checks.items():
            check.setChecked(arch in ("x64", "arm64"))
        win.msvc_edit.setText(" 14.42 ")
        win.sdk_edit.setText("10.0.26100.0")
        win.preview_check.setChecked(True)
        win.pack_check.setChecked(False)
        win.pack_level_combo.setCurrentIndex(win.pack_level_combo.findData(9))
        win.vcpkg_check.setChecked(False)

        cfg = win._collect_config()

        self.assertIsInstance(cfg, PipelineConfig)
        self.assertEqual(cfg.vs, "2022")
        self.assertEqual(cfg.host, "arm64")
        self.assertEqual(cfg.targets, ["x64", "arm64"])
        self.assertEqual(cfg.msvc_version, "14.42")  # 首尾空格被清理
        self.assertEqual(cfg.sdk_version, "10.0.26100.0")
        self.assertTrue(cfg.preview)
        self.assertFalse(cfg.pack)
        self.assertEqual(cfg.pack_level, 9)
        self.assertFalse(cfg.vcpkg)
        self.assertTrue(cfg.accept_license)
        self.assertEqual(cfg.output_dir, self.tmp)
        self.assertEqual(cfg.validate(), [])

    def test_set_running_toggles_controls(self):
        win = self.win
        win._set_running(True)
        self.assertFalse(win.start_btn.isEnabled())
        self.assertFalse(win.env_check_btn.isEnabled())
        self.assertFalse(win.cancel_btn.isHidden())
        self.assertFalse(win.config_area.isEnabled())
        self.assertTrue(win.result_panel.isHidden())
        self.assertEqual(win.stage_label.text(), "执行中…")

        win._set_running(True, check_only=True)
        self.assertEqual(win.stage_label.text(), "环境检测中…")

        win._set_running(False)
        self.assertTrue(win.start_btn.isEnabled())
        self.assertTrue(win.config_area.isEnabled())
        self.assertTrue(win.cancel_btn.isHidden())
        self.assertEqual(win.stage_label.text(), "就绪")

    def test_progress_updates_segments_and_chips(self):
        win = self.win
        win._on_progress(50)
        self.assertEqual(win.progress_bar.value(), 50)
        self.assertEqual(win.progress_pct.text(), "50%")
        states = [chip.property("stageState") for chip in win._stage_chips]
        self.assertEqual(states[0], "done")  # 配置 0-2
        self.assertEqual(states[1], "active")  # 下载 2-84
        self.assertEqual(states[2], "idle")  # 解包 84-86

        win._on_progress(100)
        self.assertTrue(all(c.property("stageState") == "done" for c in win._stage_chips))

    def test_env_checks_are_appended_to_log(self):
        self.win._on_env_checks_done(
            [
                EnvCheck("网络连通", "info", "可访问"),
                EnvCheck("磁盘空间", "error", "不足"),
            ]
        )
        text = self.win.log_panel.toPlainText()
        self.assertIn("环境检测结果", text)
        self.assertIn("✓ 网络连通", text)
        self.assertIn("✗ 磁盘空间", text)
        self.assertIn("1 个阻断性问题", text)

    def test_success_shows_result_panel(self):
        archive = self.tmp / "PortableMSVC.7z"
        archive.write_bytes(b"x")
        bat = self.tmp / "setup_x64.bat"
        bat.write_text("x")
        result = PipelineResult(
            ok=True,
            msvc_dir=self.tmp,
            msvc_version="14.42",
            sdk_version="10.0.26100.0",
            archive=archive,
            setup_bats=[bat],
        )

        self.win._on_succeeded(result)

        self.assertEqual(self.win.stage_label.text(), "完成")
        self.assertEqual(self.win.progress_bar.value(), 100)
        self.assertFalse(self.win.result_panel.isHidden())
        self.assertEqual(self.win.result_title.text(), "执行成功，工具链已就绪")
        detail = self.win.result_detail.text()
        self.assertIn("14.42", detail)
        self.assertIn("10.0.26100.0", detail)
        self.assertIn("setup_x64.bat", detail)
        self.assertTrue(self.win.open_dir_btn.isEnabled())

    def test_failure_and_cancel_states(self):
        win = self.win
        win._on_failed("boom")
        self.assertEqual(win.stage_label.text(), "失败")
        self.assertEqual(win.result_title.text(), "执行失败")
        self.assertIn("boom", win.result_detail.text())
        self.assertFalse(win.open_dir_btn.isEnabled())

        win._reset_state()
        win._last_result = PipelineResult(ok=True, msvc_dir=self.tmp)
        win._on_cancelled()
        self.assertEqual(win.stage_label.text(), "已取消")
        self.assertEqual(win.result_title.text(), "操作已取消")
        self.assertIn("已生成的不完整目录", win.result_detail.text())
        self.assertTrue(win.open_dir_btn.isEnabled())

    def test_reset_state_restores_idle(self):
        win = self.win
        win._on_progress(60)
        win._on_log("something")
        win._on_succeeded(PipelineResult(ok=True))

        win._reset_state()

        self.assertEqual(win.progress_bar.value(), 0)
        self.assertEqual(win.progress_pct.text(), "0%")
        self.assertEqual(win.stage_label.text(), "就绪")
        self.assertTrue(win.result_panel.isHidden())
        self.assertEqual(win.log_panel.toPlainText(), "")
        self.assertTrue(win.start_btn.isEnabled())
        self.assertTrue(win.config_area.isEnabled())
        self.assertTrue(win.cancel_btn.isHidden())

    def test_version_menu_lists_fetched_versions(self):
        win = self.win
        win._catalog_versions = {"msvc": ["14.42"], "sdk": ["26100"]}
        menu = win._build_version_menu()
        texts = [action.text() for action in menu.actions() if not action.isSeparator()]
        self.assertIn("14.42", texts)
        self.assertIn("10.0.26100.0", texts)

    def test_version_choice_error_detects_unknown_version(self):
        win = self.win
        win._catalog_versions = {"msvc": ["14.42"], "sdk": ["26100"]}
        win.msvc_edit.setText("14.99")
        cfg = win._collect_config()
        self.assertIn("14.99", win._version_choice_error(cfg))

    def test_version_choice_error_accepts_prefix_and_full_sdk(self):
        win = self.win
        win._catalog_versions = {"msvc": ["14.42"], "sdk": ["26100"]}
        win.msvc_edit.setText("14.4")  # 唯一前缀
        win.sdk_edit.setText("10.0.26100.0")  # 完整 SDK 版本号
        cfg = win._collect_config()
        self.assertEqual(win._version_choice_error(cfg), "")

    def test_version_choice_error_skips_without_catalog(self):
        win = self.win
        win.msvc_edit.setText("14.99")
        cfg = win._collect_config()
        self.assertEqual(win._version_choice_error(cfg), "")

    def test_invalidate_catalog_clears_versions(self):
        win = self.win
        win._catalog_versions = {"msvc": ["14.42"]}
        win._invalidate_catalog()
        self.assertEqual(win._catalog_versions, {})


@unittest.skipUnless(HAS_QT, SKIP_REASON)
class AppEntryHelpersTest(unittest.TestCase):
    """app.main 中的路径/样式加载辅助函数（不启动事件循环）。"""

    @classmethod
    def setUpClass(cls):
        cls._app = _ensure_app()

    def test_dev_mode_helpers(self):
        import app.main as app_main
        from app.utils import logger

        self.assertFalse(logger.is_compiled())
        self.assertEqual(app_main._resource_root(), Path(app_main.__file__).resolve().parents[1])
        self.assertTrue(app_main._icon_path().exists())
        self.assertTrue(app_main._load_stylesheet())

    def test_settings_file_prefers_portable_dir(self):
        from app.ui import main_window as mw

        self.assertEqual(mw._settings_file().name, "PortableMSVC.ini")

    def test_settings_file_falls_back_when_dir_not_writable(self):
        from app.ui import main_window as mw

        with (
            mock.patch("app.ui.main_window.os.access", return_value=False),
            mock.patch(
                "app.ui.main_window.QStandardPaths.writableLocation",
                return_value="/fallback-config",
            ),
        ):
            self.assertEqual(mw._settings_file(), Path("/fallback-config/PortableMSVC.ini"))


if __name__ == "__main__":
    unittest.main()
