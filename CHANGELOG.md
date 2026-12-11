# 更新日志

本文件记录用户可见的变更。版本号遵循语义化版本，发布记录以 GitHub Releases 为准。

## [未发布]

### 新增

- CI：push / PR 自动运行 ruff、mypy、单元测试与覆盖率门禁，发版流程复用同一份配置
- CI 运行摘要在 Actions Summary 页逐项展示通过/失败，失败项附带日志尾部
- 发布前产物自检：用生成的工具链真实编译 hello.cpp，并验证 CMake+Ninja / signtool / nmake
- 界面支持“获取可用版本”，从清单选择 MSVC / Windows SDK，并在启动前预校验
- 环境检测按所选 VS 通道探测网络，与实际构建保持一致
- Dependabot、Issue 模板与项目元数据（许可证 / 链接 / 分类）

### 变更

- 配置改为优先保存在程序同目录的 `PortableMSVC.ini`（便携），目录不可写时回退用户配置目录
- 永久安装脚本补写 `VCToolsVersion`，与会话级 `setup_<arch>.bat` 保持一致
- 输出目录路径过长时在配置校验阶段直接提示，避免解压中途失败
- 统一打包态判定逻辑（PyInstaller / Nuitka），避免默认输出目录取错层级

### 修复

- 清单拉取失败时自动指数退避重试；证书错误与非法 URL 不重试
- 清单字段缺失时给出明确错误，不再只抛出 `KeyError`
- CI 不再下载 PySide6：GUI 冒烟用例显式跳过，改在本地全量运行

### 移除

- Release 不再附带 `SHA256SUMS.txt`：校验信息直接使用 GitHub 在附件旁展示的 SHA-256 摘要
- README 中的 ATL/MFC 声明：本包不含 ATL/MFC，需要 WTL、Shell 扩展等场景请改用 Visual Studio
