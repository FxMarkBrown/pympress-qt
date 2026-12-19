# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the Qt-only Windows directory with a single shared Python/Qt runtime."""

from hashlib import sha256
from importlib.metadata import distribution
from pathlib import Path
import sys

from PyInstaller.utils.win32 import versioninfo as vi

scripts = Path(SPECPATH)
root = scripts.parents[1]
sys.path.insert(0, str(root))
from pympressqt import __version__
from scripts.windows.build import pack_qml


def version_info(name):
    version = (*map(int, __version__.split('.')), 0)
    fields = {'FileDescription': name, 'OriginalFilename': name + '.exe', 'ProductName': 'PympressQt',
              'ProductVersion': __version__, 'FileVersion': __version__}
    strings = [vi.StringStruct(key, value) for key, value in fields.items()]
    return vi.VSVersionInfo(vi.FixedFileInfo(filevers=version, prodvers=version), [
        vi.StringFileInfo([vi.StringTable('040904b0', strings)]),
        vi.VarFileInfo([vi.VarStruct('Translation', [1033, 1200])]),
    ])


share = root / 'pympressqt/share'
qml = Path(workpath) / 'presenter.rcc'
pack_qml(share / 'qml', qml)
resources = [(str(share / 'defaults.conf'), 'pympressqt/share')]
resources.extend([
    (str(qml), 'pympressqt/share'),
    (str(share / 'qml/FluentIcons-LICENSE.txt'), 'licenses/FluentIcons'),
    (str(share / 'pixmaps/pympressqt.png'), 'pympressqt/share/pixmaps'),
    (str(share / 'locale/pympressqt_*.qm'), 'pympressqt/share/locale'),
    (str(scripts / 'licenses'), 'licenses'),
    (str(root / 'LICENSE.txt'), 'licenses/pympressqt'),
    (str(Path(sys.base_prefix) / 'LICENSE.txt'), 'licenses/python'),
])
for package in ('PySide6', 'PySide6_Essentials', 'PySide6_Addons', 'shiboken6',
                'pikepdf', 'pypdfium2', 'lxml', 'Pillow', 'packaging', 'pyinstaller'):
    dist = distribution(package)
    for file in dist.files:
        if '.dist-info/licenses/' in str(file) or ('.dist-info/' in str(file) and file.name.startswith('LICENSE')):
            target = Path('licenses') / package / Path(*file.parts[2:-1])
            resources.append((str(dist.locate_file(file)), str(target)))

# Independent analysis: otherwise the PySide runtime hook loads QtCore before the worker starts.
common_excludes = ['gi', 'cairo', 'watchdog', 'tkinter', 'PIL.AvifImagePlugin', 'PIL._avif', 'PIL._imagingtk']
runtime_hooks = [str(scripts / 'rth_archive.py')]
renderer = Analysis([str(root / 'pympressqt/render/worker.py')], pathex=[str(root)],
                    runtime_hooks=runtime_hooks,
                    excludes=common_excludes + ['PySide6', 'shiboken6', 'pympressqt.render.qtpdf', 'numpy'])
if any(name.startswith(('PySide6', 'shiboken6')) for name, _, _ in renderer.pure + renderer.binaries):
    raise RuntimeError('Qt dependency in the PDFium worker')

# The pinned Windows wheel imports bindings and version by their full submodule names.
# Its raw package initializer only re-exports the bindings and calls platform.system()
# for a BSD workaround. On Windows that starts WMI. Use a namespace package for this
# private worker only; never silently bypass a changed upstream initializer.
for index, (name, path, kind) in enumerate(renderer.pure):
    if name == 'pypdfium2_raw':
        digest = sha256(Path(path).read_text('utf8').encode('utf8')).hexdigest()
        if digest != '6a794fed6419c21f801de1a0ca185e4f8637b8ef0665d95160d916fdf6307578':
            raise RuntimeError('Review pypdfium2_raw initialization before updating the Windows worker')
        renderer.pure[index] = (name, '-', kind)
        break
else:
    raise RuntimeError('Missing PDFium bindings')

analysis = Analysis([str(scripts.parent / 'standalone_launcher.py')], pathex=[str(root)], datas=resources,
                    hookspath=[str(scripts.parent)], runtime_hooks=runtime_hooks, excludes=common_excludes + [
                        'PySide6.QtWebEngineCore', 'PySide6.QtWidgets', 'PySide6.QtMultimediaWidgets',
                        'pympressqt.render.pdfium', 'pypdfium2'])
# Keep Windows and headless test platforms, not Qt developer tools or the OpenGL software renderer.
analysis.binaries = [entry for entry in analysis.binaries
                     if Path(entry[0]).name not in ('opengl32sw.dll', 'qminimal.dll', 'qdirect2d.dll')
                     and 'qmltooling' not in Path(entry[0]).parts]
translations = {stem + catalog.name.removeprefix('pympressqt') for catalog in (share / 'locale').glob('pympressqt_*.qm')
                for stem in ('qtbase', 'qtdeclarative')}
analysis.datas = [entry for entry in analysis.datas if 'translations' not in Path(entry[0]).parts
                  or Path(entry[0]).name in translations]
# Do not silently redistribute a DLL picked up from another application on the developer's PATH.
allowed = (Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve())
for name, source, kind in analysis.binaries + renderer.binaries:
    if not any(Path(source).resolve().is_relative_to(prefix) for prefix in allowed):
        raise RuntimeError(f'Unexpected binary origin for {name}: {source}')

# QProcess launches a dedicated executable. Neither presenter entry uses Python's
# multiprocessing.spawn; the compatibility worker only imports shared_memory on demand.
analysis.scripts = [entry for entry in analysis.scripts if entry[0] != 'pyi_rth_multiprocessing']
pyz = PYZ(analysis.pure)
options = dict(exclude_binaries=True, upx=False, icon=str(share / 'pixmaps/pympressqt.ico'), contents_directory='runtime')
gui = EXE(pyz, analysis.scripts, [], name='PympressQt', console=False, version=version_info('PympressQt'), **options)
cli = EXE(pyz, analysis.scripts, [], name='PympressQt-cli', console=True, version=version_info('PympressQt-cli'), **options)
worker = EXE(PYZ(renderer.pure), renderer.scripts, [], name='PympressQt-render', console=True,
             version=version_info('PympressQt-render'), **options)
bundle = COLLECT(gui, cli, worker, analysis.binaries, analysis.datas, renderer.binaries, renderer.datas,
                 upx=False, name='PympressQt')
