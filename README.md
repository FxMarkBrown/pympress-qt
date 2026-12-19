# PympressQt

Present a PDF on one screen and keep your notes, timer and next slides on another. **PympressQt** is an independent fork of [Pympress](https://github.com/Cimbali/pympress) built around a **Fluent Design–inspired presenter view** and **low-latency slide changes**, especially on Windows.

[User guide](docs/guide.md) · [简体中文](docs/zh-CN.md) · [Commands and settings](docs/options.md) · [Development](docs/development.md)

![Default presenter layout showing two slides and private speaker notes](docs/images/presenter-parallel.png)

## PympressQt vs. Pympress

Both support dual displays, ordinary PDFs and LaTeX Beamer notes. The biggest differences are what you see while speaking and how the next slide gets to the projector.

| Feature | Pympress | PympressQt |
| --- | --- | --- |
| Presenter view | GTK 3 widgets and configurable pane layouts | Qt Quick with a quiet dark toolbar, the system accent color and resizable **Side by side** and **Sidebar** layouts |
| PDF notes | Splits slides and notes into separate panes | Adds **Focus on PDF notes** to enlarge the notes without changing the audience view |
| Rendering | Poppler and Cairo, with pre-rendering scheduled on the GTK main loop | A separate process renders visible slides first, using PDFium on Windows and Qt PDF on Linux and macOS |
| Caching | A page cache for each widget | A memory-limited cache shared across windows. The presenter can reuse a 4K audience image for a smaller preview. |

**4K slide changes on Windows.** In a local run, the audience view updated in **20.6 ms** on a cache hit and **29.6 ms** on a jump to an uncached slide (medians, 24 changes each). The cached sequence required **zero new PDF renders**.

<details>
<summary>How to reproduce the measurement</summary>

Run `python tests/benchmark.py --4k` from the repository root after installing the dependencies. The [benchmark](tests/benchmark.py) generates a 56-page solid-color PDF and checks the pixels in the audience window after each change. These results are from Windows 11 on an Intel Core i9-13900HX with PDFium and Qt's offscreen software renderer at 3840 × 2160. Timings include composition and image readback, not physical display latency. They measure PympressQt alone, not a head-to-head speedup over Pympress. Complex slides can take longer.

</details>

## Get started

[Download the latest release](https://github.com/FxMarkBrown/pympress-qt/releases/latest). The standalone packages include Python and Qt. Each comes with a separate `.sha256` file to verify the download.

| Platform | Package | Start the presenter |
| --- | --- | --- |
| Windows x64 | Per-user MSI (English or Simplified Chinese) or portable ZIP | Open **PympressQt** from Start, or extract the entire ZIP and run `PympressQt.exe`. |
| Linux x86_64 | `.tar.gz` | Extract the archive and run `./PympressQt/PympressQt`. |
| macOS 15+ on Apple Silicon | `.app` ZIP | Unzip and move `PympressQt.app` to Applications. The app is not notarized. |

To run from source, activate a Python 3.11–3.14 virtual environment. Clone the repository or skip the first two commands if you already have a checkout:

```sh
git clone https://github.com/FxMarkBrown/pympress-qt.git
cd pympress-qt
python -m pip install .
python -m pympressqt
```

Choose **Open PDF** or press **Ctrl+O**. No document opens automatically. To go straight to a talk, run `python -m pympressqt slides.pdf`.

## Set up the presenter

**Side by side** shows the current slide and the next slide above a wide notes pane. Press **V** for **Sidebar** when the current slide needs more space. Drag the dividers to resize panes. In **Settings → Layout**, choose where the notes go and how many upcoming slides to preview (one to four).

![Sidebar with a larger current slide, a preview and notes](docs/images/presenter-sidebar.png)

**Beamer notes** can be part of the PDF itself. If your slides occupy the left half of each page, select **Notes on the right** in the PDF notes menu. **Focus on PDF notes** gives you a large reading pane without changing the slide sent to the audience. The notes keep their original typography, figures and equations.

![A wide PDF split into a large notes pane on the left and two slide previews on the right](docs/images/pdf-notes.png)

## Give a talk

1. Set the desktop to **Extend**, not mirror. Check the notes split, then choose **Show display** for a window or **F11** for full screen. Confirm the audience screen before projecting.
2. Press **Space** to advance, **Left** to go back, **D** for an overview or **G** to jump to a slide number or label. **B** blanks and restores the audience screen.
3. Press **P** to start or pause the timer. Use **L** for the laser pointer, **H** to draw and **Z** to zoom. **Ctrl+T** opens your timing report.

The [user guide](docs/guide.md) covers projection checks, PDF comments, temporary notes, media and automatic slide changes. The interface is available in English and Simplified Chinese.

## Project and license

PympressQt uses PySide6 and QML. No GTK installation is required. The Python package and command are `pympressqt`; the original `pympress` command belongs to the upstream project.

Released under the [GNU GPL, version 2 or later](LICENSE.txt). Thanks to Thomas Jost (Schnouki), Cimbali and the [Pympress contributors](https://github.com/Cimbali/pympress/graphs/contributors) for the original application, translations and presentation tools.
