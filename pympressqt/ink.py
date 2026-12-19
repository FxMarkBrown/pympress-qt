# SPDX-License-Identifier: GPL-2.0-or-later
"""Session-only vector ink and a normalized viewport shared by the two live slides."""

from dataclasses import dataclass, field
from math import ceil, hypot
import re
from typing import Optional

from PySide6.QtCore import QObject, QPointF, Property, QRectF, Qt, Signal, Slot
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtQuick import QQuickItem, QQuickPaintedItem


FULL = QRectF(0, 0, 1, 1)


def _color(value, fallback=None):
    """Accept the GTK rgb()/rgba() pen presets as well as hexadecimal Qt colors."""
    match = re.fullmatch(r'rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)', value)
    if match:
        try:
            rgb = tuple(map(int, match.groups()[:3]))
            alpha = float(match[4] or 1)
            if max(rgb) <= 255 and 0 < alpha <= 1:
                return QColor(*rgb, max(1, round(alpha * 255)))
        except ValueError:
            pass
    if QColor.isValidColorName(value) and QColor(value).alpha():
        return QColor(value)
    return _color(fallback) if fallback else QColor('#ef2929')


@dataclass
class Stroke:
    color: QColor
    width: float
    path: QPainterPath
    last: QPointF
    radii: Optional[QPointF] = None
    pressure: float = 1

    def taper(self, point, pressure):
        """Join two pen samples in paper coordinates, preserving circular nibs.

        All strips and discs wind the same way. Filling this outline once also
        keeps a translucent marker uniform at joins and self-intersections.
        """
        pressure = min(1, max(.05, pressure)) if pressure > 0 else self.pressure
        rx, ry = self.radii.x(), self.radii.y()
        delta = point - self.last
        dx, dy = delta.x() / rx, delta.y() / ry
        length = hypot(dx, dy)
        if length:
            normal = QPointF(-dy * rx / length, dx * ry / length)
            start, end = normal * self.pressure, normal * pressure
            self.path.moveTo(self.last + start)
            self.path.lineTo(self.last - start)
            self.path.lineTo(point - end)
            self.path.lineTo(point + end)
            self.path.closeSubpath()
        self.path.addEllipse(point, rx * pressure, ry * pressure)
        self.last, self.pressure = point, pressure


@dataclass
class Sheet:
    strokes: list = field(default_factory=list)
    redo: list = field(default_factory=list)

    def append(self, stroke):
        self.strokes.append(stroke)
        self.redo.clear()


