# SPDX-License-Identifier: GPL-2.0-or-later
"""Single-instance delivery of one small, acknowledged command per local connection."""

import hashlib
import json
import logging
import os
from pathlib import Path
from tempfile import gettempdir
from time import monotonic, sleep

from PySide6.QtCore import QLockFile, QTimer, Slot
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from pympressqt.pages import PdfPage


LIMIT = 64 * 1024
TIMEOUT = 10000
ACTIONS = {
    'next': ('n', 'next-page'), 'prev': ('p', 'prev-page'),
    'first': ('f', 'first-page'), 'last': ('l', 'last-page'),
    'pause': ('P', 'pause-timer'), 'reset': ('r', 'reset-timer'),
    'blank': ('b', 'blank-screen'), 'quit': ('q', 'quit'),
}
LEVELS = ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')


def validate(request):
    """Only accept presentation options. Renderer and process options stay local."""
    if not isinstance(request, dict) or request.keys() - {'pdf', 'notes', 'talk_time', 'sidebar', 'actions', 'log'}:
        raise ValueError('Unknown command')
    actions = request.get('actions', [])
    if (not isinstance(actions, list) or len(actions) > 128
            or not all(isinstance(a, str) and a in ACTIONS for a in actions)):
        raise ValueError('Invalid actions')
    if 'quit' in actions and request != {'actions': ['quit']}:
        raise ValueError('Send --quit on its own')
    if 'sidebar' in request and type(request['sidebar']) is not bool:
        raise ValueError('Invalid layout')
    if 'log' in request and request['log'] not in LEVELS:
        raise ValueError('Invalid log level')
    if 'talk_time' in request and (type(request['talk_time']) is not int or not 0 <= request['talk_time'] < 2**31):
        raise ValueError('Invalid duration')
    if 'notes' in request:
        if not isinstance(request['notes'], str):
            raise ValueError('Invalid notes position')
        PdfPage.from_option(request['notes'])
    if 'pdf' in request:
        path = request['pdf']
        if not isinstance(path, str) or not Path(path).is_absolute() or not Path(path).is_file():
            raise ValueError('Expected an existing local file')


class Instance(QLocalServer):
    """The lock also arbitrates simultaneous starts on Windows named pipes."""

    def __init__(self, profile):
        super().__init__()
        identity = (str(Path.home()), os.getuid() if hasattr(os, 'getuid') else None, str(profile))
        self.name = 'pympress-qt-' + hashlib.sha256(repr(identity).encode()).hexdigest()[:24]
        self.lock = QLockFile(str(Path(gettempdir()) / (self.name + '.lock')))
        self.lock.setStaleLockTime(0)
        self.setSocketOptions(QLocalServer.UserAccessOption)
        self.setMaxPendingConnections(32)

    def claim(self):
        if not self.lock.tryLock(0):
            if self.lock.error() != QLockFile.LockFailedError:
                raise OSError('Cannot lock the PympressQt profile. Try --new-instance.')
            return False
        # Only the lock owner can remove the socket left by a crashed process.
        self.removeServer(self.name)
        if not self.listen(self.name):
            self.lock.unlock()
            raise OSError(self.errorString())
        return True

    def forward(self, request):
        data = json.dumps(request, ensure_ascii=False).encode() + b'\n'
        if len(data) > LIMIT:
            raise ValueError('Command too long')
        socket = QLocalSocket()
        deadline = monotonic() + TIMEOUT / 1000
        # The owner may still be between acquiring the lock and listen().
        while True:
            socket.connectToServer(self.name)
            if socket.waitForConnected(250):
                break
            if monotonic() >= deadline:
                raise OSError('Cannot reach the current presenter')
            socket.abort()
            sleep(0.025)
        socket.write(data)
        socket.flush()
        while not socket.canReadLine():
            remaining = int((deadline - monotonic()) * 1000)
            if remaining <= 0 or not socket.waitForReadyRead(remaining):
                raise OSError('No acknowledgement from the current presenter')
        reply = bytes(socket.readLine()).decode().strip()
        socket.disconnectFromServer()
        if reply != 'ok':
            raise ValueError(reply)

    def serve(self, handle):
        self.handle = handle
        self.newConnection.connect(self._accept)
        self._accept()

    @Slot()
    def _accept(self):
        while self.hasPendingConnections():
            socket = self.nextPendingConnection()
            socket.setReadBufferSize(LIMIT + 1)
            timeout = QTimer(socket, interval=TIMEOUT, singleShot=True)
            timeout.timeout.connect(self._expire)
            timeout.start()
            socket.disconnected.connect(socket.deleteLater)
            socket.readyRead.connect(self._receive)
            self._read(socket)

    @Slot()
    def _expire(self):
        # abort() is not a Qt slot. PySide cannot add one to a socket created
        # by QLocalServer. Each timer belongs to exactly one accepted socket.
        timer = self.sender()
        timer.parent().abort()

    @Slot()
    def _receive(self):
        self._read(self.sender())

    def _read(self, socket):
        if socket.bytesAvailable() > LIMIT:
            socket.abort()
            return
        if not socket.canReadLine():
            return
        socket.readyRead.disconnect(self._receive)
        try:
            request = json.loads(bytes(socket.readLine()))
            validate(request)
            self.handle(request)
            response = 'ok'
        except (ValueError, OSError, RecursionError) as error:
            response = 'Rejected command: ' + str(error).split('\n')[0]
        except Exception:
            logging.exception('Cannot apply presentation command')
            response = 'Cannot apply presentation command'
        socket.write((response + '\n').encode())
        socket.disconnectFromServer()

    def release(self):
        self.close()
        self.lock.unlock()
