# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt display routing and window placement. Only an explicit user action may start projection."""

import re

from PySide6.QtCore import QObject, Property, QRect, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication, QWindow


AUTO, LAST = 0, -1


def _work_area(screen, window):
    """Keep the frame and title bar reachable, even before the native window is created."""
    margins = window.frameMargins()
    return screen.availableGeometry().adjusted(max(8, margins.left()), max(32, margins.top()),
                                               -max(8, margins.right()), -max(8, margins.bottom()))


def placement(rect, area):
    """Store logical client size and a fraction of the space available for moving it."""
    def fraction(offset, span):
        return min(1., max(0., offset / span)) if span > 0 else .5

    return (rect.width(), rect.height(), fraction(rect.x() - area.x(), area.width() - rect.width()),
            fraction(rect.y() - area.y(), area.height() - rect.height()))


def restore(saved, area, minimum):
    """Fit the saved window to one work area. Do not scale virtual desktop origins by DPR."""
    width, height, x, y = saved
    scale = min(1., area.width() / width, area.height() / height)
    width = max(1, minimum.width(), round(width * scale))
    height = max(1, minimum.height(), round(height * scale))
    return QRect(area.x() + round(max(0, area.width() - width) * x),
                 area.y() + round(max(0, area.height() - height) * y), width, height)


def automatic(screens, presenter):
    """Do not guess between multiple projectors, mirrored outputs or unknown desktops."""
    if presenter not in screens or any(not s.geometry().isValid() for s in screens.values()):
        return AUTO
    if len(screens) == 1:
        return presenter
    if len(screens) == 2:
        other = next(key for key in screens if key != presenter)
        if not screens[other].geometry().intersects(screens[presenter].geometry()):
            return other
    return AUTO


