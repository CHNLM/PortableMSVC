<p align="center">
  <img src="docs/banner-en.png" width="880" alt="Portable MSVC Toolchain">
</p>

<p align="center">
  Parses Microsoft's official manifests and builds a fully copyable Windows C/C++ toolchain<br>
  No Visual Studio install · No admin rights · Unzip and build
</p>

<p align="center">
  <a href="README.md">简体中文</a> | <strong>English</strong>
</p>

<p align="center">
  <a href="#download-and-install">Download &amp; install</a> ·
  <a href="#whats-inside">What's inside</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#features">Features</a> ·
  <a href="#repository-layout">Layout</a> ·
  <a href="#development">Development</a> ·
  <a href="#tests">Tests</a> ·
  <a href="#packaging-to-exe">Packaging to exe</a> ·
  <a href="#automated-releases">Automated releases</a>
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

> **Note**: this repository ships build artifacts, not a Microsoft installer. Everything is
> downloaded from Microsoft's official `aka.ms` channels over https with SHA256 verification;
> the Visual Studio license terms apply.

The tool resolves the official `aka.ms` channel manifest, downloads the MSVC compiler and the
Windows SDK, unpacks and trims them into a green (portable) directory, renders `setup_*.bat`
environment scripts, and packs the result into an archive. **No Visual Studio installation and no
administrator rights are required, and the whole toolchain can be copied to any machine as-is.**

Two ways to use it: a PySide6 GUI for day-to-day packaging, and headless scripts for CI.

## Download and install

