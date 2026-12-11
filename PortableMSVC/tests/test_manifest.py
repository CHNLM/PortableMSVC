"""manifest 模块回归测试（P2-2/3：畸形 id 防御、insiders 死代码移除）。"""

from __future__ import annotations

import builtins
import http.client
import json
import ssl
import sys
import types
import unittest
import urllib.error
from unittest import mock

from app.core import manifest as manifest_mod
from app.core.manifest import VSCatalog


class CollectVersionsDefensiveTest(unittest.TestCase):
    """畸形包 id 不得导致 IndexError 崩溃。"""

    def _catalog(self, packages: dict) -> VSCatalog:
        obj = VSCatalog.__new__(VSCatalog)
        obj.packages = packages
        obj.msvc_versions = {}
        obj.sdk_versions = {}
        obj.preview = False
        return obj

    def test_malformed_ids_do_not_crash(self):
        obj = self._catalog(
            {
                # 段数不足 / 版本段非数字 / 正常的 SDK 组件
                "microsoft.vc.tools.hostx64.targetx64.base": [{}],
                "microsoft.vc.14.42.tools.hostx64.targetx64.base": [{}],
                "microsoft.visualstudio.component.windows10sdk.26100": [{}],
            }
        )
        obj._collect_versions()  # 不应抛异常
        self.assertIn("14.42", obj.msvc_versions)
        self.assertIn("26100", obj.sdk_versions)

    def test_preview_filtering(self):
        obj = self._catalog(
            {
                "microsoft.vc.14.43.tools.hostx64.targetx64.base": [{}],
                "microsoft.vc.preview.tools.hostx64.targetx64": [{"version": "14.43.12345.0"}],
            }
        )
        obj._collect_versions()
        # 预览版对应版本被剔除（14.43 来自 preview 包）
        self.assertNotIn("14.43", obj.msvc_versions)

    def test_preview_pkg_missing_version_field_no_crash(self):
        """P2-5：preview 包缺 version 字段（清单结构变化）时不崩溃。"""
        obj = self._catalog(
            {
                "microsoft.vc.14.43.tools.hostx64.targetx64.base": [{}],
                "microsoft.vc.preview.tools.hostx64.targetx64": [{"no_version": 1}],
            }
        )
        obj._collect_versions()  # 不应抛 KeyError / IndexError
        self.assertIn("14.43", obj.msvc_versions, "缺 version 字段时不应误删正式版本")

    def test_short_package_id_no_crash(self):
        """P3-5：包 id 段数不足（结构变化）时不崩溃，且不产生垃圾版本。"""
        obj = self._catalog(
            {
                "microsoft.vc.tools.hostx64.targetx64.base": [{}],  # 段数不足
                "microsoft.vc.14.42.tools.hostx64.targetx64.base": [{}],
            }
        )
        obj._collect_versions()
        self.assertNotIn("tools", obj.msvc_versions)
        self.assertIn("14.42", obj.msvc_versions)


class InsidersRemovedTest(unittest.TestCase):
    """P2-3：insiders 通道死代码已移除。"""

    def test_manifest_urls_are_plain_strings(self):
        for vs, url in manifest_mod.MANIFEST_URLS.items():
            self.assertIsInstance(url, str, f"{vs} 的清单 URL 应为字符串")
            self.assertNotIn("insiders", url)

    def test_catalog_signature_has_no_insiders(self):
        import inspect

        sig = inspect.signature(VSCatalog.__init__)
        self.assertNotIn("insiders", sig.parameters)


