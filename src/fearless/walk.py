"""Walk forward through real match days in parallel: whatever is computed for a day may only use earlier days."""
from __future__ import annotations

import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone

from .data import Game, Store

_STORE: Store | None = None


def match_days(store: Store, start: datetime, end: datetime | None = None) -> list[tuple[datetime, list[Game]]]:
    """(midnight UTC, games with complete drafts that day), oldest first."""
    days: dict[datetime, list[Game]] = defaultdict(list)
    for g in store.valid_games:
        if g.complete_draft and g.started_at >= start and not (end and g.started_at >= end):
            days[datetime(g.started_at.year, g.started_at.month, g.started_at.day, tzinfo=timezone.utc)].append(g)
    return sorted(days.items())


def _load() -> None:
    global _STORE
    _STORE = Store()


def _run(job) -> list:
    fn, day, game_ids = job
    return fn(_STORE, day, [_STORE.games[i] for i in game_ids])


def map_days(fn, start: datetime, end: datetime | None = None, workers: int | None = None) -> list:
    """Call `fn(store, day, games)` for every match day and join the lists it returns, in date order."""
    jobs = [(fn, day, [g.game_id for g in games]) for day, games in match_days(Store(), start, end)]
    workers = workers or max(1, min(6, (os.cpu_count() or 2) - 2))
    with ProcessPoolExecutor(max_workers=workers, initializer=_load) as pool:
        return [row for rows in pool.map(_run, jobs, chunksize=max(1, len(jobs) // (workers * 6))) for row in rows]
