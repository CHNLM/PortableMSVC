"""Pipeline.run() 编排集成测试。

此前所有测试都直接调用私有方法，主流程 run() 本身无覆盖（许可校验、
取消/异常兜底、打包开关、进度映射、下载缓存清理均无人验证）。
这里用桩替换下载/解包等重步骤，只验证 run() 的编排逻辑。
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core.models import CancelledError, PipelineConfig
from app.core.pipeline import Pipeline


class _StubPipeline(Pipeline):
    """替换耗时的下载/解包步骤，保留 run() 的完整编排。"""

    def __init__(self, cfg: PipelineConfig, **kwargs):
        super().__init__(cfg, **kwargs)
        self.calls: list[str] = []

    def _download_msvc(self, catalog, msvc_ver):
        self.calls.append("msvc")

    def _download_sdk(self, catalog, sdk_pid):
        self.calls.append("sdk")

    def _post_process(self, msvc_ver):
        self.calls.append("post")
        self._progress(90)

    def _write_setup_bats(self, msvc_ver, result):
        self.calls.append("bats")
        result.setup_bats.append(self.msvc_dir / "setup_x64.bat")


class RunFlowTest(unittest.TestCase):
    """run() 成功 / 失败 / 取消 / 打包开关的端到端编排。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msvcgui_run_"))
        self.cfg = PipelineConfig(output_dir=self.tmp, targets=["x64"])

        patcher = mock.patch("app.core.pipeline.VSCatalog")
        self.addCleanup(patcher.stop)
        self.catalog_cls = patcher.start()
        self.catalog = self.catalog_cls.return_value
        self.catalog.resolve_msvc.return_value = (
            "14.42",
            "microsoft.vc.14.42.tools.hostx64.targetx64.base",
        )
        self.catalog.resolve_sdk.return_value = (
            "microsoft.visualstudio.component.windows11sdk.26100"
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fake_pack(self, archive: Path):
        def fake_pack(src, dest, log=None, level=5, is_cancelled=None, on_progress=None):
            for pct in (0, 50, 100):
                if on_progress:
                    on_progress(pct)
            archive.write_bytes(b"7z")
            return archive

        return fake_pack

    def test_success_flow(self):
        progress: list[int] = []
        p = _StubPipeline(self.cfg, on_progress=progress.append)
        archive = self.tmp / "PortableMSVC.7z"

        with mock.patch(
            "app.core.pipeline.pack_dir", side_effect=self._fake_pack(archive)
        ) as m_pack:
            result = p.run()

        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.msvc_version, "14.42")
        self.assertEqual(result.sdk_version, "10.0.26100.0")
        self.assertEqual(result.archive, archive)
        self.assertEqual(result.setup_bats, [p.msvc_dir / "setup_x64.bat"])
        self.assertEqual(p.calls, ["msvc", "sdk", "post", "bats"])

        self.catalog_cls.assert_called_once_with("latest", preview=False)
        self.assertEqual(m_pack.call_args.kwargs["level"], 5)
        # 打包进度经 run() 内的映射落到 92-100（真实执行生产代码的回调）
        self.assertEqual(progress[-1], 100)
        self.assertIn(92, progress)
        self.assertIn(96, progress)
        self.assertTrue(p.msvc_dir.is_dir(), "工具链目录应保留")
        self.assertFalse(p.downloads_dir.exists(), "下载缓存应被清理")

    def test_license_not_accepted_aborts(self):
        cfg = PipelineConfig(output_dir=self.tmp, targets=["x64"], accept_license=False)
        p = _StubPipeline(cfg)
        with mock.patch("app.core.pipeline.pack_dir") as m_pack:
            result = p.run()
        self.assertFalse(result.ok)
        self.assertIn("许可", result.error)
        self.assertEqual(p.calls, [], "未接受许可时不得开始下载")
        m_pack.assert_not_called()

    def test_invalid_config_returns_early(self):
        cfg = PipelineConfig(output_dir=self.tmp, targets=[])
        p = _StubPipeline(cfg)
        result = p.run()
        self.assertFalse(result.ok)
        self.assertIn("至少需要选择一个目标架构", result.error)
        self.assertEqual(p.calls, [])
        self.catalog_cls.assert_not_called()

    def test_cancelled_returns_cancelled_result(self):
        p = _StubPipeline(self.cfg)
        p._download_msvc = mock.Mock(side_effect=CancelledError("操作已取消"))
        result = p.run()
        self.assertFalse(result.ok)
        self.assertTrue(result.cancelled)
        self.assertEqual(result.error, "操作已取消")

    def test_exception_is_reported_with_traceback_log(self):
        logs: list[str] = []
        p = _StubPipeline(self.cfg, on_log=logs.append)
        p._download_msvc = mock.Mock(side_effect=RuntimeError("boom"))
        result = p.run()
        self.assertFalse(result.ok)
        self.assertFalse(result.cancelled)
        self.assertEqual(result.error, "RuntimeError: boom")
        self.assertTrue(any("Traceback" in line for line in logs), "完整堆栈应写入日志")

    def test_pack_disabled_skips_archive(self):
        cfg = PipelineConfig(output_dir=self.tmp, targets=["x64"], pack=False)
        p = _StubPipeline(cfg)
        with mock.patch("app.core.pipeline.pack_dir") as m_pack:
            result = p.run()
        self.assertTrue(result.ok, result.error)
        self.assertIsNone(result.archive)
        m_pack.assert_not_called()

    def test_cancel_during_pack_returns_cancelled(self):
        p = _StubPipeline(self.cfg)
        with mock.patch(
            "app.core.pipeline.pack_dir", side_effect=CancelledError("打包已被用户取消")
        ):
            result = p.run()
        self.assertTrue(result.cancelled)
        self.assertFalse(result.ok)
        self.assertIn("打包", result.error)


if __name__ == "__main__":
    unittest.main()