| Channel | What you get | Where |
|---|---|---|
| **GitHub Releases (recommended)** | Prebuilt archives, unzip and go; every version ships an x64+x86 and an x64+arm64 package | [Go to Releases](../../releases) |
| **Build locally** | Choose VS channel / host and target architectures / MSVC and SDK versions yourself | [See Quick start](#quick-start) |
| **Nuitka build** | Package the GUI itself (`dist/PortableMSVC.dist/`) | [See Packaging to exe](#packaging-to-exe) |

The latest three versions for each target architecture are listed below (older releases are
pruned automatically; rows are left blank when fewer versions exist):

<!-- releases-table:x64_x86:start -->
**x64 + x86**

| VC | Windows SDK | Visual Studio | Targets | Size | Built | Download |
|---|---|---|---|---|---|---|
| v14.52.37025 | v10.0.28000 | Visual Studio 2026 | x64 + x86 | 209 MB | 2026/12/11 | [.7z](../../releases/tag/msvc-14.52.37025-x64_x86) |
|  |  |  |  |  |  |  |
|  |  |  |  |  |  |  |
<!-- releases-table:x64_x86:end -->

<!-- releases-table:x64_arm64:start -->
**x64 + arm64**

| VC | Windows SDK | Visual Studio | Targets | Size | Built | Download |
|---|---|---|---|---|---|---|
| v14.52.37025 | v10.0.28000 | Visual Studio 2026 | x64 + arm64 | 209 MB | 2026/12/11 | [.7z](../../releases/tag/msvc-14.52.37025-x64_arm64) |
|  |  |  |  |  |  |  |
|  |  |  |  |  |  |  |
<!-- releases-table:x64_arm64:end -->

CI rewrites these tables after every release, so they always show the latest three versions per
architecture; the full history is available in [Releases](../../releases).

- **Architecture column**: it lists the **target** architectures you can compile for, unrelated to
  the machine running the toolchain. Published archives always ship an x64-host compiler, so a
  64-bit Windows is required.
- **ARM64 devices (Windows on ARM)**: x64 emulation is built in, so any package containing x64 runs
  as-is (the first `cl.exe` call is slightly slower). For **native ARM64 output**, download the
  x64 + arm64 package; alternatively build an ARM64-host toolchain yourself in the GUI, at the cost
  of losing x64 / x86 cross-compilation.
- **Version policy**: Microsoft's manifest is checked monthly; a release is published only when a
  new version appears, and the table above is updated automatically afterwards.

## What's inside

After extraction you get a ready-to-use toolchain that mirrors the Visual Studio install layout:

- **MSVC toolset**: `cl.exe` / `link.exe` / `lib.exe` / `nmake.exe` / `ml.exe`, plus CRT headers
  and libraries, ASan and PGO support
- **Windows SDK**: headers, libraries and UCRT under `Windows Kits/10`, plus the `signtool` code
  signing utility
- **CMake + Ninja**: a working modern build front end out of the box
- **vcpkg**: C++ dependency management (can be disabled in the GUI); its binary cache stays inside
  the toolchain directory so the whole tree remains relocatable
- **Environment scripts**: `setup_<arch>.bat` (session scope), `setup_<arch>_install.bat` /
  `setup_<arch>_uninstall.bat` (write / remove the current user's environment variables)

Everything unrelated to compiling is excluded — Visual Studio IDE, .NET runtime / SDK, Android /
iOS / macOS toolchains, and debuggers (`cdb` is no longer shipped with the Windows SDK) — so the
archive is a fraction of the official installer.
Note: **ATL / MFC are not included**; use Visual Studio if you need WTL, shell extensions or other
ATL/MFC-dependent scenarios.

## Quick start

1. Download the latest archive (`.7z`) from [Releases](../../releases) and extract it anywhere
   (the archive root folder is `PortableMSVC`, e.g. extracting to `D:\` gives `D:\PortableMSVC`)
2. Open `cmd`, `cd` into that folder and run `setup_x64.bat` — `cl` / `link` / `cmake` / `ninja`
   are available in that window immediately
3. To make it permanent, run `setup_x64_install.bat` (writes the current user's environment
   variables, no admin needed; restart cmd / your IDE)
4. To undo, run `setup_x64_uninstall.bat`

```bat
D:\PortableMSVC\setup_x64.bat
cl /EHsc hello.cpp && hello.exe
cmake -G Ninja -B build && cmake --build build
```

## Features

1. **Visual configuration**: VS channel (latest / 2026 / 2022), host and target architectures,
   MSVC and SDK versions; fetch the available versions from the manifest and validate them before
   starting, plus a preview toggle and remembered settings
2. **Download and verification**: SHA256 for every payload, resumable transfers, automatic retries;
   the cache is reused after an interruption and cleaned up after a successful run
3. **Unpack and trim**: handles zip / MSI / CAB, normalizes the layout and removes telemetry
   (`vctip.exe`) and unused components
4. **Packaging and distribution**: 7z → tar → PowerShell fallback chain, selectable compression
   level in the GUI (fast / balanced / high)
5. **Environment checks**: platform / msiexec / 7z / free disk space / network — problems surface
   before a long download starts
6. **Bundled tooling**: CMake + Ninja, `signtool`, and vcpkg (optional)

## Repository layout

```
PortableMSVC/                     # repository root
├── README.md                     # Chinese README (default landing page)
├── README.en.md                  # English README
├── pyproject.toml                # metadata: requires-python>=3.13 / dependencies / dev group
├── uv.lock                       # locked dependencies (generated by uv sync, committed)
├── docs/                         # README banners (banner.png / banner-en.png)
├── badges/                       # badge data (release.json, updated by CI)
├── .github/workflows/            # CI: tests (test.yml) + monthly release (release.yml)
├── .github/dependabot.yml        # automated dependency updates (uv / GitHub Actions)
├── .github/ISSUE_TEMPLATE/       # bug report / feature request templates
└── PortableMSVC/                 # application code
    ├── app/
    │   ├── main.py             # entry point (global exception hook)
    │   ├── core/               # pure business logic, no GUI dependency
    │   │   ├── common.py       # helpers (User-Agent / version compare / URL escaping)
    │   │   ├── models.py       # config / result / environment check models
    │   │   ├── manifest.py     # VS and Windows SDK manifest parsing
    │   │   ├── downloader.py   # streaming download + resume + SHA256
    │   │   ├── extractor.py    # zip / msi / cab extraction (Zip Slip guarded)
    │   │   ├── environment.py  # runtime environment checks
    │   │   ├── packager.py     # 7z / tar / PowerShell packaging
    │   │   ├── readme.py       # README download table updates (post-release CI)
    │   │   └── pipeline.py     # pipeline orchestration
    │   ├── ui/                 # PySide6 UI (main_window.py + theme.qss)
    │   ├── utils/logger.py     # thread-safe, rotating file logging
    │   └── workers/            # QThread background jobs
    ├── scripts/                # CI scripts (check_update / build_headless / verify_toolchain /
    │                           #             update_readme_releases / ci_report)
    ├── tests/                  # regression tests (core is stdlib-only; UI tests skip without PySide6)
    ├── .gitignore              # run-artifact ignore rules (referenced by the root .gitignore)
    ├── portable_msvc.ico       # app icon (window / exe / packaging)
    └── build_nuitka.py         # one-shot Nuitka packaging script
```

> Build artifacts (the toolchain root `PortableMSVC/`, the `downloads/` cache, archives and
> backups) are written under the output directory configured in the GUI, which defaults to the
> program folder. On rebuild the previous `PortableMSVC/` is renamed to
> `PortableMSVC.bak-<timestamp>/` first (only the latest 2 backups are kept).

## Development

Python version (≥ 3.13) and dependencies live in the root `pyproject.toml`; uv creates and syncs
the virtual environment:

```bash
uv sync                       # run at the repo root: create/sync .venv (including dev group)

cd PortableMSVC
uv run python -m app.main     # uv finds the root pyproject.toml and .venv automatically
```

> **Index policy (intentional, do not change)**: the repository and CI always use the official
> PyPI, and `uv.lock` sources point there only. A mirror URL in the lockfile would hand CI
> availability and supply-chain trust to a third party; GitHub runners usually reach the official
> index faster; and uv has no reliable "fall back to the next index on timeout" mechanism. Mirrors
> are for local acceleration only, and `--frozen` leaves `uv.lock` untouched:
>
> ```bash
> # timeout/retry safety net for slow networks (bash; PowerShell: $env:UV_HTTP_TIMEOUT="120" and $env:UV_HTTP_RETRIES="5")
> UV_HTTP_TIMEOUT=120 UV_HTTP_RETRIES=5 \
>   uv sync --frozen --default-index https://pypi.tuna.tsinghua.edu.cn/simple
> ```
>
> If CI uses the official index while your machine uses a mirror, that is by design, not an
> oversight.

## Tests

```bash
cd PortableMSVC                   # all commands below run in the app folder

# full regression suite (core is stdlib-only; UI / worker smoke tests need PySide6
# and skip automatically when it is missing)
python -m unittest discover -s tests -q

# all 13 modules
python -m unittest tests.test_check_update tests.test_downloader tests.test_environment \
                  tests.test_extractor tests.test_logger tests.test_manifest tests.test_models \
                  tests.test_packager tests.test_pipeline tests.test_pipeline_run \
                  tests.test_readme tests.test_ui_smoke tests.test_worker_smoke -v
```

> Coverage: CAB extraction, download verification and retries, pipeline backup/cancel/progress,
> script rendering, packager subprocess timeout and cancel, manifest hardening, zip extraction
> cancellation, README table sync. With `.venv` synced, plain `python` works; `uv run python ...`
> is equivalent.

## Packaging to exe

```bash
uv sync                           # run at the repo root; the dev group includes nuitka

cd PortableMSVC
uv run python build_nuitka.py     # full build; --clean wipes the cache first
# output: dist/PortableMSVC.dist/  (distribute the whole folder, not just the exe)
```

- **How it compiles**: Nuitka turns the Python sources into machine code (not an interpreter
  bundle) — smaller, faster, harder to decompile; PySide6 plugins collect the Qt runtime
  automatically
- **Prerequisites**: a working C compiler is required; this package is portable — no registry
  entries, no vswhere — so tools that rely on Visual Studio installation info cannot detect it
- **Bundled extras**: icon, version info and theme styles are applied automatically
- **More options**: see the comments at the top of `build_nuitka.py` (`--clean`, `--jobs`)

## Automated releases

Every month the workflow checks for a new MSVC build and, when one appears, builds the portable
archive and publishes it to GitHub Releases:

- **Schedule**: `.github/workflows/release.yml`, monthly on day 1 at 02:00 UTC (manual dispatch
  supported)
- **Check**: `PortableMSVC/scripts/check_update.py` reads the manifest for the latest MSVC build
  and compares it against the two standard architecture combos, reporting only the missing ones to
  the build matrix
- **Retry and repair**: if one combo failed, the next scheduled run rebuilds just that combo; an
  existing release is skipped only when its asset passes structural checks (name, count, upload
  state, size floor), and every upload is verified against the local file's size and SHA256, so
  re-runs and duplicate triggers never fail on tag conflicts
- **Concurrency**: a `concurrency` lock guarantees only one release pipeline runs at a time
- **Build**: `PortableMSVC/scripts/build_headless.py` runs the core pipeline headlessly; the two
  architecture combos build in parallel matrix jobs, each into its own output directory, with
  archives named `PortableMSVC-<version>-<combo>.7z` (e.g.
  `PortableMSVC-14.51.36231-x64_arm64.7z`)
- **Pre-publish self-check**: before packing, the produced toolchain compiles hello.cpp, runs
  CMake+Ninja and invokes signtool / nmake; any failure aborts the release so a "complete but
  unusable" package is never published
- **Quality gates**: `test.yml` runs on push / PR and before every release (ruff / mypy /
  non-GUI tests / coverage); the build job does not start when it fails. GUI smoke tests run
  locally in `.venv`
- **Publish**: every architecture combo becomes its own release (archive only; GitHub shows its
  SHA-256 digest next to the asset), with the combo encoded in the tag so packages never overwrite
  each other
- **Write-back and cleanup**: after all builds finish, a final job updates both READMEs' download
  tables and prunes releases beyond the latest three versions (idempotent per tag, no commit when
  unchanged)

Release tags use the form `msvc-<full MSVC version>-<arch combo>` (e.g.
`msvc-14.51.36231-x64_x86`, `msvc-14.51.36231-x64_arm64`). After a successful publish only the
**3 most recent versions × 2 combos = 6** `msvc-*` releases are kept; older ones are deleted
together with their tags.

Manual dispatch (Actions → monthly release workflow → Run workflow) accepts:

| Input | Description | Default |
|---|---|---|
| `vs` | VS channel: latest / 2026 / 2022 | latest |
| `targets` | Target architecture combos: x64,x86 / x64 / arm64 / x64,arm64 / x64,x86,arm64 | x64,x86 |

Manual dispatch ignores the "is there an update" check and always builds (useful when switching
architecture combos or re-publishing a version).

First-time setup: push the repository to GitHub, then trigger the workflow once from the Actions
page.

> GitHub pauses scheduled workflows after 60 days without commits; trigger the workflow manually
> when that happens. The download tables at the top of both READMEs are synced by CI after each
> release (6 rows kept) — no manual maintenance needed.

## License and notes

- **Changelog**: see [CHANGELOG.md](CHANGELOG.md)

- **License terms**: accept the Visual Studio license before use (checkbox in the GUI)
- **Source and verification**: payloads come from Microsoft's official aka.ms channels over https
  with SHA256 verification
- **Code license**: this repository's source code is released under the [MIT](LICENSE) license
