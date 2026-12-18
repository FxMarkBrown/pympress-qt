# PympressQt

Present a PDF on one screen and keep your notes, timer and next slides on another. **PympressQt** is an independent Qt Quick fork of [Pympress](https://github.com/Cimbali/pympress). It works with ordinary PDFs and with slides exported from LaTeX Beamer.

[User guide](docs/guide.md) · [简体中文](docs/zh-CN.md) · [Commands and settings](docs/options.md) · [Development](docs/development.md)

![Default presenter layout showing two slides and private speaker notes](docs/images/presenter-parallel.png)

## Get started

Find standalone packages on the [PympressQt Releases page](https://github.com/FxMarkBrown/pympress-qt/releases). They include Python and Qt. If a build is not yet available, use the source instructions below.

| Platform | Package | Start the presenter |
| --- | --- | --- |
| Windows x64 | Per-user MSI or portable ZIP | Open **PympressQt** from Start, or extract the entire ZIP and run `PympressQt.exe`. |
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

PympressQt uses PySide6 and QML. A separate process renders slides with PDFium on Windows or Qt PDF on Linux and macOS. No GTK installation is required. The Python package and command are `pympressqt`; the original `pympress` command belongs to the upstream project.

Released under the [GNU GPL, version 2 or later](LICENSE.txt). Thanks to Thomas Jost (Schnouki), Cimbali and the [Pympress contributors](https://github.com/Cimbali/pympress/graphs/contributors) for the original application, translations and presentation tools.
