<p align="center">
  <img src="docs/banner.png" width="880" alt="便携版 MSVC 工具链">
</p>

<p align="center">
  解析微软官方清单，一键产出一套可整体拷贝的 Windows C/C++ 工具链<br>
  无需安装 Visual Studio · 无需管理员权限 · 解压即用
</p>

<p align="center">
  <strong>简体中文</strong> | <a href="README.en.md">English</a>
</p>

<p align="center">
  <a href="#下载与安装">下载与安装</a> ·
  <a href="#压缩包里有什么">压缩包内容</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#功能">功能</a> ·
  <a href="#目录结构">目录结构</a> ·
  <a href="#开发运行">开发运行</a> ·
  <a href="#测试">测试</a> ·
  <a href="#打包为-exe">打包为 exe</a> ·
  <a href="#自动发布">自动发布</a>
</p>

<p align="center">
  <img alt="release" src="https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FCHNLM%2FPortableMSVC%2Fmain%2Fbadges%2Frelease.json">
  <img alt="tests" src="https://img.shields.io/github/actions/workflow/status/CHNLM/PortableMSVC/test.yml?label=tests">
  <img alt="build" src="https://img.shields.io/github/actions/workflow/status/CHNLM/PortableMSVC/release.yml?label=build">
  <img alt="downloads" src="https://img.shields.io/github/downloads/CHNLM/PortableMSVC/total?label=downloads">
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4?logo=windows&logoColor=white">
  <img alt="arch" src="https://img.shields.io/badge/arch-x64%20%7C%20x86%20%7C%20ARM64-5C2D91">
  <img alt="python" src="https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-2ea043">
</p>

> **说明**：本仓库发布的是构建产物，不是微软官方安装包。下载内容全部来自微软官方
> `aka.ms` 渠道，全程 https + SHA256 校验；使用前需接受 Visual Studio 许可协议。

直接解析微软官方 `aka.ms` 通道清单，下载 MSVC 编译器与 Windows SDK，解包瘦身成绿色目录，
生成 `setup_*.bat` 环境脚本，并可打包为压缩包分发。**无需安装 Visual Studio，无需管理员
权限，整个工具链可整体拷贝到任意机器使用。**

提供 PySide6 图形界面与无头脚本两种用法：日常用界面点几下即可出包，CI 里用脚本自动构建发布。

## 下载与安装

