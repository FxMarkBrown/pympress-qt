# Development

## Run a checkout

Use a dedicated Python 3.11–3.14 environment. From the repository root:

```sh
python -m pip install -e ".[docs]" build flake8
python -m pympressqt
python -m pympressqt --log debug slides.pdf
```

The first command to launch the presenter opens an empty workspace. Close it before testing startup with a file, or add `--new-instance` to run a second presenter. See [Commands and settings](options.md) for log and preference locations.

## Follow a slide from disk to screen

All runtime code lives under `pympressqt/`. Its `__init__.py` contains metadata only: packaging, documentation builds and the standalone PDFium worker must not initialize Qt Quick.

1. `__main__.py` calls `qt.main`. `remote.Instance` routes requests to the presenter for the active profile. A control-only client does not create a window. With no filename the presenter prepares a worker but does not start the process until the first open. With a filename, worker startup overlaps QML loading.
2. `session.Session` coordinates navigation, timing, comments and ink. `render.service.RenderService` owns the worker and watches for file changes. The worker reads a snapshot so another process can replace the source. If a reload fails, the last working slides remain available.
3. `pdf_snapshot.py` uses pikepdf to extract comments, links and media and to prepare the filtered display copy. Saving PDF comments applies the edits to the source document, not the filtered copy. `pages.PageMap` maps logical slides to physical pages and regions. Switching the notes split changes that mapping without OCR.
4. `render.scheduler` prioritizes visible slides over previews and limits cached pixels by byte size. The Windows PDFium worker writes directly into shared memory. Qt PDF, the default on Linux and macOS and an alternative on Windows, copies its raster into a shared slot. The presenter takes an owned copy before the worker reuses the slot.
5. In `share/qml/`, `Presenter.qml` owns both windows. `PresenterStage.qml` lays out the panes, `PageView.qml` requests frames and `Slide.qml` handles interaction. `displays.py` selects and positions the audience window. Private controls and notes belong to the presenter, not to the audience scene.

`render.memory` keeps the frame buffer and the original PDF in separate shared slots. The presenter creates both; the worker copies the original only on the first edit. Recovery uses the read-only backup only after the worker confirms the copy. On macOS the slots use POSIX shared memory because a single Full HD frame exceeds the default System V segment limit. No kernel tuning is required.

## Test a change

Run from the checkout. The tests generate temporary PDFs; no presentation needs to ship with the application. On headless Ubuntu runners, install `libegl1` and `libpulse0` for Qt Quick and Qt Multimedia even when using the offscreen software renderer.

```sh
python -m flake8 pympressqt tests scripts docs
python -m unittest discover -s tests -t . -v
python tests/check.py
python tests/check_displays.py
python tests/check_media.py
python -m sphinx -W -b html docs build/docs
```

`tests/check.py` drives the offscreen presenter through opening, projecting, switching layouts, editing and closing a document. On Windows, repeat with `--renderer qt` to exercise the other backend. The media check needs `ffmpeg` on `PATH`. Use `python tests/benchmark.py --4k` for rendering measurements, or pass `--pdf slides.pdf` to measure the backend on a local document. Offscreen measurements do not include physical display latency.

## Update translations

Use English source strings and Qt translation functions for visible UI text. Preserve placeholders such as `%1`. From PowerShell with the development environment active, extract messages, edit the `.ts` file in Qt Linguist, compile it and run the catalog tests:

```powershell
$ts = 'pympressqt/share/locale/pympressqt_zh_CN.ts'
$sources = (Get-ChildItem pympressqt -Recurse -Filter '*.py').FullName
pyside6-lupdate pympressqt/share/qml $sources -locations none -no-obsolete -source-language en -target-language zh_CN -ts $ts
# Translate new messages before compiling.
pyside6-lrelease $ts
python -m unittest tests.test_i18n
```

Commit both `.ts` and `.qm`. The wheel needs the compiled catalog; source distributions also include the editable messages.

## Build and verify packages

