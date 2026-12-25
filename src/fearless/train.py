"""Learn the draft model's feature weights from past drafts.

Training examples are built walk-forward: for each day in the training window, statistics come only from games
*before* that day, and every real draft action of the day becomes one example ("of the champions still available,
which one did they choose?"). The model is a conditional logit, so the loss is convex and Newton's method finds the
single best set of weights in a few seconds.

The matches start in January 2025 and the window in July: with only a few weeks of history the habits of players look
less telling than they are, and their weight would come out too low.

Run:  uv run fearless-train  [--start 2025-07-01 --end 2026-01-01]
Writes src/fearless/weights.json, or weights_public.json when the matches come from the public record. Each source has
its own weights: a few coefficients, with no match data in them.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone

import numpy as np

from . import draft as dm
from .walk import map_days

Example = tuple[np.ndarray, int]  # (features of every available champion, index of the one they chose)


def day_examples(store, day: datetime, games: list) -> list[tuple[str, np.ndarray, int]]:
    model = dm.DraftModel(store, as_of=day, weights={"pick": {}, "ban": {}})  # a new source has none to load yet
    out = []
    for g in games:
        locks, bans = dm.fearless_locks_before(store, g), dm.bans_before(store, g)
        for step, d in enumerate(g.draft):
            action, names, X = model.features(dm.state_from_game(g, step, locks, bans))
            if d.champion in names:
                out.append((action, X.astype(np.float32), names.index(d.champion)))
    return out


def collect(start: datetime, end: datetime) -> dict[str, list[Example]]:
    rows = map_days(day_examples, start, end)
    return {a: [(X, y) for action, X, y in rows if action == a] for a in ("pick", "ban")}


def fit(examples: list[Example], l2: float = 1e-3, max_iter: int = 50) -> np.ndarray:
    """Minimise mean negative log-likelihood + l2/2 |w|^2 by Newton's method with step halving."""
    X = np.concatenate([x for x, _ in examples]).astype(np.float64)
    sizes = np.array([len(x) for x, _ in examples])
    start = np.r_[0, np.cumsum(sizes)[:-1]]
    group = np.repeat(np.arange(len(examples)), sizes)
    chosen = start + np.array([y for _, y in examples])
    n = len(examples)

    def loss(w: np.ndarray) -> tuple[float, np.ndarray]:
        z = X @ w
        top = np.maximum.reduceat(z, start)
        e = np.exp(z - top[group])
        total = np.add.reduceat(e, start)
        return float((np.log(total) + top - z[chosen]).mean() + l2 / 2 * w @ w), e / total[group]

    w = np.zeros(X.shape[1])
    value, p = loss(w)
    for _ in range(max_iter):
        PX = X * p[:, None]
        mean = np.add.reduceat(PX, start, axis=0)
        grad = (PX.sum(0) - X[chosen].sum(0)) / n + l2 * w
        hess = (X.T @ PX - mean.T @ mean) / n + l2 * np.eye(len(w))
        step = np.linalg.solve(hess, grad)
        size = 1.0
        while size > 1e-6:
            trial, trial_p = loss(w - size * step)
            if trial <= value - 1e-4 * size * grad @ step:
                break
            size /= 2
        else:
            break
        converged = value - trial < 1e-9
        w, value, p = w - size * step, trial, trial_p
        if converged:
            break
    return w


def fit_temperature(scores: list[tuple[np.ndarray, int]]) -> float:
    """The factor that makes stated percentages match how often they come true. Never changes the ranking."""
    def nll(t: float) -> float:
        total = 0.0
        for z, y in scores:
            softer = (z - z.max()) / t
            total += np.log(np.exp(softer).sum()) - softer[y]
        return total
    grid = np.arange(0.8, 1.61, 0.05)
    return round(float(grid[int(np.argmin([nll(t) for t in grid]))]), 2) if scores else 1.0


def main() -> None:
    ap = argparse.ArgumentParser(description="Train draft-model weights")
    ap.add_argument("--start", default="2025-07-01")
    ap.add_argument("--end", default="2026-01-01")
    args = ap.parse_args()
    start, end = (datetime.fromisoformat(x).replace(tzinfo=timezone.utc) for x in (args.start, args.end))
    t0 = time.time()
    ex = collect(start, end)
    print(f"{ {k: len(v) for k, v in ex.items()} } examples in {time.time() - t0:.0f}s")
    out: dict = {"trained_on": {"start": args.start, "end": args.end, "examples": {k: len(v) for k, v in ex.items()}}}
    for action, names in (("pick", dm.PICK_FEATURES), ("ban", dm.BAN_FEATURES)):
        out[action] = {k: round(float(x), 4) for k, x in zip(names, fit(ex[action]))}
        print(action, out[action])
    old = json.loads(dm.WEIGHTS_PATH.read_text()) if dm.WEIGHTS_PATH.exists() else {}
    if "temperature" in old:
        out["temperature"] = old["temperature"]  # fitted by the backtest
    dm.WEIGHTS_PATH.write_text(json.dumps(out, indent=2) + "\n")
    print(f"Wrote {dm.WEIGHTS_PATH} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
