"""Walk forward through real match days in parallel: whatever is computed for a day may only use earlier days."""
from __future__ import annotations

import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone

from .data import Game, Series, Store

_STORE: Store | None = None


def is_fearless(series: Series) -> bool:
    """False if a champion was picked twice. A few cup series end in a game without the rule."""
    picked = [p.champion for g in series.games if g.valid for p in g.picks]
    return len(picked) == len(set(picked))


def match_days(store: Store, start: datetime, end: datetime | None = None) -> list[tuple[datetime, list[Game]]]:
    """(midnight UTC, games with complete drafts from Fearless series that day), oldest first."""
    fearless = {s.series_id for s in store.series.values() if is_fearless(s)}
    days: dict[datetime, list[Game]] = defaultdict(list)
    for g in store.valid_games:
        if g.complete_draft and g.series_id in fearless and g.started_at >= start and not (end and g.started_at >= end):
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