class VersionResolveTest(unittest.TestCase):
    """P2-4：版本号支持精确 / 完整版本号 / 主版本前缀模糊匹配。"""

    def _catalog(self) -> VSCatalog:
        obj = VSCatalog.__new__(VSCatalog)
        obj.packages = {}
        obj.msvc_versions = {
            "14.40": "microsoft.vc.14.40.tools.hostx64.targetx64.base",
            "14.42": "microsoft.vc.14.42.tools.hostx64.targetx64.base",
        }
        obj.sdk_versions = {
            "22621": "microsoft.visualstudio.component.windows11sdk.22621",
            "26100": "microsoft.visualstudio.component.windows11sdk.26100",
        }
        obj.preview = False
        return obj

    def test_exact_match(self):
        cat = self._catalog()
        display, _ = cat.resolve_msvc("14.42")
        self.assertEqual(display, "14.42")
        self.assertEqual(
            cat.resolve_sdk("26100"), "microsoft.visualstudio.component.windows11sdk.26100"
        )

    def test_empty_uses_latest(self):
        cat = self._catalog()
        display, _ = cat.resolve_msvc("")
        self.assertEqual(display, "14.42")
        self.assertEqual(cat.resolve_sdk(""), "microsoft.visualstudio.component.windows11sdk.26100")

    def test_full_msvc_version_prefix_match(self):
        """输入完整版本号 14.42.34433 → 归一化为主版本 14.42。"""
        cat = self._catalog()
        display, pid = cat.resolve_msvc("14.42.34433")
        self.assertEqual(display, "14.42")
        self.assertIn("14.42", pid)

    def test_full_sdk_version_prefix_match(self):
        """输入完整 SDK 版本号 10.0.26100.0 → 归一化为 build 号 26100。"""
        cat = self._catalog()
        pid = cat.resolve_sdk("10.0.26100.0")
        self.assertEqual(pid, "microsoft.visualstudio.component.windows11sdk.26100")

    def test_major_version_unique_match(self):
        """主版本号前缀匹配唯一候选时返回。"""
        obj = self._catalog()
        obj.msvc_versions = {"14.42": obj.msvc_versions["14.42"]}
        display, _ = obj.resolve_msvc("14.4")
        self.assertEqual(display, "14.42")

    def test_ambiguous_prefix_raises(self):
        """前缀匹配到多个候选时报错而不是随机选一个。"""
        cat = self._catalog()
        with self.assertRaises(manifest_mod.ManifestError) as ctx:
            cat.resolve_msvc("14.4")  # 14.40 与 14.42 均匹配
        self.assertIn("多个候选", str(ctx.exception))

    def test_unknown_version_raises(self):
        cat = self._catalog()
        with self.assertRaises(manifest_mod.ManifestError):
            cat.resolve_msvc("99.99")
        with self.assertRaises(manifest_mod.ManifestError):
            cat.resolve_sdk("99999")

    def test_empty_versions_raises_manifest_error(self):
        """P1-1：版本集合为空时应抛 ManifestError，而非裸 ValueError。"""
        obj = VSCatalog.__new__(VSCatalog)
        obj.packages = {}
        obj.msvc_versions = {}
        obj.sdk_versions = {}
        obj.preview = False
        with self.assertRaises(manifest_mod.ManifestError) as ctx:
            obj.resolve_msvc("")
        self.assertIn("MSVC", str(ctx.exception))
        with self.assertRaises(manifest_mod.ManifestError) as ctx:
            obj.resolve_sdk("")
        self.assertIn("Windows SDK", str(ctx.exception))


class FindPayloadTest(unittest.TestCase):
    """附加组件（CMake/vcpkg）按架构变体挑 payload。"""

    def _catalog(self, packages: dict) -> VSCatalog:
        obj = VSCatalog.__new__(VSCatalog)
        obj.packages = packages
        return obj

    def test_selects_variant_by_filename(self):
        obj = self._catalog(
            {
                "microsoft.visualstudio.vc.cmake": [
                    {"payloads": [{"fileName": "Microsoft.VisualStudio.VC.CMake.x64.vsix"}]},
                    {"payloads": [{"fileName": "Microsoft.VisualStudio.VC.CMake.arm64.vsix"}]},
                ],
            }
        )
        hit = obj.find_payload("microsoft.visualstudio.vc.cmake", ".arm64.vsix")
        self.assertEqual(hit["fileName"], "Microsoft.VisualStudio.VC.CMake.arm64.vsix")

    def test_case_insensitive(self):
        obj = self._catalog({"pkg": [{"payloads": [{"fileName": "Payload.VSIX"}]}]})
        self.assertIsNotNone(obj.find_payload("PKG", ".vsix"))

    def test_missing_returns_none(self):
        obj = self._catalog({"pkg": [{"payloads": [{"fileName": "a.zip"}]}]})
        self.assertIsNone(obj.find_payload("pkg", ".vsix"))
        self.assertIsNone(obj.find_payload("absent", ".vsix"))


# ------------------------------------------------------------------ 网络层


class _Resp:
    """模拟 urlopen 的上下文管理器响应（返回 JSON）。"""

    def __init__(self, payload: dict):
        self._data = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._data


