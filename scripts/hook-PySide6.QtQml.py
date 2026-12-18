# SPDX-License-Identifier: GPL-2.0-or-later
"""Collect only the Qt Quick modules imported by the PympressQt presenter."""

import json
from pathlib import Path
import subprocess
import sys

from PyInstaller.utils.hooks.qt import add_qt6_dependencies, pyside6_library_info

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
source = Path(__file__).resolve().parents[1] / 'pympressqt/share/qml'
imports = Path(pyside6_library_info.location['QmlImportsPath'])
executables = Path(pyside6_library_info.location['LibraryExecutablesPath'])
scanner = executables / ('qmlimportscanner.exe' if sys.platform == 'win32' else 'qmlimportscanner')
modules = json.loads(subprocess.check_output([scanner, '-rootPath', source, '-importPath', imports]))

for module in modules:
    if module['type'] != 'module' or module['name'] == 'QML':
        continue
    parts = module['name'].split('.')
    if parts[:2] == ['QtQuick', 'Controls'] and len(parts) > 2 and parts[2] not in ('Basic', 'impl'):
        continue
    path = Path(module['path'])
    if not (path / 'qmldir').is_file():
        raise RuntimeError(f'Missing QML module {module["name"]}')
    for directory in (path, path / 'qml'):
        if not directory.is_dir():
            continue
        target = str(Path(pyside6_library_info.qt_rel_dir) / 'qml' / directory.relative_to(imports))
        for file in directory.iterdir():
            if file.suffix == '.dll' or file.suffix == '.dylib' or file.suffix == '.so':
                binaries.append((str(file), target))
            elif file.name == 'qmldir' or file.suffix in ('.qml', '.js', '.mjs'):
                datas.append((str(file), target))
