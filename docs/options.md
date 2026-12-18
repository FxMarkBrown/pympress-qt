# Commands and settings

## Starting a presentation

From an environment with PympressQt installed:

```sh
python -m pympressqt --help
python -m pympressqt --notes right --talk-time 10:30 slides.pdf
python -m pympressqt --sidebar other.pdf
python -m pympressqt --new-instance --parallel --renderer qt slides.pdf
```

The `pympressqt` launcher and `python -m pympressqt` start the same presenter. For terminal output from a standalone package, use `PympressQt-cli.exe` on Windows or `PympressQt-cli` on Linux. The Windows MSI does not modify `PATH`. `pympress-qt` and the `--qt` flag are accepted for earlier Qt shortcuts. PympressQt does not install a `pympress` command.

| Option | Effect |
| --- | --- |
| `--parallel`, `--sidebar` | Choose the presenter layout, not the PDF split. |
| `-N`, `--notes` | Set the position of the notes in the specified PDF. |
| `-t`, `--talk-time` | Set a target in minutes or `MM:SS`. `10:30` means ten minutes and thirty seconds. |
| `--new-instance` | Open an independent window. It reads preferences but does not save them or accept remote commands. |
| `--renderer qt` | Use Qt PDF. This is the default outside Windows and a fallback on Windows. |
| `--renderer pdfium` | Select the standalone PDFium backend when available on Windows. |
| `--log debug` | Write detailed diagnostics. Review the log for private information before sharing. |
| `--version` | Print the product name and version. |

## PDF notes

`--notes` names the **private** region. Omit it for automatic detection. You can also change the mapping from the page icon in the notes toolbar.

| Value | PDF arrangement |
| --- | --- |
| `none` | Each complete page is one slide. |
| `right`, `left` | Notes occupy that half of each page. The audience sees the other half. |
| `top`, `bottom` | Notes occupy the top or bottom half. |
| `after` | Slides come first and notes follow in the second half of the document. |
| `odd` | Page 1 is a slide, page 2 its notes, page 3 the next slide, and so on. |
| `prefix` | A page labelled `A` is paired with an immediately following page labelled `notes:A`. |

An unmatched slide can have no notes. Check the detected layout before projecting, particularly if your PDF mixes page sizes or contains unlabeled notes pages.

## Control a running talk

A second launch normally activates the presenter for the same profile. A filename replaces the current document; the same path requests a reload. You can send one or more actions from a second terminal:

```sh
python -m pympressqt --next
python -m pympressqt --last --prev
python -m pympressqt --blank
```

Use `--first`, `--last`, `--next`, `--prev`, `--blank`, `--pause` and `--reset` with an open PDF. Send `--quit` alone. Finish any open edit and save or discard pending PDF comments in the presenter before requesting a replacement or exit. To compare renderers, start another window with `--new-instance`.

## Preferences

Open **Settings** with the gear or **Ctrl+,**. The system language is used by default; English and Simplified Chinese are available. Language changes affect controls, not your document or drafts. Under **Shortcuts**, separate alternatives with spaces, for example `Right PgDown`. Leave a field empty to disable that action. The bitmap cache budget takes effect on restart.

PympressQt saves `pympress-qt.ini` on normal exit. Existing Qt profiles keep their original filename. Compatible shortcuts and pen settings can be imported from the original Pympress profile without writing to it. When available, **Settings → Layout → Import from GTK** offers compatible layouts.

| Platform | Directory for `pympress-qt.ini` | Directory for `pympressqt.log` |
| --- | --- | --- |
| Windows | `%APPDATA%` | `%LOCALAPPDATA%` |
| Linux | `$XDG_CONFIG_HOME` or `~/.config` | `$XDG_CACHE_HOME` or `~/.cache` |
| macOS | `~/Library/Preferences` | `~/Library/Logs` |

For a portable Windows profile, exit and create an empty `pympress.conf` beside the executables in a writable folder. PympressQt then keeps `pympress-qt.ini` in that folder. Remove the marker while the application is closed to switch back. The two profiles are not merged.
