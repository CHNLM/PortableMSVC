"""后台任务：从 VS 清单拉取可用的 MSVC / Windows SDK 版本。

界面用它填充“可用版本”菜单，避免用户手输版本号后等到下载阶段才发现不存在。
"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ..core.common import version_key
from ..core.manifest import VSCatalog


class CatalogWorker(QThread):
    """拉取清单版本列表；成功发 versions（降序），失败发 failed。"""

    versions = Signal(object)  # {"msvc": list[str], "sdk": list[str]}
    failed = Signal(str)

    def __init__(self, vs: str, preview: bool = False, parent=None):
        super().__init__(parent)
        self._vs = vs
        self._preview = preview

    def run(self):
        try:
            catalog = VSCatalog(self._vs, preview=self._preview)
            self.versions.emit(
                {
                    "msvc": sorted(catalog.msvc_versions, key=version_key, reverse=True),
                    "sdk": sorted(catalog.sdk_versions, key=version_key, reverse=True),
                }
            )
        except Exception as exc:  # noqa: BLE001 —— 线程兜底，错误交给界面提示
            self.failed.emit(f"{type(exc).__name__}: {exc}")
