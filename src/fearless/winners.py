"""Does the draft decide who wins? A reality check on what this app may and may not promise.

Every game gets a team-strength estimate (Elo from earlier games only) and a few facts about the draft: side, pick
order, how many players are on a comfort champion, and how the champions and player-champion pairs had been doing.
A logistic model then answers two questions: does knowing the draft improve predictions for a season it wasn't trained
on, and which facts go with winning once team strength is accounted for?
"""
from __future__ import annotations

from collections import Counter, defaultdict
from math import log

import numpy as np

from .data import Pick, Store
from .draft import COMFORT_GAMES

FACTS = ("blue_side", "strength", "first_pick", "comfort", "champion_form", "player_form")
K = 28  # Elo update size


def _fit(X: np.ndarray, y: np.ndarray, l2: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Logistic regression by Newton's method: coefficients and standard errors."""
    def at(w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Gradient and curvature of the log-likelihood."""
        p = 1 / (1 + np.exp(-X @ w))
        weighted = X * (p * (1 - p))[:, None]
        return X.T @ (y - p) - l2 * w, weighted.T @ X + l2 * np.eye(len(w))

    found = np.zeros(X.shape[1])
    for _ in range(50):
        gradient, curvature = at(found)
        found = found + np.linalg.solve(curvature, gradient)
    return found, np.sqrt(np.diag(np.linalg.inv(at(found)[1])))


def table(store: Store) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One row per game, blue minus red, using only earlier games. Returns facts, blue won, date."""
    elo, pair, pair_won, champ, champ_won = defaultdict(lambda: 1500.0), Counter(), Counter(), Counter(), Counter()
    X, y, when = [], [], []
    for g in store.valid_games:
        teams = (g.blue, g.red)
        fives = [[p for p in g.picks if p.team_id == t] for t in teams]
        if g.complete_draft and all(len(f) == 5 for f in fives):
            def facts(five: list[Pick]) -> np.ndarray:
                keys = [(p.player_id, p.champion) for p in five]
                return np.array([sum(pair[k] >= COMFORT_GAMES for k in keys),
                                 np.mean([(champ_won[p.champion] + 10) / (champ[p.champion] + 20) for p in five]) * 100,
                                 np.mean([(pair_won[k] + 3) / (pair[k] + 6) for k in keys]) * 100])
            X.append([1.0, (elo[g.blue] - elo[g.red]) / 100, 1.0 if g.first_side == "blue" else -1.0, *(facts(fives[0]) - facts(fives[1]))])
            y.append(float(g.winner == g.blue))
            when.append(g.started_at.date().isoformat())
        change = K * ((g.winner == g.blue) - 1 / (1 + 10 ** ((elo[g.red] - elo[g.blue]) / 400)))
        elo[g.blue] += change
        elo[g.red] -= change
        for p in g.picks:
            pair[p.player_id, p.champion] += 1
            champ[p.champion] += 1
            pair_won[p.player_id, p.champion] += bool(p.won)
            champ_won[p.champion] += bool(p.won)
    return np.array(X), np.array(y), np.array(when)


def study(store: Store, start: str = "2026-01-01") -> dict:
    X, y, when = table(store)
    test = when >= start

    def score(columns: list[int]) -> dict:
        w, _ = _fit(X[~test][:, columns], y[~test])
        p = np.clip(1 / (1 + np.exp(-X[test][:, columns] @ w)), 1e-6, 1 - 1e-6)
        return {"accuracy": round(float(((p > 0.5) == y[test]).mean()), 4),
                "log_loss": round(float(-(y[test] * np.log(p) + (1 - y[test]) * np.log(1 - p)).mean()), 4)}

    def effects(rows: np.ndarray) -> dict:
        w, se = _fit(X[rows], y[rows], 1e-6)
        return {name: {"log_odds": round(float(a), 3), "z": round(float(a / b), 1)} for name, a, b in zip(FACTS, w, se)}

    return {"games": int(test.sum()), "coin": round(log(2), 4), "strength": score([0, 1]), "strength_and_draft": score(list(range(len(FACTS)))),
            "effects": {"season": effects(test), "all_games": effects(np.ones(len(y), bool))}, "all_games": len(y)}


if __name__ == "__main__":
    from .data import get_store
    r = study(get_store())
    print(f"{r['games']} games, coin flip log-loss {r['coin']}")
    print("team strength only   ", r["strength"])
    print("strength and draft   ", r["strength_and_draft"])
    for span, e in r["effects"].items():
        print(span, "|", "  ".join(f"{k} {v['log_odds']:+.2f} (z={v['z']:+.1f})" for k, v in e.items()))
