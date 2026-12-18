# SPDX-License-Identifier: GPL-2.0-or-later
"""Local PDF snapshots and directory notifications."""

import os
from pathlib import Path
import sys


def file_stamp(path):
    """Serializable identity for watcher events and save destination checks."""
    try:
        info = Path(path).stat()
    except FileNotFoundError:
        return None
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def open_pdf(path):
    """Read from a short-lived handle and allow an editor to rename the open file."""
    if sys.platform != 'win32':
        return open(str(path), 'rb')

    import _winapi
    import msvcrt

    def shared_reader(name, flags):
        # The default CRT opener omits FILE_SHARE_DELETE, blocking editors that
        # rename the original to a backup before installing the new file.
        share_read, share_write, share_delete = 1, 2, 4
        handle = _winapi.CreateFile(name, _winapi.GENERIC_READ, share_read | share_write | share_delete,
                                    0, _winapi.OPEN_EXISTING, 0, 0)
        try:
            return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except OSError:
            _winapi.CloseHandle(handle)
            raise

    return open(str(path), 'rb', opener=shared_reader)


class DirectoryChanges:
    """Windows directory notification handle, independent of the watched document's lifetime."""

    def __init__(self, directory):
        import ctypes
        from weakref import finalize

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        first = kernel.FindFirstChangeNotificationW
        first.argtypes = ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint
        first.restype = ctypes.c_void_p
        self._next = kernel.FindNextChangeNotification
        self._next.argtypes = [ctypes.c_void_p]
        close = kernel.FindCloseChangeNotification
        close.argtypes = [ctypes.c_void_p]
        file_name, size, last_write = 0x01, 0x08, 0x10
        self.handle = first(directory, False, file_name | size | last_write)
        if self.handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self.close = finalize(self, close, self.handle)

    def rearm(self):
        return self.close.alive and self._next(self.handle)
