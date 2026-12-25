"""Check the model against real drafts it had not seen.

Everything here is walk-forward: for each match day the model only knows earlier games, and the feature weights were
trained on the second half of 2025. The answers are written to results.json, or to results_public.json when the matches
come from the public record. The app shows them on its Proof page:

1. Draft actions. For every real pick and ban, where did the champion they chose land in the model's ranking?
   Two simple guesses to compare with: the most popular champions of the last weeks that are still available
   (`popular`), and the same without those whose usual role is filled (`popular_open`).
2. Series plans. Simulate each real series before it starts: when we say a player will be off their comfort
   champions in game 4 with 40% probability, does that happen about 40% of the time?
3. The idea behind the plan. In real series, are players off comfort more often once more of their pool is gone?
   Compared with their own average, so that players who simply have a small pool don't create the effect.
4. Winning. Does the draft say anything about who wins (see winners.py)?

Run:  uv run fearless-backtest  [--start 2026-01-01]
"""
from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

from . import draft as dm
from .config import DEMO, ROLES, shipped
from .planner import RUNS
from .simulate import comfort_left, off_comfort, simulate
from .train import fit_temperature
from .data import get_store, other
from .walk import map_days
from .winners import study


WHO = ("model", "popular", "popular_open")
WORLDS = datetime(2026, 10, 14, tzinfo=timezone.utc)  # it began the day after, and nothing is fitted to it, see evidence.py


# ---- 1. draft actions ----------------------------------------------------------------------------
def day_actions(store, day: datetime, games: list) -> list[dict]:
    model = dm.DraftModel(store, as_of=day)
    popular, usual_role = np.argsort(-model.presence, kind="stable"), model.role_dist.argmax(0)
    rows = []
    for g in games:
        locks, bans = dm.fearless_locks_before(store, g), dm.bans_before(store, g)
        for step, d in enumerate(g.draft):
            state = dm.state_from_game(g, step, locks, bans)
            action, names, X = model.features(state)
            if d.champion in names:
                y = names.index(d.champion)
                z = X @ np.array([model.weights[action][k] for k in
                                  (dm.PICK_FEATURES if action == "pick" else dm.BAN_FEATURES)])
                rank = int((z > z[y]).sum()) + 1
            else:
                y, z, rank = None, None, 999  # never seen on stage before: a miss
            blocked, side = state.unavailable(), state.next_turn()[1]
            # Whoever would play it: the team that picks, or the team it's banned against.
            open_ = dm.OPEN_ROLES[model._open(state, side if action == "pick" else other(side))]
            free = [i for i in popular if model.champions[i] not in blocked]
            guesses = {"popular": free, "popular_open": [i for i in free if open_[usual_role[i]]]}
            places = {k: next((n for n, i in enumerate(guess, 1) if model.champions[i] == d.champion), 999) for k, guess in guesses.items()}
            rows.append({"day": day, "league": g.league, "game": g.number, "stage": state.stage, "first": g.first_side, "action": action,
                         "model": rank, **places, "z": None if z is None else z.astype(np.float32), "y": y})
    return rows


def rates(rows: list[dict], key: str) -> dict:
    n = len(rows) or 1
    return {"n": len(rows), **{f"top{k}": round(sum(r[key] <= k for r in rows) / n, 4) for k in (1, 3, 5, 10)}}


def by(rows: list[dict], key) -> dict:
    groups = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    return {k: {a: {who: rates([r for r in v if r["action"] == a], who) for who in WHO} for a in ("pick", "ban")}
            for k, v in sorted(groups.items())}


def reliability(pairs: np.ndarray, edges: tuple[float, ...]) -> list[dict]:
    """How often things happened, grouped by the probability we gave them. pairs: (probability, happened)."""
    out = []
    for lo, hi in zip(edges, edges[1:]):
        m = (pairs[:, 0] >= lo) & (pairs[:, 0] < hi)
        if m.sum() >= 30:
            out.append({"from": lo, "to": hi, "said": round(float(pairs[m, 0].mean()), 3),
                        "happened": round(float(pairs[m, 1].mean()), 3), "n": int(m.sum())})
    return out


def heats(rows: list[dict]) -> dict[str, list[float]]:
    """The factors for the percentages of picks and bans: for the first game of a series, the second and all later ones."""
    return {a: [fit_temperature([(r["z"], r["y"]) for r in rows if (r["action"], r["stage"]) == (a, stage) and r["z"] is not None])
                for stage in range(3)] for a in ("pick", "ban")}


