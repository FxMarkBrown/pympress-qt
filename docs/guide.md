# Presenter guide

## Install and open a PDF

Check [PympressQt Releases](https://github.com/FxMarkBrown/pympress-qt/releases) for standalone packages. Choose the file for your operating system and CPU architecture. The adjacent `.sha256` file lets you check for a damaged download.

- **Windows x64:** The MSI installs for the current user in `%LOCALAPPDATA%\PympressQt`. The `-en-US` and `-zh-CN` suffixes select the installer language, not the presenter language. The installer adds a Start menu shortcut and a PDF **Open with** entry without changing your default reader. For the portable ZIP, extract the whole `PympressQt` folder. Keep `PympressQt.exe`, `PympressQt-cli.exe`, `PympressQt-render.exe` and `runtime` together.
- **Linux x86_64:** Extract the `.tar.gz` archive and run `./PympressQt/PympressQt`. The build targets a desktop with glibc 2.34 or newer and system graphics libraries.
- **macOS 15 or later, Apple Silicon:** Unzip `PympressQt.app` and move it to Applications. Use **Open With → PympressQt** in Finder to present a PDF without changing your default reader. The app is not notarized. If system policy blocks it, use a source installation instead.

To install from source, clone [the PympressQt repository](https://github.com/FxMarkBrown/pympress-qt) and activate a Python 3.11–3.14 virtual environment. From the project root, run `python -m pip install .`, then `python -m pympressqt`.

The presenter starts with no document. Select **Open PDF** or press **Ctrl+O**. On a single screen you can rehearse without opening an audience window. **Ctrl+W** closes the PDF and returns to the empty workspace.

## Choose what you see

**Side by side** is the default. It gives the current and next slides equal space and puts the notes underneath. **Sidebar** enlarges the current slide and puts upcoming slides and notes beside it. Switch with **V** or the two layout buttons in the toolbar.

![The sidebar layout in English](images/presenter-sidebar.png)

Drag the dividers to resize the panes. The two layouts remember their proportions independently. In **Settings → Layout**, set **Upcoming slides** to a number from one to four. Choose **Reset layout** and then **Apply** to return to the default arrangement. Clicking a preview jumps to that slide.

![Layout settings for notes position and preview count](images/settings.png)

## Separate Beamer notes from the slide

The presenter layout controls **where panes appear**. The PDF notes menu controls **which parts of the PDF belong to the audience**. These are independent settings.

For a PDF exported with `\setbeameroption{show notes on second screen=right}`:

1. Open the PDF and look at the current slide. If it contains two halves, open the page icon in the notes toolbar and choose **Notes on the right**. The left half should now fill the current slide.
2. Choose **Focus on PDF notes** in the same toolbar. The right half of the source page becomes the large reading pane on the left of your workspace. Your current and upcoming slides stay on the right.
3. Choose **Restore presenter layout** to return to your usual workspace. The PDF split stays in effect.

![The notes half of a wide PDF enlarged beside the current and next slides](images/pdf-notes.png)

The presenter renders the notes as PDF content. It does not need OCR or a text layer. Automatic detection uses page labels and dimensions and can mistake a panoramic slide for a split page. Choose **Full slides** for an ordinary PDF. See [notes options](options.md#pdf-notes) for other arrangements.

## Check the audience screen

Set your desktop to **Extend** rather than mirror. Choose **Show display** for a window or **F11** for full screen. Check the selected screen and notes mode in the confirmation dialog. **Automatic** picks the other screen on a two-screen desktop. On one screen it opens a local preview. If there are multiple possible targets, choose one explicitly.

Check a few pages, including transitions into and out of notes. PympressQt hides supported PDF text comments from the audience copy. Drawings, text printed on the slide and unpaired notes pages can still be visible. The split is not a redaction tool.

**B** turns the audience window black. Press it again to resume. **F11** switches an open audience window between windowed and full-screen modes. **Hide display** closes the output without closing the PDF. If a display disconnects, check the desktop arrangement and restart projection manually.

## Navigate and keep time

Use **Space** or **Right** to advance and **Left** to go back. **G** accepts a number or PDF page label. In the **D** overview, browse thumbnails or bookmarks, then press **Enter** to jump or **Esc** to cancel. Browsing does not change the projected slide. **Alt+Left** and **Alt+Right** retrace your navigation history.

Set an estimated duration with **T**. Start or pause the clock with **P**. The elapsed time changes color when you reach the estimate. **Ctrl+T** opens a private timing report. **R** resets the clock.

For a repeating presentation, press **Ctrl+Shift+P**, choose a range of at least two slides, set the delay and enable looping. **P** pauses both automatic changes and the clock. Manual navigation stops automatic changes. A single pass pauses on the last slide.

## Notes, comments and ink

| Tool | Audience view | What is saved? |
| --- | --- | --- |
| Temporary speaker draft | Private | Kept in memory for the session. Copy important text elsewhere before quitting. |
| PDF text comment | Filtered from the projected copy | **Ctrl+S** writes edits to the PDF. Other PDF readers can show them. |
| Pen and highlighter | Visible on the slide | Not written to the PDF. |

Use the speech bubble to read or add comments and the pencil to edit them. **Ctrl+Shift+S** saves a copy. If another program changes the PDF while you have pending edits, save a copy to keep both versions. If a recompilation fails to load, the last working slides stay available. **Ctrl+R** retries the reload.

**L** toggles the pointer. **H** enters drawing mode; use **1–9** to choose a pen, **0** for the eraser and **Delete** to clear the drawing. **Z** selects a zoom area; **U** restores the whole slide. **M** controls supported embedded media. Automatic playback requires permission in the projection dialog.
