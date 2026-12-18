# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the compiled Windows Installer tables and cabinet, not just the WiX input."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET


FAMILY = '{48ABB4BD-B4E9-4048-9120-E01483F34543}'
PROGID = 'PympressQt.PDF'


def rows(db, table, columns, where=''):
    fields = columns.split()
    names = ', '.join(f'`{name}`' for name in fields)
    view = db.OpenView(f'SELECT {names} FROM `{table}` {where}')
    view.Execute(None)
    try:
        while record := view.Fetch():
            yield tuple(record.GetString(i + 1) for i in range(len(fields)))
    finally:
        view.Close()


def inspect(msi, version, locale):
    from _msi import MSIDBOPEN_READONLY, OpenDatabase, PID_TEMPLATE

    db = OpenDatabase(str(msi), MSIDBOPEN_READONLY)
    text = {node.get('Id'): node.get('Value') for node in ET.parse(locale).getroot()}
    props = dict(rows(db, 'Property', 'Property Value'))
    assert props['ProductName'] == 'PympressQt' and props['ProductVersion'] == version
    assert props['UpgradeCode'] == FAMILY and props['ProductLanguage'] == text['Language']
    assert db.GetSummaryInformation(0).GetProperty(PID_TEMPLATE) == ('x64;' + text['Language']).encode()
    assert 'ALLUSERS' not in props and 'MSIINSTALLPERUSER' not in props
    assert props['MSIRESTARTMANAGERCONTROL'] == 'DisableShutdown'
    conditions = dict(rows(db, 'LaunchCondition', 'Condition Description'))
    assert conditions['NOT ALLUSERS'] == text['PerUser']
    assert conditions['NOT WIX_DOWNGRADE_DETECTED'] == text['NewerInstalled']
    label, = rows(db, 'Control', 'Text', "WHERE `Dialog_`='WelcomeEulaDlg' AND `Control`='InstallNoShield'")
    assert label[0] and (label[0].isascii() == (text['Language'] == '1033'))
    # 513: migrate features, inclusive upper bound. 2: detect newer versions only.
    assert set(rows(db, 'Upgrade', 'UpgradeCode VersionMin VersionMax Language Attributes ActionProperty')) == {
        (FAMILY, '', version, '', '513', 'WIX_UPGRADE_DETECTED'),
        (FAMILY, version, '', '', '2', 'WIX_DOWNGRADE_DETECTED'),
    }
    order = {name: int(n) for name, n in rows(db, 'InstallExecuteSequence', 'Action Sequence')}
    assert order['InstallInitialize'] < order['RemoveExistingProducts'] < order['ProcessComponents']
    assert 'WriteEnvironmentStrings' not in order and 'RemoveEnvironmentStrings' not in order
    shortcut, = rows(db, 'Shortcut', 'Directory_ Name Target WkDir Component_')
    assert shortcut[0] == 'ProgramMenuFolder' and shortcut[1].split('|')[-1] == 'PympressQt'
    assert shortcut[2:] == ('[#PresenterExe]', 'INSTALLFOLDER', 'ShellIntegration')
    registry = {}
    for root, key, name, value, owner in rows(db, 'Registry', 'Root Key Name Value Component_'):
        assert root == '1' and 'userchoice' not in key.lower(), key  # HKCU only
        if owner != 'ShellIntegration':
            assert key == r'Software\PympressQt\Components' and owner == 'c' + name and value == '#1'
            continue
        assert (key, name) not in registry
        registry[key, name] = value
    capabilities = r'Software\PympressQt\Capabilities'
    handler = 'Software\\Classes\\' + PROGID
    assert registry == {
        (r'Software\RegisteredApplications', 'PympressQt'): capabilities,
        (capabilities, 'ApplicationName'): 'PympressQt',
        (capabilities, 'ApplicationDescription'): text['Description'],
        (capabilities, 'ApplicationIcon'): '"[#PresenterExe]",0',
        (capabilities + r'\FileAssociations', '.pdf'): PROGID,
        (r'Software\Classes\.pdf\OpenWithProgids', PROGID): '',
        (handler, ''): text['Document'],
        (handler + r'\DefaultIcon', ''): '"[#PresenterExe]",0',
        (handler + r'\shell\open\command', ''): '"[#PresenterExe]" "%1"',
    }
    directories = {key: (parent, name.split('|')[-1]) for key, parent, name in
                   rows(db, 'Directory', 'Directory Directory_Parent DefaultDir')}
    assert directories['INSTALLFOLDER'] == ('LocalAppDataFolder', 'PympressQt')
    components = {}
    for key, directory, attributes in rows(db, 'Component', 'Component Directory_ Attributes'):
        assert int(attributes) == 260  # x64, registry key path, never permanent
        components[key] = directory
    assert set(rows(db, 'RemoveFile', 'DirProperty FileName InstallMode')) == {
        (directory, '', '2') for directory in components.values()}  # Empty directories only, on uninstall.
    paths = {}
    for key, component, name in rows(db, 'File', 'File Component_ FileName'):
        assert (component == 'ShellIntegration') == (key == 'PresenterExe')
        path = Path(name.split('|')[-1])
        directory = components[component]
        seen = set()
        while directory != 'INSTALLFOLDER':
            assert directory not in seen
            seen.add(directory)
            directory, segment = directories[directory]
            path = segment / path
        assert path not in paths and Path(key).name == key
        paths[path] = key
    assert paths[Path('PympressQt.exe')] == 'PresenterExe'
    return props['ProductCode'], paths


