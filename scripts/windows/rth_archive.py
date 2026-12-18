# SPDX-License-Identifier: GPL-2.0-or-later
"""Cache the small embedded Python archive for the Windows one-directory build."""


def _cache_executable():
    import io
    import os
    import sys
    import pyimod01_archive

    # PyInstaller reopens the executable for every module. Provide a private cursor
    # per import, sharing the same immutable bytes. Do not alter builtins.open or
    # keep an extra file handle open while the presenter is running.
    filename = sys.executable
    try:
        with open(filename, 'rb') as source:
            size = os.fstat(source.fileno()).st_size
            if not 0 < size <= 8 * 1024**2:
                return
            image = source.read(size)
            if len(image) != size:
                return
    except (OSError, MemoryError):
        return  # The cache is optional. Keep the standard archive reader.

    def open_archive(path, mode):
        if path == filename and mode == 'rb':
            return io.BytesIO(image)
        return open(path, mode)

    pyimod01_archive.open = open_archive


_cache_executable()
del _cache_executable
