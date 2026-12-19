# SPDX-License-Identifier: GPL-2.0-or-later
"""Standalone Linux and macOS PyInstaller layout; Windows has its audited spec."""

from importlib.metadata import distribution
import os
from pathlib import Path
import sys


root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from pympressqt import __version__

share = root / 'pympressqt/share'
resources = [
    (str(share / 'defaults.conf'), 'pympressqt/share'),
    (str(share / 'pixmaps/pympressqt.png'), 'pympressqt/share/pixmaps'),
    (str(share / 'qml'), 'pympressqt/share/qml'),
    (str(share / 'locale/pympressqt_*.qm'), 'pympressqt/share/locale'),
    (str(root / 'LICENSE.txt'), 'licenses/pympressqt'),
    (str(root / 'scripts/standalone/NOTICE.txt'), 'licenses'),
    (str(root / 'scripts/windows/licenses/Qt/LGPL-3.0-only.txt'), 'licenses/Qt'),
    (str(root / 'scripts/windows/licenses/Qt/GPL-3.0-only.txt'), 'licenses/Qt'),
    (str(root / 'scripts/windows/licenses/PDFium/LICENSE'), 'licenses/PDFium'),
    (str(root / 'scripts/windows/licenses/FFmpeg/COPYING.LGPLv2.1'), 'licenses/FFmpeg'),
    (str(root / 'scripts/windows/licenses/FFmpeg/LICENSE.md'), 'licenses/FFmpeg'),
]
python_license = Path(sys.base_prefix) / 'LICENSE.txt'
if python_license.is_file():
    resources.append((str(python_license), 'licenses/python'))
for package in ('PySide6', 'PySide6_Essentials', 'PySide6_Addons', 'shiboken6', 'pikepdf', 'lxml', 'PyInstaller'):
    package_distribution = distribution(package)
    for file in package_distribution.files or ():
        name = str(file)
        if '.dist-info/licenses/' in name:
            relative = Path(*file.parts[2:])
            resources.append((str(package_distribution.locate_file(file)), str(Path('licenses') / package / relative)))

analysis = Analysis([str(root / 'scripts/standalone_launcher.py')], pathex=[str(root)], datas=resources,
                    hookspath=[str(root / 'scripts')], excludes=[
                        'gi', 'cairo', 'watchdog', 'tkinter', 'pympressqt.render.pdfium', 'pypdfium2',
                        'PIL.AvifImagePlugin', 'PIL._avif', 'PIL._imagingtk', 'PySide6.QtWebEngineCore',
                        'PySide6.QtWidgets', 'PySide6.QtMultimediaWidgets'])
# The Qt hooks already collect catalogs in the platform-specific Qt directory.
translations = {stem + catalog.name.removeprefix('pympressqt') for catalog in (share / 'locale').glob('pympressqt_*.qm')
                for stem in ('qtbase', 'qtdeclarative')}
analysis.datas = [entry for entry in analysis.datas if 'translations' not in Path(entry[0]).parts
                  or Path(entry[0]).name in translations]
pyz = PYZ(analysis.pure)
shared = dict(exclude_binaries=True, upx=False, contents_directory='runtime')
gui = EXE(pyz, analysis.scripts, [], name='PympressQt', console=False, **shared)
cli = EXE(pyz, analysis.scripts, [], name='PympressQt-cli', console=True, **shared)
bundle = COLLECT(gui, cli, analysis.binaries, analysis.datas, upx=False, name='PympressQt')

if sys.platform == 'darwin':
    app = BUNDLE(bundle, name='PympressQt.app', icon=os.environ['PYMPRESSQT_ICNS'],
                 bundle_identifier='io.github.pympressqt',
                 version=__version__, info_plist={
                     # COLLECT inherits console=True from the last EXE (the CLI).
                     # The app itself must be a foreground document viewer.
                     'LSBackgroundOnly': False,
                     'LSMinimumSystemVersion': '15.0',
                     'CFBundleVersion': __version__,
                     'NSPrincipalClass': 'NSApplication',
                     'NSHighResolutionCapable': True,
                     'NSAppleScriptEnabled': False,
                     'CFBundleDocumentTypes': [{
                         'CFBundleTypeName': 'PDF document',
                         'CFBundleTypeRole': 'Viewer',
                         'LSItemContentTypes': ['com.adobe.pdf'],
                         'LSHandlerRank': 'Alternate',
                     }],
                 })
