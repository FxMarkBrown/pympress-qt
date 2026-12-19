"""Frame identity, visible demands and an LRU. No GUI dependencies."""

from collections import OrderedDict
from typing import NamedTuple

from pympressqt.pages import PdfPage


class Frame(NamedTuple):
    generation: int
    page: int
    width: int
    height: int
    crop: int = int(PdfPage.FULL)

    @property
    def cost(self):
        return 4 * self.width * self.height

    def magnified(self, zoom):
        """Bound extra resolution, including the hidden half rendered by Qt PDF."""
        if zoom <= 1:
            return self
        _, _, width, height = PdfPage(self.crop).viewport(self.width, self.height, guard=1)
        factor = min(zoom, 8192 / max(width, height), (16 * 1024**2 / (width * height)) ** 0.5)
        if factor <= 1:
            return self
        return self._replace(width=int(self.width * factor), height=int(self.height * factor))

    def covers(self, other):
        return (self.generation == other.generation and self.page == other.page and
                self.crop == other.crop and self.width >= other.width and self.height >= other.height)


class Scheduler:
    """One outstanding request per view plus a bounded, replaceable lookahead.

    The caller asks for the next frame only when the worker is free. A delivered
    view keeps its own display reference and never resubmits just because the LRU
    evicted its entry. Size and page changes replace, rather than append to, demand.
    """

    def __init__(self, budget):
        self.budget = budget
        self.cache = OrderedDict()
        self.bytes = 0
        self.peak = 0
        self.waiting = {}
        self.predictions = []

    def clear(self):
        self.cache.clear()
        self.bytes = 0
        self.waiting.clear()
        self.predictions.clear()

    def lookup(self, frame):
        if frame not in self.cache:
            frame = min((k for k in self.cache if k.covers(frame)), key=lambda k: k.cost, default=None)
        if frame is not None:
            self.cache.move_to_end(frame)
        return frame

    def request(self, view, frame, priority):
        self.waiting.pop(view, None)
        hit = self.lookup(frame)
        if hit is None:
            self.waiting[view] = (priority, frame)
        return hit

    def predict(self, frames):
        """Keep the nearest frames, leaving half the cache for live pages and history."""
        self.predictions.clear()
        remaining = self.budget // 2
        for frame in frames:
            # Charge hits too, so repeated plans cannot grow past the limit.
            remaining -= frame.cost
            if remaining < 0:
                break
            if self.lookup(frame) is None:
                self.predictions.append(frame)

    def next_frame(self):
        # Merge different resolutions of the same PDF page before dispatch.
        if not self.waiting:
            return self.predictions[0] if self.predictions else None
        _, first = min(self.waiting.values(), key=lambda item: item[0])
        largest = max((k for _, k in self.waiting.values() if k.covers(first)), key=lambda k: k.cost)
        return next((k for k in self.predictions if k.covers(largest)), largest)

    def needed(self, frame):
        return frame in self.predictions or any(frame.covers(key) for _, key in self.waiting.values())

    def reserve(self, frame):
        """Make room in LRU order. Only recycle an already evicted buffer of the same shape."""
        if frame.cost > self.budget:
            raise ValueError('Frame exceeds cache budget')
        reusable = self.cache.pop(frame, None)
        if reusable is not None:
            self.bytes -= frame.cost
        while self.bytes + frame.cost > self.budget:
            evicted, image = self.cache.popitem(last=False)
            self.bytes -= evicted.cost
            if evicted.width == frame.width and evicted.height == frame.height:
                reusable = image
        return reusable

    def complete(self, frame, image):
        """Only notify views that still need this result. Discard abandoned work."""
        views = [v for v, (_, key) in self.waiting.items() if frame.covers(key)]
        if not views and frame not in self.predictions:
            return []
        self.predictions = [key for key in self.predictions if not frame.covers(key)]
        for v in views:
            del self.waiting[v]
        if image is None:
            return views
        self.reserve(frame)
        self.cache[frame] = image
        self.bytes += frame.cost
        self.peak = max(self.bytes, self.peak)
        return views
