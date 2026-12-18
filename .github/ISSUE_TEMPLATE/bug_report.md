---
name: Bug report
about: Report a problem in PympressQt
title: ''
labels: ''
assignees: ''

---

**Describe the bug**
A clear and concise description of what the bug is.

**To Reproduce**
Steps to reproduce the behavior:
1. Go to '...'
2. Click on '....'
3. Scroll down to '....'
4. See error

**Expected behavior**
A clear and concise description of what you expected to happen.

**Screenshots**
If applicable, add screenshots to help explain your problem.

**Environment (please complete the following information):**
 - OS: [e.g. Ubuntu]
 - Python version: [e.g. 3.12, or bundled]
 - PympressQt version: [python -m pympressqt --version or PympressQt-cli.exe --version]
 - Installation method: [e.g. source, wheel, portable ZIP, MSI]

**Debug information (see below for file locations)**
 - Which renderer and displays were in use?
 - With `--log debug`, what is reported in pympressqt.log? Remove any private paths before sharing.
 - Does the problem still happen if you remove your config file?
   (You can just move the config file to a different location to be able to restore it after testing)


**Additional context**
Add any other context about the problem here.


<!-- --------------------------------------------------------------------------------------------------

The portable profile, when enabled, is beside PympressQt.exe in pympress-qt.ini.

The **log file** is located in the user cache folder, thus one of the following locations:
On Linux:

    $XDG_CACHE_HOME/pympressqt.log
    ~/.cache/pympressqt.log

On macOS:

    ~/Library/Logs/pympressqt.log

On Windows:

    %LOCALAPPDATA%\pympressqt.log
    %APPDATA%\pympressqt.log

The **config file** is located in the user preference folder, thus one of the following locations:
On Linux:

    $XDG_CONFIG_HOME/pympress-qt.ini
    ~/.config/pympress-qt.ini

On macOS:

    ~/Library/Preferences/pympress-qt.ini

On Windows:

    %APPDATA%\pympress-qt.ini

--------------------------------------------------------------------------------------------------  -->
