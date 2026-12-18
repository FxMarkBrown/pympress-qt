# SPDX-License-Identifier: GPL-2.0-or-later
"""Build both per-user installers from the tested Qt ZIP, never from a live install."""

from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from uuid import UUID, uuid5
import xml.etree.ElementTree as ET
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
COMPONENT_NAMESPACE = UUID('206d6ab5-a4b2-4c18-a52c-cd7db5afe1bd')
LAUNCHERS = ('PympressQt.exe', 'PympressQt-cli.exe', 'PympressQt-render.exe')
WIX = '5.0.2'
PACKAGES = {
    'wix': 'f30ef0c74e2a986126539c5780be93ac24e8136eaf723b1937b26272703ae173',
    'wixtoolset.ui.wixext': '5ef2c707614b9f70b6bbadd2d4abcb4124efee215e9b16bfbc80113079a604c7',
}


def digest(path):
    from hashlib import file_digest
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def tools(stage):
    """Cache only pinned NuGet archives. No global .NET SDK, extension or PATH changes."""
    for name, expected in PACKAGES.items():
        cache = ROOT / 'build' / f'{name}-{WIX}.nupkg'
        if not cache.exists():
            url = f'https://api.nuget.org/v3-flatcontainer/{name}/{WIX}/{name}.{WIX}.nupkg'
            download = stage / cache.name
            with urlopen(url, timeout=60) as source, download.open('wb') as output:
                shutil.copyfileobj(source, output)
            if digest(download) != expected:
                raise ValueError(f'Unexpected digest for {name} {WIX}')
            cache.parent.mkdir(exist_ok=True)
            download.replace(cache)
        if digest(cache) != expected:
            raise ValueError(f'Invalid WiX cache: {cache}')
        with ZipFile(cache) as package:
            package.extractall(stage / name)
    return stage / 'wix/tools/net6.0/any/wix.exe', stage / 'wixtoolset.ui.wixext/wixext5/WixToolset.UI.wixext.dll'


def check_member(member):
    """Allow only the bundled launchers and ordinary files below runtime/."""
    name = member.orig_filename
    parts = name.split('/')
    launcher = len(parts) == 2 and parts[1] in LAUNCHERS
    runtime = len(parts) > 2 and parts[1] == 'runtime'
    if name != member.filename or parts[0] != 'PympressQt' or not (launcher or runtime):
        raise ValueError(f'Unexpected archive member: {name}')
    for part in parts:
        if (not re.fullmatch(r'[\w.+ -]+', part, re.ASCII) or part.endswith(('.', ' ')) or
                PureWindowsPath(part).is_reserved()):
            raise ValueError(f'Invalid Windows filename: {name}')
    return PureWindowsPath(*parts)


def unpack(archive, stage):
    """Reject extra roots, unsafe Windows names, duplicate destinations and portable profile files."""
    checksum = archive.with_suffix('.zip.sha256').read_text('ascii').split()
    if checksum != [digest(archive), archive.name]:
        raise ValueError('Archive does not match its SHA-256 file')
    with ZipFile(archive) as bundle:
        members = bundle.infolist()
        files = {check_member(member) for member in members}
        if len(files) != len(members) or any(parent in files for file in files for parent in file.parents):
            raise ValueError('Conflicting Windows archive paths')
        required = (*LAUNCHERS, 'runtime/PySide6/Qt6Core.dll', 'runtime/pypdfium2_raw/pdfium.dll',
                    'runtime/pympressqt/share/presenter.rcc')
        if not all(PureWindowsPath('PympressQt', name) in files for name in required):
            raise ValueError('Incomplete Qt archive')
        bundle.extractall(stage)
    return stage / 'PympressQt'


def payload(folder, destination):
    """Each directory has a stable HKCU key path and is removed only when empty."""
    root = ET.Element('Wix', xmlns='http://wixtoolset.org/schemas/v4/wxs')
    fragment = ET.SubElement(root, 'Fragment')
    directories = {folder: ET.SubElement(fragment, 'DirectoryRef', Id='INSTALLFOLDER')}
    group = ET.SubElement(fragment, 'ComponentGroup', Id='Payload')
    for directory in [folder, *sorted(p for p in folder.rglob('*') if p.is_dir())]:
        relative = directory.relative_to(folder).as_posix().casefold()
        guid = uuid5(COMPONENT_NAMESPACE, relative)
        token = guid.hex
        if directory != folder:
            directories[directory] = ET.SubElement(directories[directory.parent], 'Directory',
                                                   Id='d' + token, Name=directory.name)
        component = ET.SubElement(group, 'Component', Id='c' + token, Guid=str(guid),
                                  Directory=directories[directory].get('Id'))
        ET.SubElement(component, 'RegistryValue', Root='HKCU', Key=r'Software\PympressQt\Components',
                      Name=token, Type='integer', Value='1', KeyPath='yes')
        ET.SubElement(component, 'RemoveFolder', Id='r' + token, On='uninstall')
        for path in sorted(p for p in directory.iterdir() if p.is_file()):
            # The windowed executable and its shell registrations share a component.
            if path != folder / 'PympressQt.exe':
                ET.SubElement(component, 'File', Source=str(path.relative_to(folder.parent)))
    ET.indent(root)
    ET.ElementTree(root).write(destination, encoding='utf-8', xml_declaration=True)