def verify(wix, msi, version, locale, source):
    """Never run an MSI on the build host. Extract the cabinet without installing it."""
    from scripts.windows.check_bundle import check
    code, files = inspect(msi, version, locale)
    assert set(files) == {file.relative_to(source) for file in source.rglob('*') if file.is_file()}
    with TemporaryDirectory(dir=msi.parent) as work:
        temp = Path(work)
        subprocess.run([wix, 'msi', 'decompile', '-sui', '-x', 'export', '-o', 'audit.wxs', msi],
                       cwd=temp, check=True)
        content = temp / 'export/File'
        assert set(files.values()) == {f.name for f in content.iterdir()}
        folder = temp / 'PympressQt'
        for path, identifier in files.items():
            data = content / identifier
            assert data.read_bytes() == (source / path).read_bytes(), path
            (folder / path).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(data, folder / path)
        print(f'{msi.name}: tables and {len(files)} embedded files verified')
        check(folder, temp, startup_runs=1)
    return code


def require_hosted_runner(args, env):
    """Fail before any system changes if invoked locally, automatically or without explicit opt-in."""
    if (not __debug__ or env.get('GITHUB_ACTIONS') != 'true' or env.get('RUNNER_ENVIRONMENT') != 'github-hosted' or
            env.get('GITHUB_EVENT_NAME') != 'workflow_dispatch' or args != ['--ci-install']):
        sys.exit('Real installation is restricted to disposable GitHub-hosted Windows runners')