class Displays(QObject):
    """Keep live screen handles in Python; QML only sees session-local, never reused IDs."""

    changed = Signal()
    topologyChanged = Signal()
    interrupted = Signal()

    def __init__(self, parent, config):
        super().__init__(parent)
        self.config = config
        self._screens = {}
        self._serial = 0
        self._choice = AUTO
        self._last = self._active = self._desk = AUTO
        self._positions = {}
        self._lost = False
        # Keep the old endpoints until the platform has finished a window migration.
        self._moving = set()
        self._refit_pending = False
        self._settle = QTimer(self, singleShot=True, interval=120)
        self._settle.timeout.connect(self._refit)

    def attach(self, presenter, audience):
        self.presenter, self.audience = presenter, audience
        app = QGuiApplication.instance()
        for screen in app.screens():
            self._add(screen)
        self._default_position = (audience.width(), audience.height(), .5, .5)
        app.screenAdded.connect(self._add)
        app.screenRemoved.connect(self._remove)
        presenter.screenChanged.connect(self._desk_changed)
        audience.screenChanged.connect(self._output_changed)
        audience.visibleChanged.connect(self._visibility)
        if self.config.window_placement and presenter.screen():
            self._place(presenter, presenter.screen(), self.config.window_placement)
        presenter.setVisible(True)

    def _identify(self, screen):
        return next((key for key, value in self._screens.items() if value == screen), AUTO)

    def _add(self, screen):
        if self._identify(screen):
            return
        self._serial += 1
        self._screens[self._serial] = screen
        self._desk = self._identify(self.presenter.screen())
        screen.availableGeometryChanged.connect(self._geometry_changed)
        screen.geometryChanged.connect(self._geometry_changed)
        screen.logicalDotsPerInchChanged.connect(self._geometry_changed)
        self.topologyChanged.emit()
        self.changed.emit()

    def _remove(self, screen):
        key = self._identify(screen)
        if not key:
            return
        screen.availableGeometryChanged.disconnect(self._geometry_changed)
        screen.geometryChanged.disconnect(self._geometry_changed)
        screen.logicalDotsPerInchChanged.disconnect(self._geometry_changed)
        del self._screens[key]
        # Some platforms move a window before announcing the removal, others after.
        if self._active and (key in (self._active, self._desk) or key in self._moving):
            self._interrupt(protect_notes=key == self._desk and self._desk != self._active)
        self._positions.pop(key, None)
        self._desk = self._identify(self.presenter.screen())
        self._geometry_changed()
        self.changed.emit()

    def _interrupt(self, protect_notes=False):
        self._lost = True
        self._active = AUTO  # Do not remember a position assigned by the window manager.
        if protect_notes:
            self.presenter.showMinimized()
        if self.audience.isVisible():
            self.audience.hide()
        else:
            self.changed.emit()
        self.interrupted.emit()

    def _check_move(self, desk, output):
        if not self._active:
            return
        # Never silently collapse a two-screen presentation onto a single display.
        separate = self._desk != self._active
        live = QGuiApplication.screens()
        desk_lost = self._screens.get(self._desk) not in live
        if (not desk or not output or desk_lost or self._screens.get(self._active) not in live
                or (separate and desk == output)):
            self._interrupt(protect_notes=separate and (desk_lost or desk != self._desk))
            return
        self._moving.update((self._desk, self._active))
        self._settle.start()

    def _desk_changed(self, screen):
        key = self._identify(screen)
        self._check_move(key, self._active)
        self._desk = key
        self.topologyChanged.emit()
        self.changed.emit()

    def _output_changed(self, screen):
        key = self._identify(screen)
        self._check_move(self._desk, key)
        if self._active:
            self._active = self._last = key

    def _geometry_changed(self):
        self.topologyChanged.emit()
        # Protect the presentation immediately; defer only the work-area adjustment.
        if self._active and self._active != self._desk:
            desk, output = self._screens.get(self._desk), self._screens.get(self._active)
            if not desk or not output or desk.geometry().intersects(output.geometry()):
                self._interrupt(protect_notes=True)
        self._refit_pending = True
        self._settle.start()

    def _refit(self):
        self._moving.clear()
        if not self._refit_pending:  # Do not snap a window back during a normal drag.
            return
        self._refit_pending = False
        self.changed.emit()
        for window in (self.presenter, self.audience):
            screen = window.screen()
            if self._identify(screen) and window.visibility() == QWindow.Windowed:
                area = _work_area(screen, window)
                if area.isValid() and not screen.availableGeometry().contains(window.frameGeometry()):
                    self._place(window, screen, placement(window.geometry(), area))

    def _visibility(self, visible):
        if visible:
            return
        if self._active in self._screens and self.audience.windowState() == Qt.WindowNoState:
            self._remember_output()
        self._active = AUTO
        self._moving.clear()
        self.changed.emit()

    def _remember_output(self):
        screen = self._screens.get(self._active)
        rect = self.audience.geometry()
        if not screen or not rect.isValid():
            return
        area = _work_area(screen, self.audience)
        if self._active in self._positions:
            previous = restore(self._positions[self._active], area, self.audience.minimumSize())
            # Do not feed native rounding back into the saved position on every screen switch.
            if rect.size() == previous.size() and (rect.topLeft() - previous.topLeft()).manhattanLength() <= 1:
                return
        self._positions[self._active] = placement(rect, area)

    @Slot()
    def rememberPresenter(self):
        window = self.presenter
        if window.screen() and window.visibility() == QWindow.Windowed:
            self.config.window_placement = placement(window.geometry(), _work_area(window.screen(), window))

    @Property('QVariantList', notify=changed)
    def screens(self):
        result = []
        for index, (key, screen) in enumerate(self._screens.items(), 1):
            name = screen.name()
            device = re.fullmatch(r'\\\\\.\\DISPLAY(\d+)', name, re.IGNORECASE)
            number = device[1] if device else str(index)
            name = self.tr('Display %1').replace('%1', number)
            model = screen.model() or ('' if device else screen.name())
            if key == self._desk:
                name = self.tr('%1 (presenter)').replace('%1', name)
            if model:
                name += '  ·  ' + model
            result.append(dict(key=key, label=name))
        return result

    @Property(int, notify=changed)
    def choice(self):
        return self._choice

    @choice.setter
    def choice(self, value):
        if value in (AUTO, LAST) or value in self._screens:
            self._choice = value
            self._lost = False
            self.changed.emit()

    @Property(int, notify=changed)
    def target(self):
        if self._lost:
            return AUTO
        if self._choice == AUTO:
            return automatic(self._screens, self._desk)
        key = (self._last or self._desk) if self._choice == LAST else self._choice
        return key if key in self._screens else AUTO

    @staticmethod
    def _place(window, screen, saved):
        if window.screen() != screen:
            window.setScreen(screen)
        rect = restore(saved, _work_area(screen, window), window.minimumSize())
        # Writing back a rounded logical position can shift a native window at fractional DPI.
        if window.geometry() != rect:
            window.setGeometry(rect)

    @Slot(int, bool)
    def project(self, key, fullscreen):
        screen = self._screens.get(key)
        if (screen is None or self.audience.isVisible() or screen not in QGuiApplication.screens()
                or not _work_area(screen, self.audience).isValid()):
            return
        window = self.audience
        if window.windowState() != Qt.WindowNoState:
            window.setWindowState(Qt.WindowNoState)
        saved = self._positions.get(key, self._default_position)
        self._place(window, screen, saved)
        # Create while hidden: establish the first full-screen restore rectangle and
        # verify the native window manager did not substitute another screen.
        window.create()
        if window.screen() != screen or self._screens.get(key) != screen:
            self._interrupt()
            return
        if key != self.target:
            self.choice = key
        self._active = self._last = key
        if fullscreen:
            self._remember_output()
            window.showFullScreen()
        else:
            window.setVisible(True)

    @Slot()
    def toggleFull(self):
        window = self.audience
        screen = self._screens.get(self._active)
        if not window.isVisible() or screen is None:
            return
        if window.visibility() == QWindow.FullScreen:
            window.showNormal()
        else:
            if window.visibility() == QWindow.Windowed:
                self._remember_output()
            window.showFullScreen()
