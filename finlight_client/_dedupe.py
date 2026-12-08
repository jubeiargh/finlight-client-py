"""The per-stream cache of delivered ``eventId`` values (contract.md 3.3)."""

from __future__ import annotations

#: Largest number of event ids a stream remembers. Older ids are forgotten first.
DEDUPE_CACHE_SIZE = 10_000


class EventIdCache:
    """Remembers the last ``capacity`` event ids of one stream (first in, first out).

    A hit does not refresh the position of an id. ``capacity`` 0 turns dedupe off:
    nothing is remembered and every frame is delivered.
    """

    def __init__(self, capacity: int = DEDUPE_CACHE_SIZE) -> None:
        self._capacity = max(0, min(capacity, DEDUPE_CACHE_SIZE))
        self._ids: dict[str, None] = {}

    def add(self, event_id: str) -> bool:
        """Remember ``event_id``. Returns False when it was already known (a duplicate)."""
        if self._capacity == 0:
            return True
        if event_id in self._ids:
            return False
        self._ids[event_id] = None
        if len(self._ids) > self._capacity:
            del self._ids[next(iter(self._ids))]
        return True

    def __contains__(self, event_id: object) -> bool:
        return event_id in self._ids

    def __len__(self) -> int:
        return len(self._ids)

    def clear(self) -> None:
        self._ids.clear()