def top5_pairs(rows: list[dict], heat: dict[str, list[float]]) -> np.ndarray:
    pairs = []
    for r in rows:
        if r["z"] is not None:
            p = np.exp((r["z"] - r["z"].max()) / heat[r["action"]][r["stage"]])
            p /= p.sum()
            pairs += [(p[i], i == r["y"]) for i in np.argsort(-p)[:5]]
    return np.array(pairs, float).reshape(-1, 2)


# ---- 2. series plans -----------------------------------------------------------------------------
def day_series(store, day: datetime, games: list) -> list[dict]:
    rows, model = [], None
    for series_id in dict.fromkeys(g.series_id for g in games):
        series = [g for g in store.series[series_id].games if g.valid]  # all of them, also when a team missed a ban
        first = series[0]
        if first.started_at.date() != day.date() or len(series) < 2:
            continue
        model = model or dm.DraftModel(store, as_of=day)
        teams = (first.blue, first.red)
        lineups = {t: {p.role: p.player_id for p in first.picks if p.team_id == t and p.role} for t in teams}
        if any(len(lu) < 5 for lu in lineups.values()):
            continue
        m = model.with_rosters(lineups)
        sim = simulate(m, *teams, games=series[-1].number, runs=RUNS, seed=int(series_id) % 2 ** 31)
        for g in series:
            i, gone = g.number - 1, dm.fearless_locks_before(store, g)
            for t, team in enumerate(teams):
                comfort, view = m.comfort(team), m.view(team)
                off = off_comfort(m, team, sim.played[t]).mean(1)[i]
                left = comfort_left(m, team, sim.locked).mean(1)[i]
                open_now = np.array([c not in gone for c in m.champions])
                for r, role in enumerate(ROLES):
                    champ = next((p.champion for p in g.picks if p.team_id == team and p.role == role), None)
                    if champ is None or not view.known[r]:
                        continue
                    c, usual = m.cidx.get(champ), view.share[r] * comfort[r]
                    rows.append({"series": series_id, "game": g.number, "player": lineups[team][role], "said": float(off[r]),
                                 "happened": c is None or not comfort[r, c], "left_said": float(left[r]),
                                 "left": int((comfort[r] & open_now).sum()),
                                 "gone": float((usual * ~open_now).sum() / max(usual.sum(), 1e-9))})
    return rows


def series_summary(rows: list[dict]) -> dict:
    said = np.array([r["said"] for r in rows])
    happened = np.array([r["happened"] for r in rows], float)
    game = np.array([r["game"] for r in rows])
    by_game = [{"game": int(g), "n": int((game == g).sum()), "said": round(float(said[game == g].mean()), 3),
                "happened": round(float(happened[game == g].mean()), 3)} for g in np.unique(game)]
    average = np.array([next(b["happened"] for b in by_game if b["game"] == g) for g in game])
    left_error = np.array([abs(r["left_said"] - r["left"]) for r in rows if r["game"] > 1])
    order = np.argsort(said)
    thirds = np.array_split(order, 3)
    return {"series": len({r["series"] for r in rows}), "player_games": len(rows),
            "by_game": by_game, "reliability": reliability(np.column_stack([said, happened]),
                                                           (0, .1, .2, .3, .4, .5, .6, 1.01)),
            "brier": round(float(((said - happened) ** 2).mean()), 4),
            "brier_average": round(float(((average - happened) ** 2).mean()), 4),
            "low_third": round(float(happened[thirds[0]].mean()), 3), "high_third": round(float(happened[thirds[2]].mean()), 3),
            "left_mean_error": round(float(left_error.mean()), 2)}


def drain_summary(rows: list[dict]) -> dict:
    """Off-comfort rate by how much of a player's usual pool was already gone, each player against their own average."""
    gone = np.array([r["gone"] for r in rows])
    off = np.array([r["happened"] for r in rows], float)
    who = np.array([r["player"] for r in rows])
    dx = gone.copy()
    dy = off.copy()
    for p in np.unique(who):
        mine = who == p
        dx[mine] -= gone[mine].mean()
        dy[mine] -= off[mine].mean()
    slope = float((dx * dy).sum() / (dx ** 2).sum())
    miss = dy - slope * dx
    error = float(np.sqrt((dx ** 2 * miss ** 2).sum()) / (dx ** 2).sum())
    bins = []
    for lo, hi in ((0, .15), (.15, .3), (.3, .45), (.45, .6), (.6, 1.01)):
        m = (gone >= lo) & (gone < hi)
        bins.append({"from": lo, "to": min(hi, 1), "n": int(m.sum()), "raw": round(float(off[m].mean()), 3),
                     "adjusted": round(float(off.mean() + dy[m].mean()), 3)})
    return {"player_games": len(rows), "players": len(np.unique(who)), "bins": bins, "slope": round(slope, 3), "z": round(slope / error, 1)}


