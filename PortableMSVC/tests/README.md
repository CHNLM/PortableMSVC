# 测试目录说明

本目录是 PortableMSVC 的单元测试与冒烟测试集合。目标是：**不依赖网络、不依赖 GUI 环境也能跑核心逻辑**，并在有 PySide6 时额外验证界面与后台线程。

- 测试框架：Python 标准库 `unittest` + `unittest.mock`（未引入 pytest）
- 当前规模：298 个用例（16 个 GUI 冒烟在无 PySide6 或 CI 显式跳过）
- 覆盖率门禁（coverage.py 行覆盖）：`app/core` 与 `app/utils` 100%，由 CI 强制
- 入口说明见 [__init__.py](__init__.py)：把项目根加入 `sys.path`，因此 core 层可直接 `from app.core...`

## 运行方式

所有命令均在项目根 `PortableMSVC/` 下执行。

| 场景 | 命令 | 说明 |
|---|---|---|
| 仅核心逻辑（标准库 Python） | `python -m unittest discover -s tests -q` | UI/worker 用例自动跳过（16 个） |
| 全量（含 UI/worker） | `.venv\Scripts\python.exe -m unittest discover -s tests -q` | Windows 本地开发环境；需 PySide6 |
| Linux/macOS 全量 | `.venv/bin/python -m unittest discover -s tests -q` | 同上 |
| 单文件 | `python -m unittest tests.test_downloader -v` | 调试单个模块时使用 |
| 单用例 | `python -m unittest tests.test_pipeline_run.RunFlowTest.test_success_flow -v` | 精确定位失败 |
| 失败即停 | `python -m unittest discover -s tests -f` | 适合本地快速迭代 |

> GUI 测试使用 `QT_QPA_PLATFORM=offscreen`，模块导入前已经设置；无需显示器。

## 测试文件索引

| 文件 | 被测对象 | 重点场景 |
|---|---|---|
| [test_models.py](test_models.py) | `PipelineConfig.validate` | 未知 VS/主机/目标架构、空目标、空输出目录 |
| [test_manifest.py](test_manifest.py) | `app.core.manifest` | 畸形包 id 防御、版本解析、网络层、certifi 回退、`package()` 语言选择、`license_url()` |
| [test_downloader.py](test_downloader.py) | `app.core.downloader` | 缓存命中、SHA 校验重试、416 续传、取消清理、206 续传、重试耗尽、进度估算、URL 转义 |
| [test_extractor.py](test_extractor.py) | `app.core.extractor` | MSI cab 名提取、zip 解包/取消/zip 炸弹、Zip Slip、msiexec/msiextract、超时与 kill 兜底 |
| [test_environment.py](test_environment.py) | `app.core.environment` | 平台检查、msiexec/7z、磁盘分级（8/12 GB）、网络失败、取消 |
| [test_packager.py](test_packager.py) | `app.core.packager` | 7z/tar/PowerShell 三种后端、进度解析、超时/取消/启动失败、kill 兜底 |
| [test_pipeline.py](test_pipeline.py) | `app.core.pipeline` 私有步骤 | 旧目录备份（保留 2 份）、SDK cab 下载、关键包缺失、DIA SDK、瘦身保留 CMake、redist、环境脚本渲染 |
| [test_pipeline_run.py](test_pipeline_run.py) | `Pipeline.run()` 编排 | 成功链路、许可未接受、配置非法早退、下载/打包取消、异常兜底、`pack=False` |
| [test_readme.py](test_readme.py) | `app.core.readme` | README 下载表格生成/去重/保留行数、中英文表头保持、旧格式行丢弃 |
| [test_check_update.py](test_check_update.py) | `scripts/check_update.py` | tag 解析、缺失组合判断、`emit`、`fetch_releases`、`main()` 三态与异常分支 |
| [test_ui_smoke.py](test_ui_smoke.py) | `app.ui.main_window` / `app.main` | 窗口默认值、配置收集、运行态切换、进度分段、结果面板、资源与样式加载 |
| [test_worker_smoke.py](test_worker_smoke.py) | `app.workers.pipeline_worker` / `app.workers.catalog_worker` | 环境检查转发、成功/失败/取消/异常信号、日志与进度转发、清单版本拉取 |

> `app.core.common` 没有独立测试文件：`sanitize_url` 的用例位于
> [test_downloader.py](test_downloader.py) 的 `SanitizeUrlTest`，`version_key`
> 由清单版本解析与 check_update 的版本比较用例间接覆盖。

> 注意：`test_pipeline.py` 覆盖各私有步骤，`test_pipeline_run.py` 只验证 `run()` 的编排；
> 新增回归时优先放对应层级，避免两处重复断言同一实现细节。

## 设计约定

1. **禁止真实网络**：所有 `urllib.request.urlopen` 调用一律 mock；子进程（msiexec/7z/tar）也用 `mock.patch`。
2. **文件系统隔离**：读写一律落到 `tempfile.mkdtemp()`，并在 `tearDown`/`addCleanup` 清理；不写项目目录。
3. **无 GUI 依赖也可跑**：除 `test_ui_smoke.py` / `test_worker_smoke.py` 外，其他测试只依赖标准库。
4. **GUI 测试可跳过**：两个 smoke 文件用 `try/except ImportError` 检测 PySide6，
   缺失时 `HAS_QT=False` 并 `@skipUnless` 跳过；CI 另设 `PORTABLEMSVC_SKIP_GUI=1`
   显式跳过（即使误装了 PySide6 也不会跑 UI 用例）。
