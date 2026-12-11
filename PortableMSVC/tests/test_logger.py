"""logger 模块回归测试（P2-10 补覆盖：落盘 / 轮转）。"""

from __future__ import annotations

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.utils import logger


class LoggerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_log_"))

    def tearDown(self):
        logger._log_file = None
        logger._oserror_reported = False
        logger.MAX_LOG_BYTES = 5 * 1024 * 1024  # 还原默认
        logger.MAX_BACKUPS = 3
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_log_file_accessor(self):
        logger._log_file = None
        self.assertIsNone(logger.log_file())
        path = logger.setup_log_file(self.tmp)
        self.assertEqual(logger.log_file(), path)

    def test_setup_creates_logs_dir(self):
        path = logger.setup_log_file(self.tmp)
        self.assertEqual(path, self.tmp / "logs" / "app.log")
        self.assertTrue((self.tmp / "logs").is_dir())

    def test_write_line_creates_file_with_timestamp(self):
        path = logger.setup_log_file(self.tmp)
        logger.write_line("hello world")
        content = path.read_text(encoding="utf-8")
        self.assertIn("hello world", content)
        self.assertIn("[", content)  # 带时间戳 [HH:MM:SS]

    def test_write_without_setup_is_noop(self):
        logger._log_file = None
        logger.write_line("should-not-crash")  # 不抛错即可

    def test_rotation_creates_backup(self):
        path = logger.setup_log_file(self.tmp)
        logger.MAX_LOG_BYTES = 64
        logger.MAX_BACKUPS = 1
        logger.write_line("x" * 200)  # 第一次写：创建 app.log（已超限）
        logger.write_line("y" * 200)  # 第二次写：触发轮转
        self.assertTrue(path.exists())
        self.assertTrue(path.with_name("app.log.1").exists(), "超限后应生成轮转备份 app.log.1")
        # 轮转后新文件只含第二次写入内容
        self.assertIn("y" * 200, path.read_text(encoding="utf-8"))
        self.assertNotIn("x" * 200, path.read_text(encoding="utf-8"))

    def test_rotation_noop_below_limit(self):
        path = logger.setup_log_file(self.tmp)
        path.write_text("small", encoding="utf-8")
        logger._rotate_if_needed(path)
        self.assertTrue(path.exists())
        self.assertFalse(path.with_name("app.log.1").exists())

    def test_rotation_shifts_existing_backups(self):
        """多份备份按序后移（.2→.3、.1→.2），最新日志落到 .1。"""
        path = logger.setup_log_file(self.tmp)
        logger.MAX_LOG_BYTES = 10
        logger.MAX_BACKUPS = 3
        path.write_text("x" * 100, encoding="utf-8")
        path.with_name("app.log.1").write_text("old1", encoding="utf-8")
        path.with_name("app.log.2").write_text("old2", encoding="utf-8")

        logger._rotate_if_needed(path)

        self.assertFalse(path.exists())
        self.assertEqual(path.with_name("app.log.1").read_text(encoding="utf-8"), "x" * 100)
        self.assertEqual(path.with_name("app.log.2").read_text(encoding="utf-8"), "old1")
        self.assertEqual(path.with_name("app.log.3").read_text(encoding="utf-8"), "old2")

    def test_rotation_oserror_ignored(self):
        """轮转目标被占用（如 app.log.1 是目录）时静默跳过，不影响日志文件。"""
        path = logger.setup_log_file(self.tmp)
        logger.MAX_LOG_BYTES = 10
        logger.MAX_BACKUPS = 1
        path.write_text("y" * 100, encoding="utf-8")
        path.with_name("app.log.1").mkdir()

        logger._rotate_if_needed(path)  # 不应抛错

        self.assertTrue(path.exists())

    def test_write_failure_reported_once(self):
        """落盘失败不影响主流程，且仅向 stderr 提示一次。"""
        logger.setup_log_file(self.tmp)
        logger._oserror_reported = False
        err = io.StringIO()
        with (
            mock.patch("app.utils.logger.Path.open", side_effect=OSError("access denied")),
            contextlib.redirect_stderr(err),
        ):
            logger.write_line("one")
            logger.write_line("two")
        self.assertEqual(err.getvalue().count("日志写入失败"), 1, "重复失败不应刷屏")

    def test_exe_dir_dev_mode(self):
        expected = Path(logger.__file__).resolve().parents[2]
        self.assertEqual(logger.exe_dir(), expected)

    def test_exe_dir_frozen(self):
        exe = self.tmp / "PortableMSVC.exe"
        with (
            mock.patch.object(logger.sys, "frozen", True, create=True),
            mock.patch.object(logger.sys, "executable", str(exe)),
        ):
            self.assertEqual(logger.exe_dir(), exe.resolve().parent)

    def test_is_compiled_dev_mode(self):
        with mock.patch.object(logger, "__compiled__", False, create=True):
            self.assertFalse(logger.is_compiled())

    def test_is_compiled_pyinstaller(self):
        with mock.patch.object(logger.sys, "frozen", True, create=True):
            self.assertTrue(logger.is_compiled())

    def test_is_compiled_nuitka(self):
        with mock.patch.object(logger, "__compiled__", True, create=True):
            self.assertTrue(logger.is_compiled())


if __name__ == "__main__":
    unittest.main()
