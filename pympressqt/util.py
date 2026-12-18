# -*- coding: utf-8 -*-
#
#       util.py
#
#       Copyright 2009, 2010 Thomas Jost <thomas.jost@gmail.com>
#       Copyright 2015 Cimbali <me@cimba.li>
#
#       This program is free software; you can redistribute it and/or modify
#       it under the terms of the GNU General Public License as published by
#       the Free Software Foundation; either version 2 of the License, or
#       (at your option) any later version.
#
#       This program is distributed in the hope that it will be useful,
#       but WITHOUT ANY WARRANTY; without even the implied warranty of
#       MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#       GNU General Public License for more details.
#
#       You should have received a copy of the GNU General Public License
#       along with this program; if not, write to the Free Software
#       Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston,
#       MA 02110-1301, USA.
"""Paths for bundled resources, user preferences and logs."""

import os
from pathlib import Path
import sys


SHARE = Path(__file__).resolve().parent / 'share'


def get_portable_config():
    """Look beside the public launcher, not inside the frozen runtime directory."""
    location = Path(sys.executable) if getattr(sys, 'frozen', False) else Path(__file__).resolve()
    return location.with_name('pympress.conf')


def get_default_config():
    return SHARE / 'defaults.conf'


def get_user_config():
    """The original profile path also identifies the instance and its Qt settings directory."""
    if sys.platform == 'win32':
        return Path(os.getenv('APPDATA') or Path.home() / 'AppData/Roaming') / 'pympress.ini'
    if sys.platform == 'darwin':
        return Path.home() / 'Library/Preferences/pympress'
    return Path(os.getenv('XDG_CONFIG_HOME') or '~/.config').expanduser() / 'pympress'


def get_log_path():
    if sys.platform == 'win32':
        directory = Path(os.getenv('LOCALAPPDATA') or get_user_config().parent)
    elif sys.platform == 'darwin':
        directory = Path.home() / 'Library/Logs'
    else:
        directory = Path(os.getenv('XDG_CACHE_HOME') or '~/.cache').expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    return directory / 'pympressqt.log'