5. **不污染用户配置**：`MainWindow` 测试用内存版 `QSettings` 替换，绝不写入真实用户配置目录。
6. **失败信息可读**：断言尽量带上上下文（如 `f"进度应落在 92-100: {progress}"`），便于定位。
7. **回归标记**：类/方法 docstring 中的 `P0/P1/P2` 表示历史修复优先级，维护时保留可追溯性。
8. **不为测试而测试**：断言必须触达生产代码；历史上出现过“测试内部自测 lambda”的无效用例，已删除。

## 常用假对象（各文件内自带）

| 假对象 | 位置 | 用途 |
|---|---|---|
| `_FakeCatalog` | test_pipeline.py | 按包 id 返回 payload，模拟清单 |
| `_FakeMsvcCatalog` / `_RedistCatalog` | test_pipeline.py | 模拟关键包缺失、空 payload、redist 依赖 |
| `_SdkDependencyCatalog` | test_pipeline.py | 模拟 SDK component → 安装包依赖链 |
| `_Ctx` | test_downloader.py | 模拟 `urlopen` 响应（支持状态码/headers/流式 read） |
| `_HttpResp` | test_check_update.py | 模拟 GitHub API JSON 响应 |
| `_FakeSettings` | test_ui_smoke.py | 内存 QSettings |
| `_StubPipeline` | test_pipeline_run.py | 跳过下载/解包，仅验证 run() 编排 |

这些假对象刻意不抽公共模块：每个测试文件保持自足，改动某模块时不影响其他测试。

## 新增测试指南

1. 新文件命名 `tests/test_<模块名>.py`，类名以 `Test` 结尾，方法以 `test_` 开头。
2. 只使用 `unittest` / `unittest.mock`；不要新增 pytest 等测试依赖。
3. 外部副作用（网络、子进程、磁盘、注册表、QSettings）必须 mock 或落临时目录。
4. 除成功路径外，至少覆盖：取消、超时、异常、缺失数据、边界值。
5. GUI 相关新增用例放入 `test_ui_smoke.py` / `test_worker_smoke.py`，并保持“无 PySide6 自动跳过”。
6. 若修改了生产代码的默认值/常量，请同步更新对应测试（例如日志大小、压缩级别）。
7. 提交前至少跑两遍：标准库 Python（确认跳过路径正常）与 `.venv` Python（确认 GUI 用例全过）。

## 覆盖率测量

`coverage` 已在 dev 组（`uv sync` 默认安装），本地直接运行：

```powershell
uv run coverage run --rcfile=../pyproject.toml -m unittest discover -s tests
uv run coverage report --rcfile=../pyproject.toml -m
```

统计范围与门禁配置见根 `pyproject.toml` 的 `[tool.coverage.*]`：只统计 `app/core` 与
`app/utils`，CI 要求 100% 行覆盖；UI / worker 为冒烟级，不纳入门禁。

## CI 集成

- `.github/workflows/test.yml` 在 push / PR 以及发版时运行：用
  `uv sync --frozen --only-group dev` 安装检查工具（ruff / mypy / coverage），再依次执行
  ruff、`ruff format --check`、mypy、unittest 与覆盖率门禁。
- 发版工作流（`release.yml`）通过 `workflow_call` 复用同一份定义，`build` job 依赖
  其成功结果：测试或静态检查失败时不会消耗 Windows 构建机时。
- CI 不安装 PySide6，并显式设置 `PORTABLEMSVC_SKIP_GUI=1`：16 个 UI / worker 冒烟用例
  跳过（输出 `OK (skipped=16)`）。这是有意取舍——Release 发布的是工具链压缩包，不含 GUI，
  冒烟用例不影响发布产物；这些用例在本地 `.venv` 中跑全量即可。显式开关保证即使 CI
  将来误装了 PySide6，也不会静默执行 UI 用例。
- 运行结束后会在 Actions 的 Summary 页输出逐项结果表（ruff / 格式 / mypy /
  单元测试 / 覆盖率）；失败项附带日志尾部，无需逐层展开日志即可判断问题。
- 覆盖率门禁：`app/core` 与 `app/utils` 要求 100% 行覆盖（配置见根 `pyproject.toml`）。
- 发布前建议用 `.venv` 跑全量 298 个用例（含 16 个 GUI 冒烟）。

## 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `Ran 298 tests ... OK (skipped=16)` | 当前 Python 没有 PySide6，GUI 用例按设计跳过；换 `.venv` 解释器即可全跑 |
| `ModuleNotFoundError: PySide6` | 用 `.venv` 运行，或在项目根执行 `uv sync` 安装依赖 |
| Windows 上 `test_ui_smoke` 创建窗口失败 | 确认未被外部修改 `QT_QPA_PLATFORM`；模块会自动设为 `offscreen` |
| 测试间偶发 “QThread destroyed while running” | 不要对 `PipelineWorker` 调用 `start()`；冒烟测试直接调用 `run()` |
| 新增用例在 Linux CI 失败、本地通过 | 检查是否依赖 `sys.platform`/反斜杠路径；用 `mock.patch` 固定平台或改用 `Path` 断言 |
| 修改了日志/打包常量后旧用例失败 | 属预期：测试锁定了默认行为，请同步更新用例与常量说明 |