def _cert_error() -> urllib.error.URLError:
    return urllib.error.URLError(ssl.SSLCertVerificationError("bad cert"))


class FetchJsonTest(unittest.TestCase):
    """_fetch_json：URL 转义 / UA / ssl_context 透传。"""

    def test_request_sanitized_and_user_agent(self):
        with mock.patch(
            "app.core.manifest.urllib.request.urlopen", return_value=_Resp({"ok": 1})
        ) as uo:
            data = manifest_mod._fetch_json("https://x/a b/c.json")
        self.assertEqual(data, {"ok": 1})
        req = uo.call_args.args[0]
        self.assertEqual(req.full_url, "https://x/a%20b/c.json")
        self.assertEqual(req.get_header("User-agent"), manifest_mod.USER_AGENT)

    def test_ssl_context_forwarded(self):
        ctx = object()
        with mock.patch("app.core.manifest.urllib.request.urlopen", return_value=_Resp({})) as uo:
            manifest_mod._fetch_json("https://x/a.json", ssl_context=ctx)
        self.assertIs(uo.call_args.kwargs["context"], ctx)

    def test_transient_error_retried_then_succeeds(self):
        """网络抖动（HTTPException / URLError）应退避重试，最终成功返回。"""
        with (
            mock.patch(
                "app.core.manifest.urllib.request.urlopen",
                side_effect=[http.client.RemoteDisconnected("drop"), _Resp({"ok": 3})],
            ) as uo,
            mock.patch("app.core.manifest.time.sleep") as m_sleep,
        ):
            data = manifest_mod._fetch_json("https://x/a.json")
        self.assertEqual(data, {"ok": 3})
        self.assertEqual(uo.call_count, 2)
        m_sleep.assert_called_once()

    def test_retry_exhausted_raises_last_error(self):
        with (
            mock.patch(
                "app.core.manifest.urllib.request.urlopen",
                side_effect=urllib.error.URLError(OSError("dns")),
            ) as uo,
            mock.patch("app.core.manifest.time.sleep"),
        ):
            with self.assertRaises(urllib.error.URLError):
                manifest_mod._fetch_json("https://x/a.json")
        self.assertEqual(uo.call_count, manifest_mod.MAX_RETRIES)

    def test_cert_error_not_retried(self):
        """证书错误重试无意义，应立即抛出交给 certifi 回退逻辑。"""
        with (
            mock.patch("app.core.manifest.urllib.request.urlopen", side_effect=_cert_error()) as uo,
            mock.patch("app.core.manifest.time.sleep") as m_sleep,
        ):
            with self.assertRaises(urllib.error.URLError):
                manifest_mod._fetch_json("https://x/a.json")
        self.assertEqual(uo.call_count, 1)
        m_sleep.assert_not_called()

    def test_invalid_url_not_retried(self):
        with (
            mock.patch(
                "app.core.manifest.urllib.request.urlopen",
                side_effect=http.client.InvalidURL("bad url"),
            ) as uo,
            mock.patch("app.core.manifest.time.sleep") as m_sleep,
        ):
            with self.assertRaises(http.client.InvalidURL):
                manifest_mod._fetch_json("https://x/a.json")
        self.assertEqual(uo.call_count, 1)
        m_sleep.assert_not_called()


class CertFallbackTest(unittest.TestCase):
    """_load_with_cert_fallback：证书失败时的 certifi 回退与错误分类。"""

    def test_cert_error_without_certifi_raises_manifest_error(self):
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "certifi":
                raise ModuleNotFoundError("No module named 'certifi'")
            return real_import(name, *args, **kwargs)

        with (
            mock.patch("builtins.__import__", side_effect=fake_import),
            mock.patch("app.core.manifest.urllib.request.urlopen", side_effect=_cert_error()),
        ):
            with self.assertRaises(manifest_mod.ManifestError) as ctx:
                manifest_mod._load_with_cert_fallback("https://x/a.json")
        self.assertIn("certifi", str(ctx.exception))

    def test_cert_error_with_certifi_retries_with_context(self):
        fake_certifi = types.SimpleNamespace(where=lambda: "ca.pem")
        ctx = object()
        with (
            mock.patch.dict(sys.modules, {"certifi": fake_certifi}),
            mock.patch("app.core.manifest.ssl.create_default_context", return_value=ctx) as m_ctx,
            mock.patch(
                "app.core.manifest.urllib.request.urlopen",
                side_effect=[_cert_error(), _Resp({"ok": 2})],
            ) as uo,
        ):
            data = manifest_mod._load_with_cert_fallback("https://x/a.json")
        self.assertEqual(data, {"ok": 2})
        m_ctx.assert_called_once_with(cafile="ca.pem")
        self.assertEqual(uo.call_count, 2)
        self.assertIs(uo.call_args.kwargs["context"], ctx)

    def test_non_cert_error_propagates(self):
        with (
            mock.patch(
                "app.core.manifest.urllib.request.urlopen",
                side_effect=urllib.error.URLError(OSError("dns")),
            ),
            mock.patch("app.core.manifest.time.sleep"),
        ):
            with self.assertRaises(urllib.error.URLError):
                manifest_mod._load_with_cert_fallback("https://x/a.json")


