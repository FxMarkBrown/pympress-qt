# SPDX-License-Identifier: GPL-2.0-or-later
"""Regenerate the optional Fluent fallback from Microsoft's Regular icon font."""

from hashlib import sha256
from pathlib import Path
import sys

# Match the Segoe private-use codes in QML; never install the result system-wide.
GLYPHS = {
    0xE70D: 'chevron_down_12', 0xE70F: 'edit_16', 0xE711: 'dismiss_16', 0xE713: 'settings_16',
    0xE71A: 'stop_16', 0xE71F: 'zoom_out_16', 0xE72B: 'arrow_left_16', 0xE72C: 'arrow_clockwise_16',
    0xE73E: 'checkmark_12', 0xE73F: 'full_screen_minimize_16', 0xE740: 'full_screen_maximize_16',
    0xE74D: 'delete_16', 0xE74E: 'save_16', 0xE74F: 'speaker_mute_16', 0xE75C: 'eraser_20',
    0xE767: 'speaker_2_16', 0xE768: 'play_16', 0xE769: 'pause_16', 0xE76B: 'chevron_left_16',
    0xE76C: 'chevron_right_16', 0xE7A1: 'weather_sunny_16', 0xE7A6: 'arrow_redo_16', 0xE7A7: 'arrow_undo_16',
    0xE7B3: 'eye_16', 0xE7BA: 'warning_16', 0xE7C9: 'laser_tool_20', 0xE7E6: 'highlight_16',
    0xE7F4: 'desktop_16', 0xE823: 'clock_16', 0xE838: 'folder_open_16', 0xE8A3: 'zoom_in_16',
    0xE8A4: 'bookmark_16', 0xE8A5: 'slide_layout_20', 0xE8E7: 'font_decrease_20', 0xE8E8: 'font_increase_20',
    0xE8FB: 'checkmark_circle_16', 0xE90A: 'comment_16', 0xED1A: 'eye_off_16', 0xF0E2: 'grid_16',
}


def build(source):
    """Use the pinned upstream tree; no network or fontTools dependency at runtime."""
    from fontTools import subset
    from fontTools.ttLib import TTFont

    original = source / 'fonts/FluentSystemIcons-Regular.ttf'
    license_text = (source / 'LICENSE').read_text('utf8')
    font_hash = '8a8a6a93c3a41540ff88dfea6e070791f4513a0e26a72753cf55b5275fd7e1da'
    license_hash = '69bc45dc42b9acb96a69823adbc6ae538374e3c0bde169b855b32c48eaaef52f'
    if (sha256(original.read_bytes()).hexdigest() != font_hash
            or sha256(license_text.encode()).hexdigest() != license_hash):
        raise ValueError('Expected microsoft/fluentui-system-icons 1.1.348')
    font = TTFont(original, recalcTimestamp=False)
    mapping = {code: f'ic_fluent_{name}_regular' for code, name in GLYPHS.items()}
    for table in font['cmap'].tables:
        if table.isUnicode():
            table.cmap = mapping.copy()
    subsetter = subset.Subsetter()
    subsetter.populate(unicodes=mapping)
    subsetter.subset(font)
    names = font['name']
    for identifier in (1, 3, 4, 6):
        names.setName('PympressQtIcons', identifier, 3, 1, 0x409)
    names.setName(license_text, 13, 3, 1, 0x409)
    folder = Path(__file__).resolve().parents[1] / 'pympressqt/share/qml'
    font.save(folder / 'FluentIcons.ttf')
    (folder / 'FluentIcons-LICENSE.txt').write_text(license_text, encoding='utf8', newline='\n')


if __name__ == '__main__':
    build(Path(sys.argv[1]))