class Ink(QObject):
    """Keep vectors in slide coordinates. Neither a page bitmap nor the PDF is edited."""

    changed = Signal()
    viewChanged = Signal()
    damaged = Signal(QRectF, float)

    def __init__(self, session):
        super().__init__(session)
        self.config = session.config
        self.colors = [QColor(Qt.transparent)] + [_color(*pair) for pair in self.config.pen_colors]
        self.widths = self.config.pen_widths
        self.preset = self.config.pen
        self._active = self._selecting = False
        self._view = FULL
        self.sheets = {}
        self.sheet = Sheet()
        self.stroke = None
        self.key = None

    @Property(bool, notify=changed)
    def active(self):
        return self._active

    @Property(bool, notify=changed)
    def selecting(self):
        return self._selecting

    @Property(QRectF, notify=viewChanged)
    def view(self):
        return self._view

    @Property(int, notify=changed)
    def pen(self):
        return self.preset

    @Property(int, notify=changed)
    def thickness(self):
        return self.widths[self.preset]

    @thickness.setter
    def thickness(self, value):
        self.widths[self.preset] = max(1, min(100, value))
        self.changed.emit()

    @Property('QVariantList', constant=True)
    def palette(self):
        return self.colors

    @Property(bool, notify=changed)
    def canUndo(self):
        return bool(self.sheet.strokes)

    @Property(bool, notify=changed)
    def canRedo(self):
        return bool(self.sheet.redo)

    @Property(bool, notify=changed)
    def marked(self):
        return bool(self.sheet.strokes and self.sheet.strokes[-1] is not None)

    def reset(self):
        self.sheets.clear()
        self.sheet = Sheet()
        self.key = self.stroke = None
        self.stop()
        self.restore()
        self._redraw()

    def turn(self, page, label, region):
        self.restore()
        if self.config.exit_ink and self.active:
            self.stop()
        # A change to the storage policy takes effect on the next document, never discard live ink.
        if self.key is None:
            self.mode = self.config.ink_mode
        mode = self.mode
        key = (region, {'per-label': label, 'global': None}.get(mode, page))
        if key == self.key:
            return
        had_history = self.canUndo or self.canRedo
        if had_history and mode != 'single-page':
            self.sheets[self.key] = self.sheet
        self.sheet = self.sheets.pop(key, None) or Sheet()
        self.key = key
        if had_history or self.canUndo or self.canRedo:
            self._redraw()

    def _redraw(self):
        self.changed.emit()
        self.damaged.emit(QRectF(), 0)

    @Slot()
    def stop(self):
        self.finish()
        self._active = self._selecting = False
        self.changed.emit()

    @Slot(int)
    def choose(self, number):
        if not 0 <= number < len(self.colors):
            return
        self.finish()
        self.parent().laser = False
        self._selecting = False
        self._active = True
        self.preset = number
        if number:
            self.config.pen = number
        self.changed.emit()

    @Slot()
    def selectZoom(self):
        self.finish()
        self.parent().laser = False
        self._selecting = not self._selecting
        self.changed.emit()

    @Slot()
    def restore(self):
        self.finish()
        if self._selecting:
            self._selecting = False
            self.changed.emit()
        if self._view != FULL:
            self._view = FULL
            self.viewChanged.emit()
            self.damaged.emit(QRectF(), 0)

    @Slot(float, float, float, float)
    def zoomBox(self, x0, y0, x1, y1):
        """Fit the entire selection, preserving paper aspect and clamping at the edges."""
        if not self._selecting:
            return
        self._selecting = False
        self.changed.emit()
        start, end = self._point(x0, y0), self._point(x1, y1)
        delta = end - start
        span = max(abs(delta.x()), abs(delta.y()))
        if span <= 0:
            return
        span = max(1 / 8, span)
        center = (start + end) / 2
        left = max(0, min(1 - span, center.x() - span / 2))
        top = max(0, min(1 - span, center.y() - span / 2))
        self._view = QRectF(left, top, span, span)
        self.viewChanged.emit()
        self.damaged.emit(QRectF(), 0)

    def _point(self, x, y):
        return self._view.topLeft() + QPointF(min(1, max(0, x)), min(1, max(0, y))) * self._view.width()

    @Slot(float, float, bool, float, float)
    def begin(self, x, y, erase, pressure=1, aspect=0):
        if not self.active or self.selecting or self.stroke:
            return
        index = 0 if erase else self.preset
        if not index and not self.marked:
            return
        point = self._point(x, y)
        width = self.widths[index] * self._view.width() / 900
        self.stroke = Stroke(self.colors[index], width, QPainterPath(point), point)
        if aspect > 0:
            self.stroke.radii = QPointF(max(1, 1 / aspect), max(1, aspect)) * (width / 2)
            self.stroke.path.setFillRule(Qt.WindingFill)
            self.stroke.taper(point, pressure)
        self.damaged.emit(QRectF(point, point), width)

    @Slot(float, float, float)
    def extend(self, x, y, pressure=0):
        stroke = self.stroke
        if stroke is None:
            return
        point = self._point(x, y)
        if stroke.last == point:
            return
        previous = stroke.last
        if stroke.radii is not None:
            stroke.taper(point, pressure)
            self.damaged.emit(QRectF(previous, point).normalized(), stroke.width)
            return
        start = stroke.path.currentPosition()
        stroke.path.quadTo(previous, (previous + point) / 2)
        stroke.last = point
        # Degenerate horizontal/vertical rectangles are discarded by QRectF.united().
        xs = start.x(), previous.x(), point.x()
        ys = start.y(), previous.y(), point.y()
        bounds = QRectF(QPointF(min(xs), min(ys)), QPointF(max(xs), max(ys)))
        self.damaged.emit(bounds, stroke.width)

    @Slot()
    def finish(self):
        stroke, self.stroke = self.stroke, None
        if stroke is None:
            return
        if stroke.radii is None:
            stroke.path.lineTo(stroke.last)
        self.sheet.append(stroke)
        self.changed.emit()
        self.damaged.emit(stroke.path.controlPointRect(), stroke.width)

    @Slot()
    def clear(self):
        self.finish()
        if self.marked:
            self.sheet.append(None)  # A clear is one reversible action.
            self._redraw()

    @Slot(bool)
    def step(self, redo):
        self.finish()
        source, target = self.sheet.strokes, self.sheet.redo
        if redo:
            source, target = target, source
        if source:
            target.append(source.pop())
            self._redraw()

    @Slot(QQuickItem)
    def attach(self, item):
        # The QQuickItem parent owns the layer for the lifetime of the slide.
        InkLayer(item, self)


