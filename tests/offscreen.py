# SPDX-License-Identifier: GPL-2.0-or-later
"""Create deterministic Qt virtual desktops for interaction tests and benchmarks."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QObject
from pympressqt.qt import create_application


def create_offscreen(*screens):
    os.environ.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
    desktop = screens or [dict(name='Desk', width=2560, height=1440)]
    # QPA interprets a Windows drive colon as a separator between plugin options.
    previous = Path.cwd()
    with TemporaryDirectory() as folder:
        try:
            os.chdir(folder)
            Path('screens.json').write_text(json.dumps(dict(screens=desktop)), encoding='utf8')
            return create_application(['check', '-platform', 'offscreen:configfile=screens.json'])
        finally:
            os.chdir(previous)


def find_item(window, name):
    obj = window.findChild(QObject, name)
    if obj is None:  # Repeater and ListView delegates belong to the visual tree.
        pending = [window.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
    assert obj is not None, name
    return obj