CHANNEL = {
    "channelItems": [
        {
            "id": "Microsoft.VisualStudio.Manifests.VisualStudio",
            "payloads": [{"url": "https://x/vs.json"}],
        },
        {
            "id": "Microsoft.VisualStudio.Product.BuildTools",
            "localizedResources": [{"language": "en-us", "license": "https://lic"}],
        },
    ]
}

VS_MANIFEST = {
    "packages": [
        {"id": "Microsoft.VC.14.42.Tools.Hostx64.Targetx64.Base", "version": "14.42.34433.0"},
        {"id": "microsoft.visualstudio.component.windows11sdk.26100"},
    ]
}


class CatalogInitTest(unittest.TestCase):
    """VSCatalog.__init__：通道 → 功能清单 → 包索引/版本收集。"""

    def test_packages_indexed_and_versions_collected(self):
        with mock.patch(
            "app.core.manifest._load_with_cert_fallback", side_effect=[CHANNEL, VS_MANIFEST]
        ) as m_load:
            cat = VSCatalog("latest")
        self.assertIn("microsoft.vc.14.42.tools.hostx64.targetx64.base", cat.packages)
        self.assertIn("14.42", cat.msvc_versions)
        self.assertIn("26100", cat.sdk_versions)
        m_load.assert_any_call(manifest_mod.MANIFEST_URLS["latest"])
        m_load.assert_any_call("https://x/vs.json")

    def test_missing_manifest_item_raises(self):
        with mock.patch(
            "app.core.manifest._load_with_cert_fallback", return_value={"channelItems": []}
        ):
            with self.assertRaises(manifest_mod.ManifestError) as ctx:
                VSCatalog("latest")
        self.assertIn("Microsoft.VisualStudio.Manifests.VisualStudio", str(ctx.exception))


class PackageSelectTest(unittest.TestCase):
    """package()：按语言挑变体，缺失返回 None。"""

    def _catalog(self, packages: dict) -> VSCatalog:
        obj = VSCatalog.__new__(VSCatalog)
        obj.packages = packages
        return obj

    def test_prefers_requested_language(self):
        cat = self._catalog(
            {
                "pkg": [
                    {"language": "zh-CN", "id": "zh"},
                    {"language": "en-US", "id": "en"},
                ]
            }
        )
        self.assertEqual(cat.package("PKG")["id"], "en")

    def test_lang_none_returns_first(self):
        cat = self._catalog(
            {
                "pkg": [
                    {"language": "zh-CN", "id": "zh"},
                    {"language": "en-US", "id": "en"},
                ]
            }
        )
        self.assertEqual(cat.package("pkg", lang=None)["id"], "zh")

    def test_missing_returns_none(self):
        self.assertIsNone(self._catalog({}).package("absent"))


class LicenseUrlTest(unittest.TestCase):
    """license_url()：取 BuildTools 组件的英文许可地址，缺项时回退。"""

    def _catalog(self, channel: dict) -> VSCatalog:
        obj = VSCatalog.__new__(VSCatalog)
        obj.channel = channel
        return obj

    def test_license_from_channel(self):
        self.assertEqual(self._catalog(CHANNEL).license_url(), "https://lic")

    def test_fallback_when_missing(self):
        url = self._catalog({"channelItems": []}).license_url()
        self.assertTrue(url.startswith("https://visualstudio.microsoft.com/"))


if __name__ == "__main__":
    unittest.main()