class InkLayer(QQuickPaintedItem):
    """Transparent live layer. Invalidate only the region traversed by the brush."""

    def __init__(self, item, ink):
        super().__init__(item)
        self.ink = ink
        self.setAntialiasing(True)
        item.widthChanged.connect(self.resize)
        item.heightChanged.connect(self.resize)
        ink.damaged.connect(self.invalidate)
        self.resize()

    @Slot()
    def resize(self):
        self.setSize(self.parentItem().size())
        self.invalidate(QRectF(), 0)

    def _transform(self):
        view = self.ink.view
        return QTransform.fromScale(self.width() / view.width(), self.height() / view.height()).translate(
            -view.x(), -view.y())

    def weight(self, width):
        return max(1, width * max(self.width(), self.height()) / self.ink.view.width())

    @Slot(QRectF, float)
    def invalidate(self, bounds, width):
        self.setVisible(self.ink.marked or self.ink.stroke is not None)
        if not width:
            self.cache = None
            # Qt merges dirty rectangles until the next paint. Keep the whole
            # new surface dirty even if a pen sample arrives in the same frame.
            self.update(self.boundingRect().toAlignedRect())
            return
        margin = self.weight(width) / 2 + 2
        rect = self._transform().mapRect(bounds).adjusted(-margin, -margin, margin, margin)
        self.update(rect.toAlignedRect())

    def paint(self, painter):
        # Only the two live views keep a raster. Commit finished paths once at
        # this window's pixel scale. The in-progress path stays separate so a
        # highlighter never darkens where its successive updates overlap.
        scale = painter.deviceTransform().m11()
        strokes = self.ink.sheet.strokes
        if self.cache is not None and self.cache.devicePixelRatio() != scale:
            self.cache = None
        if self.cache is None and self.ink.marked:
            self.cache = QImage(ceil(self.width() * scale), ceil(self.height() * scale),
                                QImage.Format_ARGB32_Premultiplied)
            self.cache.setDevicePixelRatio(scale)
            self.cache.fill(Qt.transparent)
            self.committed = len(strokes)
            while self.committed and strokes[self.committed - 1] is not None:
                self.committed -= 1
        transform = self._transform()
        if self.cache is not None:
            if self.committed < len(strokes):
                with QPainter(self.cache) as base:
                    base.setRenderHint(QPainter.Antialiasing)
                    for index in range(self.committed, len(strokes)):
                        self._draw(base, transform, strokes[index])
                self.committed = len(strokes)
            painter.drawImage(0, 0, self.cache)
        if self.ink.stroke is not None:
            painter.setRenderHint(QPainter.Antialiasing)
            self._draw(painter, transform, self.ink.stroke)

    def _draw(self, painter, transform, stroke):
        path = transform.map(stroke.path)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver if stroke.color.alpha()
                                   else QPainter.CompositionMode_Clear)
        if stroke.radii is not None:
            painter.fillPath(path, stroke.color)
            return
        if stroke is self.ink.stroke:
            path.lineTo(transform.map(stroke.last))
        pen = QPen(stroke.color, self.weight(stroke.width), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        if path.isEmpty():
            painter.setPen(pen)
            painter.drawPoint(transform.map(stroke.last))
        else:
            painter.strokePath(path, pen)