# ---- run ----------------------------------------------------------------------------------------
def run(since: str = "2026-01-01") -> dict:
    start, t0 = datetime.fromisoformat(since).replace(tzinfo=timezone.utc), time.time()
    rows = map_days(day_actions, start)
    print(f"{len(rows)} draft actions ({time.time() - t0:.0f}s)", flush=True)

    # Percentages: fit the factors on the first half of the season and check them on the second half.
    days = sorted({r["day"] for r in rows})
    early = [r for r in rows if r["day"] < days[len(days) // 2]]
    late = [r for r in rows if r["day"] >= days[len(days) // 2]]
    season = [r for r in rows if r["day"] < WORLDS] or rows
    first_half, factor = heats(early), heats(season)

    def shown(rs, heat):
        return reliability(top5_pairs(rs, heat), (.02, .05, .1, .15, .2, .3, .4, 1.01))

    player_games = map_days(day_series, start)
    series, drain = series_summary(player_games), drain_summary(player_games)
    print(f"{series['series']} series simulated ({time.time() - t0:.0f}s)")
    n_games = len(rows) // 20
    return {
        "start": days[0].date().isoformat(), "end": days[-1].date().isoformat(), "games": n_games,
        "red_first_games": sum(r["first"] == "red" for r in rows) // 20,
        "actions": by(rows, lambda r: "all")["all"],
        "by_league": by(rows, lambda r: r["league"]), "by_first": by(rows, lambda r: r["first"]),
        "by_month": by(rows, lambda r: r["day"].strftime("%Y-%m")),
        "by_game_number": by(rows, lambda r: str(r["game"]) if r["game"] < 3 else "3+"),
        "percentages": {"raw": shown(late, {"pick": [1.0] * 3, "ban": [1.0] * 3}), "corrected": shown(late, first_half),
                        "by_game_number": {a: {name: shown([r for r in late if (r["action"], r["stage"]) == (a, stage)], first_half)
                                               for stage, name in enumerate(("1", "2", "3+"))} for a in ("pick", "ban")},
                        "factor_first_half": first_half, "factor": factor, "factor_until": max(r["day"] for r in season).date().isoformat()},
        "series": series, "drain": drain, "winners": study(get_store(), since),
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Walk-forward check of the draft model and the series planner")
    ap.add_argument("--start", default="2026-01-01")
    args = ap.parse_args()
    out = run(args.start)
    series, drain, shown = out["series"], out["drain"], out["percentages"]
    for a in ("pick", "ban"):
        for who in WHO:
            r = out["actions"][a][who]
            print(f"{a:<5}{who:<13} n={r['n']:<6}" + " ".join(f"top{k}={r[f'top{k}']:.1%}" for k in (1, 3, 5, 10)))
    for number, r in out["by_game_number"].items():
        print(f"game {number:<3}", *(f"{a}s n={r[a]['model']['n']} top5={r[a]['model']['top5']:.1%} "
                                     f"(popular {r[a]['popular_open']['top5']:.1%})" for a in r))
    print("percentages, second half: raw", [(b["said"], b["happened"]) for b in shown["raw"]])
    print("                    corrected", [(b["said"], b["happened"]) for b in shown["corrected"]], shown["factor_first_half"], shown["factor"])
    for a, games in shown["by_game_number"].items():
        print(*(f"  {a}s in game {n}: {[(b['said'], b['happened'], b['n']) for b in bins]}" for n, bins in games.items()), sep="\n")
    print("series plans:", {k: v for k, v in series.items() if k not in ("by_game", "reliability")})
    print("  by game  ", [(b["game"], b["said"], b["happened"], b["n"]) for b in series["by_game"]])
    print("  said/got ", [(b["said"], b["happened"], b["n"]) for b in series["reliability"]])
    print("pool gone -> off comfort", [(f"{b['from']:.0%}+", b["raw"], b["adjusted"], b["n"]) for b in drain["bins"]], "slope", drain["slope"], "z", drain["z"])
    print("winners:", {k: out["winners"][k] for k in ("strength", "strength_and_draft")})
    if DEMO:
        print("These matches are made up, so the published results and the model stay as they are.")
        return
    path = shipped("results")
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    weights = dm.load_weights()
    weights["temperature"] = shown["factor"]
    dm.WEIGHTS_PATH.write_text(json.dumps(weights, indent=2) + "\n")
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
