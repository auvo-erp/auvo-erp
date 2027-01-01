"""Drossel im Speicher: höchstens `limit` Ereignisse je Schlüssel im gleitenden Zeitfenster.

Die Zahl der Schlüssel ist begrenzt, damit viele verschiedene (z. B. gefälschte) Adressen den
Speicher nicht füllen; bei Überlauf fällt der am längsten nicht benutzte Schlüssel heraus. Gilt
je Prozess: bei mehreren API-Prozessen zählt jeder für sich.
"""

import time
from collections import OrderedDict, deque


class Throttle:
    def __init__(self, limit: int, window_seconds: float, max_keys: int = 10_000):
        self.limit = limit
        self.window = window_seconds
        self.max_keys = max_keys
        self._events: OrderedDict[str, deque[float]] = OrderedDict()

    def _current(self, key: str) -> deque[float] | None:
        q = self._events.get(key)
        if q is None:
            return None
        edge = time.monotonic() - self.window
        while q and q[0] <= edge:
            q.popleft()
        if not q:
            del self._events[key]
            return None
        return q

    def blocked(self, key: str) -> bool:
        q = self._current(key)
        return q is not None and len(q) >= self.limit

    def hit(self, key: str) -> None:
        q = self._current(key)
        if q is None:
            q = self._events[key] = deque()
        q.append(time.monotonic())
        self._events.move_to_end(key)
        while len(self._events) > self.max_keys:
            self._events.popitem(last=False)

    def __len__(self) -> int:
        return len(self._events)

    def clear(self) -> None:
        self._events.clear()