def artwork(folder, stage):
    """Use the bundled license and the same application mark as the presenter."""
    from PIL import Image
    text = (folder / 'runtime/licenses/pympressqt/LICENSE.txt').read_text('ascii')
    escaped = re.sub(r'([\\{}])', r'\\\1', text).replace('\n', '\\par\n')
    (stage / 'license.rtf').write_text(r'{\rtf1\ansi{\fonttbl{\f0 Segoe UI;}}\f0\fs18 ' + escaped + '}', 'ascii')
    shutil.copyfile(ROOT / 'pympressqt/share/pixmaps/pympressqt.ico', stage / 'pympressqt.ico')
    with Image.open(folder / 'runtime/pympressqt/share/pixmaps/pympressqt.png') as icon:
        for name, height, size, xy in (('dialog', 312, 90, (36, 111)), ('banner', 58, 40, (440, 9))):
            background = Image.new('RGB', (493, height), 'white')
            if name == 'dialog':
                background.paste('#f1f3f5', (0, 0, 162, height))
            mark = icon.convert('RGBA').resize((size, size), Image.Resampling.LANCZOS)
            background.paste(mark, xy, mark)
            background.save(stage / (name + '.bmp'))


def check_launchers(folder, version):
    """Refuse a renamed or stale ZIP even if it has a valid checksum."""
    import pefile
    for name in LAUNCHERS:
        with pefile.PE(str(folder / name), fast_load=True) as pe:
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
            info = pe.VS_FIXEDFILEINFO[0]
            words = (info.FileVersionMS, info.FileVersionLS)
            actual = tuple(n for word in words for n in (word >> 16, word & 0xffff))
            if pe.FILE_HEADER.Machine != 0x8664 or actual != (*map(int, version.split('.')), 0):
                raise ValueError(f'Wrong architecture or version in {name}')


def compile_msi(wix, ui, target, culture, version):
    locale = HERE / (culture + '.wxl')
    subprocess.run([wix, 'build', '-arch', 'x64', '-ext', ui, '-culture', culture, '-wx',
                    '-d', f'Version={version}', '-pdbtype', 'none', '-cc', 'cabs',
                    HERE / 'installer.wxs', locale, 'files.wxs', '-o', target], check=True, cwd=target.parent)
    # ICE91 concerns machine-wide installs; ICE61 warns about replacing the same release
    # in another language. Verify both policies explicitly against the compiled tables.
    subprocess.run([wix, 'msi', 'validate', '-sice', 'ICE91', '-sice', 'ICE61', '-wx', target],
                   cwd=target.parent, check=True)
    return locale


def main():
    if sys.platform != 'win32' or sys.version_info[:2] != (3, 12) or not __debug__:
        sys.exit('Use Windows CPython 3.12 without -O, in the Qt build environment')
    sys.path.insert(0, str(ROOT))
    from pympressqt import __version__
    from scripts.windows.check_installer import verify
    if not re.fullmatch(r'\d+\.\d+\.\d+', __version__):
        sys.exit('MSI upgrade comparison requires a three-part version')
    dist = ROOT / 'dist'
    archive = dist / f'PympressQt-{__version__}-windows-x64.zip'
    with TemporaryDirectory(dir=dist, prefix='msi-') as temp:
        stage = Path(temp)
        folder = unpack(archive, stage)
        check_launchers(folder, __version__)
        payload(folder, stage / 'files.wxs')
        artwork(folder, stage)
        wix, ui = tools(stage)
        outputs = []
        products = set()
        for culture in ('en-US', 'zh-CN'):
            target = stage / f'{archive.stem}-{culture}.msi'
            locale = compile_msi(wix, ui, target, culture, __version__)
            products.add(verify(wix, target, __version__, locale, folder))
            checksum = target.with_suffix('.msi.sha256')
            checksum.write_text(f'{digest(target)}  {target.name}\n', 'ascii', newline='\n')
            outputs.extend((target, checksum))
        assert len(products) == 2
        for path in outputs:
            path.replace(dist / path.name)
            print(dist / path.name)


if __name__ == '__main__':
    main()
