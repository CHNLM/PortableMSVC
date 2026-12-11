"""PipelineWorker 冒烟测试（QThread 信号转发与执行分支）。

无 PySide6 的环境自动跳过；CI 通过 PORTABLEMSVC_SKIP_GUI=1 显式跳过。
本地用项目 .venv 运行。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import unittest
from pathlib import Path
from unittest import mock

# CI 显式开关：把“故意不跑 GUI 用例”写成配置，而不是依赖“恰好没装 PySide6”
GUI_DISABLED_BY_ENV = bool(os.environ.get("PORTABLEMSVC_SKIP_GUI"))

try:
    from PySide6.QtWidgets import QApplication

    from app.core.models import CancelledError, EnvCheck, PipelineConfig, PipelineResult
    from app.workers import catalog_worker as catalog_mod
    from app.workers import pipeline_worker as worker_mod

    HAS_QT = True
except ImportError:  # 未安装 PySide6 或缺少 Qt 系统库：跳过 GUI 冒烟测试
    HAS_QT = False

SKIP_REASON = (
    "CI 显式跳过 GUI 冒烟（PORTABLEMSVC_SKIP_GUI=1）"
    if GUI_DISABLED_BY_ENV
    else "需要 PySide6（本地请用项目 .venv 运行）"
)
HAS_QT = HAS_QT and not GUI_DISABLED_BY_ENV


def _ensure_app():
    return QApplication.instance() or QApplication([])


@unittest.skipUnless(HAS_QT, SKIP_REASON)
class PipelineWorkerSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = _ensure_app()

    def setUp(self):
        self.cfg = PipelineConfig(output_dir=Path("."))

    @staticmethod
    def _collect(worker):
        out = {
            "progress": [],
            "log": [],
            "checks": None,
            "result": None,
            "cancelled": 0,
            "failed": None,
        }
        worker.progress.connect(out["progress"].append)
        worker.log.connect(out["log"].append)
        worker.env_checks_done.connect(lambda checks: out.__setitem__("checks", checks))
        worker.succeeded.connect(lambda result: out.__setitem__("result", result))
        worker.cancelled.connect(lambda: out.__setitem__("cancelled", out["cancelled"] + 1))
        worker.failed.connect(lambda msg: out.__setitem__("failed", msg))
        return out

    def test_check_only_emits_env_checks(self):
        worker = worker_mod.PipelineWorker(self.cfg, check_only=True)
        out = self._collect(worker)
        checks = [EnvCheck("网络连通", "info", "ok")]

        with mock.patch.object(worker_mod.environment, "run_checks", return_value=checks) as m_run:
            worker.run()

        self.assertEqual(out["checks"], checks)
        self.assertEqual(out["cancelled"], 0)
        self.assertEqual(m_run.call_args.args[0], Path("."))
        self.assertTrue(callable(m_run.call_args.kwargs["is_cancelled"]))

    def test_check_only_cancel_emits_cancelled(self):
        worker = worker_mod.PipelineWorker(self.cfg, check_only=True)
        out = self._collect(worker)

        with mock.patch.object(
            worker_mod.environment, "run_checks", side_effect=CancelledError("已取消")
        ):
            worker.run()

        self.assertEqual(out["cancelled"], 1)
        self.assertIsNone(out["checks"])

    def test_success_forwards_log_progress_and_result(self):
        class _FakePipeline:
            def __init__(self, cfg, on_log=None, on_progress=None, is_cancelled=None):
                self.on_log = on_log
                self.on_progress = on_progress

            def run(self):
                self.on_log("hello")
                self.on_progress(42)
                return PipelineResult(ok=True, msvc_version="14.42")

        worker = worker_mod.PipelineWorker(self.cfg)
        out = self._collect(worker)

        with mock.patch.object(worker_mod, "Pipeline", _FakePipeline):
            worker.run()

        self.assertEqual(out["log"], ["hello"])
        self.assertEqual(out["progress"], [42])
        self.assertIsNotNone(out["result"])
        self.assertTrue(out["result"].ok)
        self.assertEqual(out["result"].msvc_version, "14.42")

    def test_failed_result_emits_message(self):
        class _FailPipeline:
            def __init__(self, *args, **kwargs):
                pass

            def run(self):
                return PipelineResult(ok=False, error="构建失败")

        worker = worker_mod.PipelineWorker(self.cfg)
        out = self._collect(worker)

        with mock.patch.object(worker_mod, "Pipeline", _FailPipeline):
            worker.run()

        self.assertEqual(out["failed"], "构建失败")
        self.assertIsNone(out["result"])

    def test_cancelled_result_emits_cancelled(self):
        class _CancelledPipeline:
            def __init__(self, *args, **kwargs):
                pass

            def run(self):
                return PipelineResult(ok=False, cancelled=True, error="用户取消")

        worker = worker_mod.PipelineWorker(self.cfg)
        out = self._collect(worker)

        with mock.patch.object(worker_mod, "Pipeline", _CancelledPipeline):
            worker.run()

        self.assertEqual(out["cancelled"], 1)
        self.assertIsNone(out["result"])

    def test_cancel_flag_wins_over_ok_result(self):
        class _OkPipeline:
            def __init__(self, *args, **kwargs):
                pass

            def run(self):
                return PipelineResult(ok=True)

        worker = worker_mod.PipelineWorker(self.cfg)
        worker.cancel()
        out = self._collect(worker)

        with mock.patch.object(worker_mod, "Pipeline", _OkPipeline):
            worker.run()

        self.assertEqual(out["cancelled"], 1)
        self.assertIsNone(out["result"])

    def test_exception_emits_failed(self):
        class _BoomPipeline:
            def __init__(self, *args, **kwargs):
                pass

            def run(self):
                raise ValueError("kaboom")

        worker = worker_mod.PipelineWorker(self.cfg)
        out = self._collect(worker)

        with mock.patch.object(worker_mod, "Pipeline", _BoomPipeline):
            worker.run()

        self.assertEqual(out["failed"], "ValueError: kaboom")
        self.assertIsNone(out["result"])


@unittest.skipUnless(HAS_QT, SKIP_REASON)
class CatalogWorkerSmokeTest(unittest.TestCase):
    """CatalogWorker：清单版本拉取成功/失败信号。"""

    @classmethod
    def setUpClass(cls):
        cls._app = _ensure_app()

    def test_emits_sorted_versions(self):
        class _FakeCatalog:
            def __init__(self, vs, preview=False):
                self.msvc_versions = {"14.4": "a", "14.42": "b"}
                self.sdk_versions = {"26100": "c", "28000": "d"}

        out = {}
        worker = catalog_mod.CatalogWorker("latest")
        worker.versions.connect(lambda data: out.update(data))

        with mock.patch.object(catalog_mod, "VSCatalog", _FakeCatalog):
            worker.run()

        self.assertEqual(out["msvc"], ["14.42", "14.4"])
        self.assertEqual(out["sdk"], ["28000", "26100"])

    def test_failure_emits_message(self):
        class _BoomCatalog:
            def __init__(self, *args, **kwargs):
                raise RuntimeError("manifest down")

        failures: list[str] = []
        worker = catalog_mod.CatalogWorker("latest")
        worker.failed.connect(failures.append)

        with mock.patch.object(catalog_mod, "VSCatalog", _BoomCatalog):
            worker.run()

        self.assertEqual(failures, ["RuntimeError: manifest down"])


if __name__ == "__main__":
    unittest.main()
