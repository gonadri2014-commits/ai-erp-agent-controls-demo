"""A controllable clock, so the demo can jump 30 days ahead."""

from __future__ import annotations

from datetime import datetime, timedelta


class SimClock:
    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, days: int) -> None:
        self._now += timedelta(days=days)