`python -m build` produces a source distribution and builds the wheel from it. In a **fresh** environment with no editable install, replace `X.Y.Z` with the actual version:

```sh
python -m pip install dist/pympressqt-X.Y.Z-py3-none-any.whl
python -m pip check
python -I -m pympressqt --version
python -I -B -u tests/check.py --installed
```

Build standalone packages on the target operating system and architecture with CPython 3.12. All outputs go to `dist/`.

**Windows x64** — Use a dedicated environment. The ZIP is built and checked first. The MSI step additionally needs an x64 .NET runtime and downloads the pinned WiX tools on first use.

```powershell
py -3.12 -m venv build/qt-freeze
$py = './build/qt-freeze/Scripts/python.exe'
& $py -m pip install -r scripts/windows/requirements.txt
& $py -I -B -u scripts/windows/build.py
& $py -I -B -u scripts/windows/installer.py
```

Local validation unpacks both installers without installing them. Use the manual build below to test the full installer lifecycle on a disposable hosted runner.

**Linux x86_64 and macOS arm64** — On each native runner, use a fresh environment and run:

```sh
python -m pip install . PyInstaller==6.22.3
python scripts/build_standalone.py
```

The build extracts its own archive into a clean directory and tests the launchers from that copy. On macOS it also checks both launchers for arm64 and verifies the app bundle's ad hoc signature. This is an integrity check, not Apple notarization.

The offscreen test starts an empty presenter, sends it a temporary PDF through the CLI and waits for a first-page frame larger than 4 MiB. It then sends `--quit` to exercise worker shutdown and shared-memory cleanup. Only a passing archive and its SHA-256 checksum are placed in `dist/`. Move any existing same-version archive and checksum out of `dist/` before repeating the build.

## Build without publishing

In [Build PympressQt](https://github.com/FxMarkBrown/pympress-qt/actions/workflows/build.yml), choose **Run workflow** and select a branch and `all`, `windows`, `linux` or `macos`. Download the `native-*` artifacts from that run. Each contains the standalone package(s) for one platform and their SHA-256 checksums. A manual build never creates a tag or publishes a release.

For `windows` or `all`, optionally select **Test real MSI installation and removal** to test installation, upgrade, downgrade rejection, language switching, repair and removal. This is off by default and unavailable to the release workflow.

## Release a version

Use the fork’s own repository and verify the push destination with `git remote -v`. Set `__version__` in `pympressqt/__init__.py` to a higher stable `X.Y.Z`, above existing stable tags, and push the change to `main`. The first push of the branch or the first addition of this package establishes a baseline. Neither publishes a release.

Pull requests and pushes to branches other than `main` run `ci.yml` directly. Each push to `main` runs [Release PympressQt](https://github.com/FxMarkBrown/pympress-qt/actions/workflows/release.yml), which calls the same CI once and checks the version in parallel. An unchanged version still gets tested but skips native builds and publication.

CI and native builds use [versioned GitHub-hosted runner labels](https://docs.github.com/en/actions/reference/runners/github-hosted-runners). Keep the macOS test and build jobs on the same Apple Silicon image: the pinned pikepdf macOS wheels require arm64 and macOS 15 or newer.

When a release is due, `build.yml` builds Windows, Linux and macOS packages in parallel. Publication requires successful CI and all three native builds. It reuses the tested wheel and source archive, verifies the native packages and checksums, creates the `vX.Y.Z` tag and publishes the GitHub Release.

To retry a failed release, rerun it on the same commit. A manual **Release PympressQt** dispatch on `main` can also publish the initial version if the tag is available. Do not reuse an upstream release tag for a different commit.

Only the release workflow can upload to PyPI. Publishing a release manually in the GitHub UI does not trigger a second upload. PyPI is disabled by default. Enable it only for the separate `pympressqt` project by setting the repository variable `PUBLISH_PYPI` to `true` and providing its scoped `PYPI_API_TOKEN` secret. GitHub Releases do not require a PyPI token.
