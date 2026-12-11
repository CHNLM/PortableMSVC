"""check_update.py 纯逻辑（tag 解析 / 缺失组合判断）回归测试。

该脚本在 CI 的 ubuntu job 上运行，不依赖 PySide6；这里直接按文件路径加载，
验证「某版本哪个架构组合还没发布」的判定——失败重试与补建都依赖它。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location("check_update", ROOT / "scripts" / "check_update.py")
check_update = importlib.util.module_from_spec(_spec)
# 注册到 sys.modules：mock.patch("check_update.xxx") 与 importlib.reload 都依赖此登记
sys.modules[_spec.name] = check_update
_spec.loader.exec_module(check_update)


class ReleaseParseTest(unittest.TestCase):
    """Release → (架构组合, 清单组件版本) 的解析规则。"""

    def test_combo_from_tag_suffix(self):
        self.assertEqual(
            check_update.release_combo({"tag_name": "msvc-14.51.36231-x64_x86"}), "x64,x86"
        )
        self.assertEqual(
            check_update.release_combo({"tag_name": "msvc-14.51.36231-x64_arm64"}), "x64,arm64"
        )

    def test_legacy_tag_without_suffix_is_x64_x86(self):
        self.assertEqual(check_update.release_combo({"tag_name": "msvc-14.29.30133"}), "x64,x86")

    def test_unparsable_tag_has_no_combo(self):
        self.assertEqual(check_update.release_combo({"tag_name": "other-1.2.3"}), "")
        self.assertEqual(check_update.release_combo({}), "")

    def test_manifest_version_from_marker(self):
        """tag 是工具链版本、备注标记是清单组件版本，必须取标记值。"""
        rel = {
            "tag_name": "msvc-14.52.37025-x64_x86",
            "body": "说明\n<!-- msvc-manifest: 14.52.37032 -->\n",
        }
        self.assertEqual(check_update.manifest_version(rel), "14.52.37032")

    def test_manifest_version_falls_back_to_tag(self):
        """历史 Release 没有标记：回退为 tag 里的版本号。"""
        self.assertEqual(
            check_update.manifest_version({"tag_name": "msvc-14.52.37032-x64_x86"}), "14.52.37032"
        )
        self.assertEqual(check_update.manifest_version({"tag_name": "nonsense"}), "")

    def test_published_by_manifest_groups(self):
        releases = [
            {"tag_name": "msvc-14.52.37025-x64_x86", "body": "<!-- msvc-manifest: 14.52.37032 -->"},
            {
                "tag_name": "msvc-14.52.37025-x64_arm64",
                "body": "<!-- msvc-manifest: 14.52.37032 -->",
            },
            {"tag_name": "msvc-14.50.35717-x64_x86"},  # 历史 Release：无标记
            "not-a-dict",
            {"tag_name": "unrelated"},
        ]
        published = check_update.published_by_manifest(releases)
        self.assertEqual(published["14.52.37032"], {"x64,x86", "x64,arm64"})
        self.assertEqual(published["14.50.35717"], {"x64,x86"})

    def test_non_list_response_raises(self):
        """GitHub API 异常响应（如限流 403）是 dict 而非 list，须显式报错。"""
        with self.assertRaises(RuntimeError) as ctx:
            check_update.published_by_manifest({"message": "rate limited"})
        self.assertIn("非预期", str(ctx.exception))


class MissingCombosTest(unittest.TestCase):
    def test_both_published(self):
        published = {"14.51.36231": {"x64,x86", "x64,arm64"}}
        self.assertEqual(check_update.missing_combos("14.51.36231", published), [])

    def test_only_x86_combo_published(self):
        """x64,x86 成功、x64,arm64 失败：应只补建后者。"""
        published = {"14.51.36231": {"x64,x86"}}
        self.assertEqual(check_update.missing_combos("14.51.36231", published), ["x64,arm64"])

    def test_other_version_does_not_count(self):
        published = {"14.50.35717": {"x64,x86", "x64,arm64"}}
        self.assertEqual(
            check_update.missing_combos("14.51.36231", published), ["x64,x86", "x64,arm64"]
        )

    def test_no_releases(self):
        self.assertEqual(check_update.missing_combos("14.51.36231", {}), ["x64,x86", "x64,arm64"])


class EmitTest(unittest.TestCase):
    """emit：CI 写 GITHUB_OUTPUT，本地回退到 stdout。"""

    def test_writes_github_output_file(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "output.txt"
            with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(out)}):
                check_update.emit("updated", "true")
            self.assertIn("updated=true", out.read_text(encoding="utf-8"))

    def test_prints_without_github_output(self):
        with (
            mock.patch.dict(os.environ, {"GITHUB_OUTPUT": ""}),
            mock.patch("builtins.print") as m_print,
        ):
            check_update.emit("k", "v")
        m_print.assert_called_once_with("k=v")

    def test_falls_back_to_print_when_output_unwritable(self):
        """GITHUB_OUTPUT 指向目录（写入失败）时回退到 stdout，不抛错。"""
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "dir"
            target.mkdir()
            with (
                mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(target)}),
                mock.patch("builtins.print") as m_print,
            ):
                check_update.emit("k", "v")
        m_print.assert_called_once_with("k=v")


class _HttpResp:
    """模拟 urlopen 的上下文管理器响应（返回 JSON）。"""

    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._data


class FetchReleasesTest(unittest.TestCase):
    """fetch_releases / fetch_tags 的请求构造与异常响应防御。"""

    def test_request_url_and_token_header(self):
        with mock.patch(
            "check_update.urllib.request.urlopen",
            return_value=_HttpResp([{"tag_name": "msvc-1.2.3"}]),
        ) as uo:
            releases = check_update.fetch_releases("o/r", "tok")
        self.assertEqual(releases, [{"tag_name": "msvc-1.2.3"}])
        req = uo.call_args.args[0]
        self.assertEqual(req.full_url, f"{check_update.API}/repos/o/r/releases?per_page=100")
        self.assertEqual(req.get_header("Authorization"), "Bearer tok")
        self.assertEqual(uo.call_args.kwargs["timeout"], 60)

    def test_no_token_has_no_authorization_header(self):
        with mock.patch("check_update.urllib.request.urlopen", return_value=_HttpResp([])) as uo:
            check_update.fetch_releases("o/r", "")
        req = uo.call_args.args[0]
        self.assertIsNone(req.get_header("Authorization"))


class LatestToolsTest(unittest.TestCase):
    """latest_msvc_full / latest_sdk_build 的解析与兜底。"""

    @staticmethod
    def _catalog(version="14.42.34433.0", sdk_pid="x.windows11sdk.26100"):
        catalog = mock.Mock()
        catalog.resolve_msvc.return_value = ("14.42", "pid")
        catalog.package.return_value = {"version": version}
        catalog.resolve_sdk.return_value = sdk_pid
        return catalog

    def test_full_version_from_package(self):
        self.assertEqual(check_update.latest_msvc_full(self._catalog()), "14.42.34433")

    def test_fallback_to_display_version(self):
        self.assertEqual(check_update.latest_msvc_full(self._catalog(version="")), "14.42")

    def test_fallback_when_package_missing(self):
        catalog = self._catalog()
        catalog.package.return_value = None
        self.assertEqual(check_update.latest_msvc_full(catalog), "14.42")

    def test_sdk_build_from_package_id(self):
        self.assertEqual(check_update.latest_sdk_build(self._catalog()), "26100")


class MainStateTest(unittest.TestCase):
    """main() 三态判定：true / false / error。"""

    MSVC = "14.51.36231"

    def _run_main(self, tags=None, *, releases=None, repo="o/r", fetch_side_effect=None):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        out = Path(td.name) / "output.txt"
        catalog = self._catalog()
        env = {"GITHUB_OUTPUT": str(out), "GITHUB_REPOSITORY": repo, "GITHUB_TOKEN": "t"}

        if fetch_side_effect is not None:
            fetch_patch = mock.patch.object(
                check_update, "fetch_releases", side_effect=fetch_side_effect
            )
        else:
            payload = (
                releases if releases is not None else [{"tag_name": t} for t in (tags or set())]
            )
            fetch_patch = mock.patch.object(check_update, "fetch_releases", return_value=payload)
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(check_update, "VSCatalog", return_value=catalog),
            fetch_patch,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            code = check_update.main(["--vs", "latest"])
        text = out.read_text(encoding="utf-8") if out.exists() else ""
        return code, text

    @classmethod
    def _catalog(cls):
        catalog = mock.Mock()
        catalog.resolve_msvc.return_value = ("14.51", "pid")
        catalog.package.return_value = {"version": f"{cls.MSVC}.0"}
        catalog.resolve_sdk.return_value = "x.windows11sdk.28000"
        return catalog

    def _output(self, text: str, key: str) -> str:
        for line in text.splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1]
        return ""

    def test_new_version_needs_both_combos(self):
        code, text = self._run_main(tags={"msvc-14.50.35717-x64_x86"})
        self.assertEqual(code, 0)
        self.assertEqual(self._output(text, "updated"), "true")
        self.assertEqual(json.loads(self._output(text, "missing")), ["x64,x86", "x64,arm64"])
        self.assertEqual(self._output(text, "msvc_full"), self.MSVC)
        self.assertEqual(self._output(text, "sdk_build"), "28000")

    def test_same_version_only_missing_combo(self):
        code, text = self._run_main(tags={f"msvc-{self.MSVC}-x64_x86"})
        self.assertEqual(code, 0)
        self.assertEqual(self._output(text, "updated"), "true")
        self.assertEqual(json.loads(self._output(text, "missing")), ["x64,arm64"])

    def test_all_combos_published_no_update(self):
        tags = {f"msvc-{self.MSVC}-x64_x86", f"msvc-{self.MSVC}-x64_arm64"}
        code, text = self._run_main(tags=tags)
        self.assertEqual(code, 0)
        self.assertEqual(self._output(text, "updated"), "false")
        self.assertEqual(self._output(text, "missing"), "[]")

    def test_marker_maps_toolset_tag_to_manifest_version(self):
        """tag 是工具链版本、备注标记才是清单版本：组合齐备时应判定无更新。"""
        releases = [
            {
                "tag_name": "msvc-14.51.35000-x64_x86",
                "body": f"<!-- msvc-manifest: {self.MSVC} -->",
            },
            {
                "tag_name": "msvc-14.51.35000-x64_arm64",
                "body": f"<!-- msvc-manifest: {self.MSVC} -->",
            },
        ]
        code, text = self._run_main(releases=releases)
        self.assertEqual(code, 0)
        self.assertEqual(self._output(text, "updated"), "false")
        self.assertEqual(self._output(text, "missing"), "[]")

    def test_marker_with_missing_combo_rebuilds_only_that(self):
        releases = [
            {
                "tag_name": "msvc-14.51.35000-x64_x86",
                "body": f"<!-- msvc-manifest: {self.MSVC} -->",
            },
        ]
        code, text = self._run_main(releases=releases)
        self.assertEqual(code, 0)
        self.assertEqual(self._output(text, "updated"), "true")
        self.assertEqual(json.loads(self._output(text, "missing")), ["x64,arm64"])

    def test_manifest_error_marks_error(self):
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": ""}):
            with (
                mock.patch.object(
                    check_update, "VSCatalog", side_effect=check_update.ManifestError("boom")
                ),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                code = check_update.main(["--vs", "latest"])
        self.assertEqual(code, 1)

    def test_non_ci_treated_as_first_release(self):
        code, text = self._run_main(repo="")
        self.assertEqual(code, 0)
        self.assertEqual(self._output(text, "updated"), "true")
        self.assertEqual(json.loads(self._output(text, "missing")), ["x64,x86", "x64,arm64"])

    def test_github_api_error_marks_error(self):
        code, text = self._run_main(fetch_side_effect=RuntimeError("rate limited"))
        self.assertEqual(code, 1)
        self.assertEqual(self._output(text, "updated"), "error")
        self.assertEqual(self._output(text, "msvc_full"), self.MSVC)

    def test_unexpected_fetch_error_marks_error(self):
        """拉取 Release 时出现未知异常也要标 error（而非静默无更新）。"""
        code, text = self._run_main(fetch_side_effect=ValueError("boom"))
        self.assertEqual(code, 1)
        self.assertEqual(self._output(text, "updated"), "error")
        self.assertEqual(self._output(text, "msvc_full"), self.MSVC)

    def test_catalog_unexpected_error_marks_error(self):
        """清单解析出现未知异常时打印堆栈并标 error。"""
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        out = Path(td.name) / "output.txt"
        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(out), "GITHUB_REPOSITORY": "o/r"}),
            mock.patch.object(check_update, "VSCatalog", side_effect=ValueError("boom")),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err),
        ):
            code = check_update.main(["--vs", "latest"])
        self.assertEqual(code, 1)
        self.assertIn("Traceback", err.getvalue())
        self.assertIn("updated=error", out.read_text(encoding="utf-8"))

    def test_published_newer_skips_build(self):
        """清单版本比已发布旧（清单回退）→ 不构建。"""
        tags = {"msvc-14.60.1-x64_x86", "msvc-14.60.1-x64_arm64"}
        code, text = self._run_main(tags=tags)
        self.assertEqual(code, 0)
        self.assertEqual(self._output(text, "updated"), "false")
        self.assertEqual(self._output(text, "missing"), "[]")


class ModuleBootstrapTest(unittest.TestCase):
    """模块导入期防御：无 reconfigure 的流、PROJECT_ROOT 不在 sys.path。"""

    def test_import_tolerates_streams_without_reconfigure(self):
        stream = object()  # 没有 reconfigure 属性
        with mock.patch.object(sys, "stdout", stream), mock.patch.object(sys, "stderr", stream):
            _spec.loader.exec_module(check_update)
        self.assertTrue(callable(check_update.main))

    def test_reimport_restores_project_root_on_path(self):
        root = str(ROOT)
        try:
            while root in sys.path:
                sys.path.remove(root)
            _spec.loader.exec_module(check_update)
            self.assertIn(root, sys.path)
        finally:
            if root not in sys.path:
                sys.path.insert(0, root)


if __name__ == "__main__":
    unittest.main()