| 分发渠道 | 适用版本与特点 | 获取地址 |
|---|---|---|
| **GitHub Releases（推荐）** | 预构建压缩包，解压即用；每个版本提供 x64+x86 与 x64+arm64 两种包 | [前往 Releases](../../releases) |
| **本地构建** | 自行选择 VS 通道 / 主机与目标架构 / MSVC 与 SDK 版本 | [见「快速开始」](#快速开始) |
| **Nuitka 打包** | 发布图形界面本体（`dist/PortableMSVC.dist/`） | [见「打包为 exe」](#打包为-exe) |

每种架构保留最近 3 个版本（更早的版本与 Release 会自动清理）；不足 3 个时对应行留空：

<!-- releases-table:x64_x86:start -->
**x64 + x86**

| VC | Windows SDK | Visual Studio | 架构 | 体积 | 打包日期 | 下载 |
|---|---|---|---|---|---|---|
| v14.52.37025 | v10.0.28000 | Visual Studio 2026 | x64 + x86 | 209 MB | 2026/12/12 | [.7z](../../releases/tag/msvc-14.52.37025-x64_x86) |
|  |  |  |  |  |  |  |
|  |  |  |  |  |  |  |
<!-- releases-table:x64_x86:end -->

<!-- releases-table:x64_arm64:start -->
**x64 + arm64**

| VC | Windows SDK | Visual Studio | 架构 | 体积 | 打包日期 | 下载 |
|---|---|---|---|---|---|---|
| v14.52.37025 | v10.0.28000 | Visual Studio 2026 | x64 + arm64 | 209 MB | 2026/12/11 | [.7z](../../releases/tag/msvc-14.52.37025-x64_arm64) |
|  |  |  |  |  |  |  |
|  |  |  |  |  |  |  |
<!-- releases-table:x64_arm64:end -->

- **架构列含义**：「架构」列是包内可编译的**目标**架构，与运行它的机器无关。发布包内统一为
  x64 主机的编译器，因此需要 64 位 Windows；完整列表与历史版本见 [Releases](../../releases)。
- **ARM64 设备（Windows on ARM）**：系统自带 x64 模拟，任一含 x64 的包都能直接运行（首次调用
  `cl.exe` 会因模拟略慢）。需要编译**原生 ARM64** 程序时请下载 x64 + arm64 包；也可用本工具把
  「主机架构」选为 `arm64` 自建原生 ARM64 工具链，代价是无法再交叉编译 x64 / x86。
- **版本策略**：每月自动检测微软清单，有新版本才构建发布，发布后自动同步本表格。

## 压缩包里有什么

解压后即是一套可直接使用的工具链（目录结构与 Visual Studio 安装目录一致）：

- **MSVC 编译器工具集**：`cl.exe` / `link.exe` / `lib.exe` / `nmake.exe` / `ml.exe` 等，
  附 CRT 头与库、ASan 与 PGO 支持
- **Windows SDK**：`Windows Kits/10` 下的头文件、库、UCRT，以及 `signtool` 代码签名工具
- **CMake + Ninja**：开箱可用的现代构建前端
- **vcpkg**：C++ 依赖管理（可在界面关闭）；二进制缓存固定落在工具链目录内，便于整体搬迁
- **环境脚本**：`setup_<arch>.bat`（会话级）、`setup_<arch>_install.bat` /
  `setup_<arch>_uninstall.bat`（写入 / 移除当前用户环境变量）

不包含与编译无关的内容：Visual Studio IDE、.NET 运行时 / SDK、Android / iOS / macOS 工具链、
调试器（`cdb` 已不再随 Windows SDK 发布）等，因此体积只有官方安装器的零头。
注意：**不含 ATL / MFC**；需要 WTL、Shell 扩展等依赖 ATL/MFC 的场景请改用 Visual Studio。

## 快速开始

1. 从 [Releases](../../releases) 下载最新压缩包（`.7z`），解压到任意目录（包内根目录为
   `PortableMSVC`，例如解压到 `D:\` 后得到 `D:\PortableMSVC`）
2. 打开 `cmd`，进入该目录执行 `setup_x64.bat` —— 当前窗口即可使用 `cl` / `link` / `cmake` / `ninja`
3. 希望长期生效：执行 `setup_x64_install.bat`（写入当前用户环境变量，免管理员，重启 cmd / IDE 生效）
4. 需要撤销：执行 `setup_x64_uninstall.bat`

```bat
D:\PortableMSVC\setup_x64.bat
cl /EHsc hello.cpp && hello.exe
cmake -G Ninja -B build && cmake --build build
```

## 功能

1. **可视化配置**：VS 通道（latest / 2026 / 2022）、主机 / 目标架构、MSVC 与 SDK 版本，
   支持从清单拉取可用版本并在启动前预校验，预览版开关，配置自动记忆
2. **下载与校验**：全程 SHA256 校验、断点续传、失败自动重试；中断或失败后自动复用缓存续传，
   执行成功后清理下载缓存释放空间
3. **解包与瘦身**：解包 zip / MSI / CAB，自动整理目录并移除遥测 `vctip.exe`、无用组件
4. **打包与分发**：7z → tar → PowerShell 三级回退，GUI 可选压缩级别（快速 / 均衡 / 高压缩）
5. **环境自检**：平台 / msiexec / 7z / 磁盘空间 / 网络，问题在开跑前暴露
6. **附带工具**：CMake + Ninja、`signtool`（签名）、vcpkg（依赖管理，可在界面关闭）

## 目录结构

```
PortableMSVC/                     # 仓库根
├── README.md                     # 中文说明（默认首页）
├── README.en.md                  # English README
├── pyproject.toml                # 项目元数据：requires-python>=3.13 / 依赖 / dev 组
├── uv.lock                       # 依赖锁定（uv sync 生成，随仓库提交）
├── docs/                         # README 横幅（banner.png / banner-en.png）
├── badges/                       # 徽章数据（release.json，由 CI 更新）
├── .github/workflows/            # CI：测试检查（test.yml）+ 每月自动发布（release.yml）
├── .github/dependabot.yml        # 依赖自动升级（uv / GitHub Actions）
├── .github/ISSUE_TEMPLATE/       # Bug / 功能建议模板
└── PortableMSVC/                 # 应用代码
    ├── app/
    │   ├── main.py             # 入口（含全局异常钩子）
    │   ├── core/               # 纯业务逻辑，无 GUI 依赖
    │   │   ├── common.py       # 公共小工具（User-Agent / 版本比较 / URL 转义）
    │   │   ├── models.py       # 配置/结果/环境检查数据模型
    │   │   ├── manifest.py     # VS / Windows SDK 清单解析
    │   │   ├── downloader.py   # 流式下载 + 断点续传 + SHA256 校验
    │   │   ├── extractor.py    # zip / msi / cab 解包（含 Zip Slip 防护）
    │   │   ├── environment.py  # 运行环境自检
    │   │   ├── packager.py     # 7z / tar / PowerShell 打包
    │   │   ├── readme.py       # README 下载表格生成（CI 发版后自动同步）
    │   │   └── pipeline.py     # 流水线编排
    │   ├── ui/                 # PySide6 界面（main_window.py + theme.qss）
    │   ├── utils/logger.py     # 日志落盘（线程安全 + 轮转）
    │   └── workers/            # QThread 后台任务
    ├── scripts/                # CI 脚本（check_update / build_headless / verify_toolchain /
    │                           #           update_readme_releases / ci_report）
    ├── tests/                  # 回归测试（core 层仅标准库；UI 冒烟测试缺 PySide6 时跳过）
    ├── .gitignore              # 运行产物忽略规则（根 .gitignore 引用）
    ├── portable_msvc.ico       # 应用图标（窗口 / exe / 打包）
    └── build_nuitka.py         # Nuitka 一键打包脚本
```

> 运行产物（工具链根目录 `PortableMSVC/`、`downloads/` 下载缓存、压缩包与备份）生成在界面里
> 配置的输出目录下，默认是程序所在目录；重复构建时旧 `PortableMSVC/` 会先备份为
> `PortableMSVC.bak-<时间戳>/` 再重建（仅保留最近 2 份）。

## 开发运行

依赖与 Python 版本（≥ 3.13）统一声明在仓库根的 `pyproject.toml`，由 uv 创建并同步虚拟环境：

```bash
uv sync                       # 仓库根执行：创建/同步 .venv（含 dev 组依赖）

cd PortableMSVC
uv run python -m app.main     # uv 会自动定位根目录的 pyproject 与 .venv
```

> **索引源策略（有意为之，勿改）**：仓库与 CI 固定使用官方 PyPI，`uv.lock` 的 source
> 也只指向官方源。原因有三：镜像 URL 一旦进入锁文件，CI 可用性与供应链就交给了第三方；
> GitHub runner 访问官方源通常更快；uv 没有“超时后自动切换下一个源”的可靠机制。
> 镜像只用于本地临时加速，`--frozen` 保证不改写 `uv.lock`：
>
> ```bash
> # 网络较慢时的超时/重试预案（bash 写法；PowerShell 用 $env:UV_HTTP_TIMEOUT="120" 与 $env:UV_HTTP_RETRIES="5"）
> UV_HTTP_TIMEOUT=120 UV_HTTP_RETRIES=5 \
>   uv sync --frozen --default-index https://pypi.tuna.tsinghua.edu.cn/simple
> ```
>
> 如果看到 CI 用官方源、本地用镜像，这是设计如此，不是配置遗漏。

## 测试

```bash
cd PortableMSVC                   # 以下命令在应用目录执行

# 全部回归测试（core 层仅标准库；UI / worker 冒烟测试需 PySide6，缺失时自动跳过）
python -m unittest discover -s tests -q

# 指定模块（全部 13 个）
python -m unittest tests.test_check_update tests.test_downloader tests.test_environment \
                  tests.test_extractor tests.test_logger tests.test_manifest tests.test_models \
                  tests.test_packager tests.test_pipeline tests.test_pipeline_run \
                  tests.test_readme tests.test_ui_smoke tests.test_worker_smoke -v
```

> 覆盖：CAB 提取、下载校验重试、流水线备份/取消/进度、脚本渲染、打包子进程超时与取消、
> 清单防御、zip 解包取消、README 表格同步。上述命令在 `.venv` 已同步的前提下可直接用
> `python`；也可写成 `uv run python -m unittest ...`。

## 打包为 exe

```bash
uv sync                           # 仓库根执行；dev 组已含 nuitka

cd PortableMSVC
uv run python build_nuitka.py     # 完整打包；--clean 清理缓存后重打
# 产物: dist/PortableMSVC.dist/  （分发整个目录，勿只拷 exe）
```

- **编译方式**：使用 Nuitka 把 Python 源码编译为机器码（非解释器打包），产物体积更小、
  性能更好、不易反编译；PySide6 插件自动收集 Qt 运行库
- **编译前提**：需要一个可用的 C 编译器；本包为绿色版，不写注册表、不带 vswhere，
  因此依赖 Visual Studio 安装信息的工具识别不到本包
- **附加内容**：图标 / 版本信息 / 主题样式已由 `build_nuitka.py` 自动带上
- **更多参数**：见 `build_nuitka.py` 顶部注释（`--clean`、`--jobs`）

## 自动发布

每月自动检测 MSVC 最新版本，有更新即自动构建便携版并发布到 GitHub Release：

- **调度**：`.github/workflows/release.yml`，每月 1 日 02:00 UTC 触发（也可手动触发）
- **检测**：`PortableMSVC/scripts/check_update.py` 解析清单取最新 MSVC 版本，并对比该版本的
  两个标准组合是否都已发布，算出缺失组合后交给构建矩阵，不消耗多余的 Windows runner
- **重试与补建**：某个组合失败后，下次定时触发会自动只补建缺失的那个组合；构建时若同名
  Release 已存在且附件校验通过（名称 / 数量 / 上传状态 / 体积下限）则直接跳过，上传后还会
  拿本地文件体积与 SHA256 自检，重复触发 / 重跑失败任务都不会报错
- **并发控制**：`concurrency` 锁保证同一时间只跑一个发布流程，避免两次触发并发构建同一版本
- **构建**：`PortableMSVC/scripts/build_headless.py` 无 GUI 运行核心流水线，两个架构组合
  matrix 并行构建（各自独立输出目录），归档命名为
  `PortableMSVC-<版本>-<架构组合>.7z`（如 `PortableMSVC-14.51.36231-x64_arm64.7z`）
- **发布前自检**：打包前用产物真实编译 hello.cpp、跑 CMake+Ninja 并调用 signtool / nmake，
  任一检查失败即中止发布，避免把"目录齐全但不可用"的包装发出去
- **质量门禁**：push / PR 与发版前统一运行 `test.yml`（ruff / mypy / 非 GUI 测试 / 覆盖率），
  未通过时构建 job 不会启动；GUI 冒烟用例在本地 `.venv` 跑
- **发布**：每个架构组合发布一个独立 Release（只含归档，SHA-256 摘要由 GitHub 在附件旁直接展示），
  tag 带架构后缀，互不覆盖
- **回写与清理**：全部构建结束后由收尾 job 统一写入双语 README 表格，并清理超过 3 个版本的
  旧 Release（脚本同 tag 幂等，无变化不提交）

Release tag 格式：`msvc-<MSVC完整版本>-<架构组合>`（如 `msvc-14.51.36231-x64_x86`、
`msvc-14.51.36231-x64_arm64`）。发布成功后仅保留最近 **3 个版本 × 2 个组合 = 6** 个
`msvc-*` Release，更旧的自动删除（连带 tag）。

手动触发（Actions → 每月 MSVC 便携版自动发布 → Run workflow）可指定：

| 参数 | 说明 | 默认 |
|---|---|---|
| `vs` | VS 通道：latest / 2026 / 2022 | latest |
| `targets` | 目标架构组合：x64,x86 / x64 / arm64 / x64,arm64 / x64,x86,arm64 | x64,x86 |

手动触发会忽略「是否有更新」的判断、强制构建（适用于更换架构组合或补发版本）。

首次部署：将仓库推送到 GitHub 后，在 Actions 页面手动触发一次。

> 注意：GitHub 对 60 天无提交的仓库会暂停 schedule 触发，届时手动触发一次即可。
> 顶部「下载」表格由 CI 在发版后自动同步（保留最近 6 行），无需手工维护。

## 许可与注意事项

- **版本变更**：见 [CHANGELOG.md](CHANGELOG.md)

- **许可协议**：使用前需接受 Visual Studio 许可协议（界面内勾选）
- **来源与校验**：下载内容来自微软官方 aka.ms 渠道，全程 https + SHA256 校验
- **许可类型**：本仓库代码以 [MIT](LICENSE) 协议开源