def lifecycle():
    """Exercise real install, upgrade, repair and removal only on a disposable hosted runner."""
    require_hosted_runner(sys.argv[1:], os.environ)
    import ctypes
    import winreg
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    from scripts.windows.check_bundle import make_deck, wait_frame
    from pympressqt import __version__
    from scripts.windows import installer
    from tests import SAMPLES

    def value(key, name=''):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                return winreg.QueryValueEx(handle, name)[0]
        except FileNotFoundError:
            return None

    folder = Path(os.environ['LOCALAPPDATA']) / 'PympressQt'
    roaming = Path(os.environ['APPDATA'])
    shortcut = roaming / 'Microsoft/Windows/Start Menu/Programs/PympressQt.lnk'
    profile = roaming / 'pympress-qt.ini'
    gtk = roaming / 'pympress.ini'
    command = r'Software\Classes\PympressQt.PDF\shell\open\command'
    open_with = r'Software\Classes\.pdf\OpenWithProgids'
    choice = r'Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice'
    registered = r'Software\RegisteredApplications'

    def defaults():
        return value(choice, 'ProgId'), value(r'Software\Classes\.pdf'), value('Environment', 'Path')

    before = defaults()
    assert not any(path.exists() for path in (folder, shortcut, profile, gtk))
    assert value(command) is None and value(registered, 'PympressQt') is None and value(open_with, PROGID) is None
    dist = root / 'dist'
    archive = dist / f'PympressQt-{__version__}-windows-x64.zip'
    en, zh = [dist / f'{archive.stem}-{lang}.msi' for lang in ('en-US', 'zh-CN')]
    exe = folder / 'PympressQt.exe'
    cli = folder / 'PympressQt-cli.exe'
    logs = root / 'build/msi-logs'
    logs.mkdir(exist_ok=True)

    # Check Installer registration directly, not a particular Add/Remove Programs registry view.
    query_state = ctypes.WinDLL('msi.dll').MsiQueryProductStateW
    query_state.argtypes = [ctypes.c_wchar_p]
    query_state.restype = ctypes.c_int

    def check_products(active):
        for msi, product in products.items():
            state = query_state(product)
            assert state == (5 if msi == active else -1), (msi, state)  # INSTALLSTATE_DEFAULT or UNKNOWN

    def install(name, flag, path, expected=0):
        process = subprocess.run([Path(os.environ['SystemRoot']) / 'System32/msiexec.exe', flag, path,
                                  '/qn', '/norestart', '/L*v', logs / (name + '.log')], timeout=150)
        assert process.returncode == expected, (name, process.returncode)
        assert before == defaults()
        print(name, process.returncode)

    with TemporaryDirectory() as work:
        temp = Path(work)
        # This non-distributable predecessor exists only in the runner's temporary directory.
        previous = temp / 'previous.msi'
        source = installer.unpack(archive, temp)
        (source / 'obsolete.txt').write_text('obsolete')
        installer.payload(source, temp / 'files.wxs')
        installer.artwork(source, temp)
        wix, ui = installer.tools(temp)
        locale = installer.compile_msi(wix, ui, previous, 'en-US', '0.0.1')
        products = {previous: inspect(previous, '0.0.1', locale)[0],
                    en: inspect(en, __version__, locale)[0],
                    zh: inspect(zh, __version__, installer.HERE / 'zh-CN.wxl')[0]}
        assert len(set(products.values())) == 3
        check_products(None)
        install('install', '/i', previous)
        check_products(previous)
        assert (folder / 'obsolete.txt').is_file()
        gtk.write_text('[presenter]\nnext_slide_count = 2\n')
        profile.write_text('[presenter]\nlayout = sidebar\n')
        custom = folder / 'user.txt'
        custom.write_text('keep')
        install('upgrade', '/i', zh)
        check_products(zh)
        assert not (folder / 'obsolete.txt').exists() and custom.read_text() == 'keep'
        assert 'layout = sidebar' in profile.read_text()
        install('reject-downgrade', '/i', previous, expected=1603)
        # 1603 alone also covers unrelated failures. Require the actual downgrade detection in the log.
        downgrade = (logs / 'reject-downgrade.log').read_bytes().replace(b'\0', b'')
        assert b'WIX_DOWNGRADE_DETECTED' in downgrade and products[zh].encode('ascii') in downgrade
        check_products(zh)
        assert not (folder / 'obsolete.txt').exists()
        install('change-language', '/i', en)
        check_products(en)
        assert shortcut.exists() and exe.exists() and cli.exists()
        assert value(command) == f'"{exe}" "%1"' and value(open_with, PROGID) == ''
        assert value(registered, 'PympressQt') == r'Software\PympressQt\Capabilities'
        repaired_resource = folder / 'runtime/pympressqt/share/defaults.conf'
        repaired_resource.unlink()
        install('repair', '/fa', en)
        check_products(en)
        assert repaired_resource.read_bytes() == (source / repaired_resource.relative_to(folder)).read_bytes()
        deck = temp / SAMPLES['file_with_hash']
        make_deck(deck)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', LOCALAPPDATA=str(temp))
        with subprocess.Popen([exe, '--log', 'DEBUG', deck], env=env) as gui:
            try:
                wait_frame(gui, temp / 'pympressqt.log', portrait=True)
                subprocess.run([cli, '--quit'], env=env, timeout=30, check=True)
                assert gui.wait(timeout=30) == 0
            finally:
                if gui.poll() is None:
                    gui.kill()
        saved = profile.read_bytes()
        install('uninstall', '/x', en)
        check_products(None)
        assert profile.read_bytes() == saved and 'next_slide_count = 2' in gtk.read_text()
        assert not shortcut.exists() and list(folder.iterdir()) == [custom] and custom.read_text() == 'keep'
        assert value(command) is None and value(open_with, PROGID) is None and value(registered, 'PympressQt') is None


if __name__ == '__main__':
    lifecycle()
