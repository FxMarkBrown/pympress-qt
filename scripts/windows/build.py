# SPDX-License-Identifier: GPL-2.0-or-later
"""Build and verify the Qt-only portable ZIP in a dedicated Windows venv."""

from hashlib import file_digest
from importlib.metadata import version
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def pack_qml(source, target):
    """Keep relative imports intact in a single memory-mappable Qt resource."""
    rcc = Path(sys.prefix) / 'Lib/site-packages/PySide6/rcc.exe'
    root = ET.Element('RCC')
    group = ET.SubElement(root, 'qresource', prefix='/pympressqt/qml')
    for path in sorted(source.iterdir()):
        if path.name in ('qmldir', 'FluentIcons.ttf') or path.suffix == '.qml':
            ET.SubElement(group, 'file', alias=path.name).text = path.resolve().as_posix()
    with TemporaryDirectory() as folder:
        manifest = Path(folder) / 'presenter.qrc'
        ET.ElementTree(root).write(manifest, encoding='utf-8')
        subprocess.run([rcc, '--binary', '--no-compress', '-o', target, manifest], check=True)


def main():
    if (sysconfig.get_platform() != 'win-amd64' or sys.version_info[:2] != (3, 12) or
            sys.implementation.name != 'cpython' or sys.prefix == sys.base_prefix):
        sys.exit('Use a dedicated Windows x64 CPython 3.12 venv with scripts/windows/requirements.txt')
    for line in (HERE / 'requirements.txt').read_text('utf8').splitlines():
        if line and not line.startswith('#'):
            package, pin = line.split('==')
            if version(package) != pin:
                sys.exit(f'Expected {line}; reinstall scripts/windows/requirements.txt')

    sys.path.insert(0, str(ROOT))
    from pympressqt import __version__

    # Do not let other applications on PATH supply OpenSSL, the CRT or Qt plugins.
    base, windows = Path(sys.base_prefix), Path(os.environ['SystemRoot'])
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('PYTHON', 'QT', 'QML', 'PYI_'))}
    env['PATH'] = os.pathsep.join(map(str, (base / 'DLLs', base, windows / 'System32', windows)))

    def run(*args):
        subprocess.run([sys.executable, '-I', '-B', '-u', *args], env=env, cwd=ROOT, check=True)

    run('-m', 'unittest', 'discover', '-s', 'tests', '-t', '.', '-p', 'test_i18n.py')
    dist = ROOT / 'dist'
    dist.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dist, prefix='qt-') as staging:
        stage = Path(staging)
        run('-m', 'PyInstaller', '--workpath', stage / 'work', '--distpath', stage, HERE / 'pympressqt.spec')
        bundle = stage / 'PympressQt'
        archive = stage / f'PympressQt-{__version__}-windows-x64.zip'
        with ZipFile(archive, 'w', compression=ZIP_DEFLATED) as output:
            for path in sorted(bundle.rglob('*')):
                if path.is_file():
                    output.write(path, path.relative_to(stage))
        run(HERE / 'check_bundle.py', archive)
        with archive.open('rb') as source:
            digest = file_digest(source, 'sha256').hexdigest()
        checksum = archive.with_suffix('.zip.sha256')
        checksum.write_text(f'{digest}  {archive.name}\n', encoding='ascii', newline='\n')
        for path in (archive, checksum):
            path.replace(dist / path.name)
        print(f'{dist / archive.name}\nSHA256: {digest}')


if __name__ == '__main__':
    main()
