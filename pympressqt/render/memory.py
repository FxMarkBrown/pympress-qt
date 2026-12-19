# SPDX-License-Identifier: GPL-2.0-or-later
"""Presenter-owned shared memory for rendered pixels and the original PDF."""

import sys
from uuid import uuid4

from PySide6.QtCore import QNativeIpcKey, QSharedMemory


def _set_key(memory, name):
    if sys.platform == 'darwin':
        # Qt's legacy System V segments can be limited to 4 MiB on macOS.
        memory.setNativeKey(name, QNativeIpcKey.Type.PosixRealtime)
    else:
        memory.setKey(name)


class SharedSlot(QSharedMemory):
    """Only the presenter creates and retires names, including across worker crashes."""

    @property
    def name(self):
        # Windows workers use Python's SharedMemory and need the kernel mapping name.
        return self.nativeKey() if sys.platform in ('win32', 'darwin') else self.key()

    def allocate(self, size, *, read_only=False):
        self.release()
        # Darwin limits POSIX IPC names to 30 bytes, including the leading slash.
        name = '/pqt-' + uuid4().hex[:24] if sys.platform == 'darwin' else 'pympressqt-' + uuid4().hex
        _set_key(self, name)
        return self.create(size, QSharedMemory.ReadOnly if read_only else QSharedMemory.ReadWrite)

    def release(self):
        if not self.isAttached():
            return
        if sys.platform == 'darwin':
            # POSIX names survive the last detach. Qt does not unlink them on macOS.
            from _posixshmem import shm_unlink
            shm_unlink(self.name)
        self.detach()


class QtMemory:
    """Worker-side equivalent of the Windows SharedMemory interface."""

    def __init__(self, name):
        self.name = name
        self.memory = QSharedMemory()
        _set_key(self.memory, name)
        if not self.memory.attach():
            raise OSError(self.memory.errorString())
        self.buf = self.memory.data()

    def close(self):
        self.buf.release()
        self.memory.detach()
