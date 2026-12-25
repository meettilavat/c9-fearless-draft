"""Evidence from real series: is it really the other team's picks that push a player off comfort? And what isn't true?

The planner rests on one claim: take a player's champions and they end up on ones they haven't played on stage. Players
use up their own pools too, so here we look at the champions the other team took from them, in series since March 2025.

It was measured on the licensed GRID data first. The public record then has leagues and dates which that data doesn't, so
the same questions get a second answer from matches nobody had looked at. The two are never put together: each run reads
one source and writes its own file.

1. Taken. How much more often is a player off comfort once the opponent has taken their champions? Every player is
   compared with their own average, with the game number, the size of their pool and what their own team had used held
   constant. Next to it stands what the app says for the same games, knowing only which champions were gone. Plain counts
   say the same, among players who know about equally many champions.
2. Bans. The same for bans aimed at them in that game, next to whole simulated series.
3. Placebos. Things that shouldn't matter if the lost champions are the cause.
4. Habit. Do teams already go after one player? Compared with simulated drafts in which nobody does.
5. Calls. The player the plan would have named before every best of 3 and 5: were they off comfort as often as it said?
   Worlds 2026 stands on its own. The model was made from data that ended before it began, and never saw it.
6. Plan. What does a plan do in simulated series, and which part of it does the work? See `parts.py`.
7. What we looked for and didn't find: fewer wins with players off comfort, more wins for the fuller pools, less gold in
   lane, early habits on the map. Gold and positions aren't in the index, so that part reads the first minutes of every
   feed. Only GRID has those.

Everything is walk-forward: pools and forecasts only know earlier days. The answers go to evidence.json or
evidence_public.json, which hold aggregates and no match data, and the app shows both on its Proof page.

Run:  uv run fearless-evidence      (a few minutes. FEARLESS_SOURCE says which matches)
"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from compression import zstd

from . import draft as dm
from . import parts, rosters
from .config import DATA_DIR, DEMO, ROLES, SOURCE, shipped
from .data import Game, Series, Store, get_store
from .index import read_csv
from .meetings import best_of, look_back, played, summary
from .planner import RUNS
from .simulate import off_comfort, simulate
from .walk import map_days
from .winners import K, _fit

SINCE = datetime(2025, 3, 1, tzinfo=timezone.utc)  # as in train.py, the first two months only fill the pools
MIN_POOL = 3        # with one or two comfort champions, losing one says little
POOLS = (MIN_POOL, 6, 9, 11, 14)  # where each group of players begins who know about equally many champions, for plain counts
SERIES_RUNS = 20 if SOURCE == "public" else 60  # simulated series per real one. With more real ones, fewer will do
GAME_RUNS = 200     # simulated drafts per real game, starting from the champions really gone
PLAN_RUNS = 150     # simulated series per option of a plan. With fewer, luck picks the target and its forecast comes out low
WORKERS = 3
Table = dict[str, np.ndarray]


# ---- which series count ------------------------------------------------------------------------------
# Decided from names, dates and rules alone, before we saw any result from the public record.
REGIONS = {"LPL": "China", "LCK": "Korea", "KeSPA Cup": "Korea", "LCP": "Pacific", "LEC": "Europe", "LCS": "Americas",
           "LTA": "Americas", "LTA North": "Americas", "LTA South": "Americas", "LTA Cross-Conference": "Americas",
           "CBLOL": "Americas", "First Stand": "International", "MSI": "International", "EWC": "International", "Worlds": "International"}
# What the licensed data covers. It has only a few series of the LCS summer of 2026, but then all of it stays out.
GRID_HAS = (("LCK", "2025-01-15", "2025-09-28"), ("LEC", "2025-01-18", "2025-09-28"), ("LEC", "2026-01-17", "2026-06-07"),
            ("LTA", "2025-01-25", "2025-09-28"), ("LCS", "2026-01-24", "2026-10-12"))


def region(s: Series) -> str:
    """Where a series counts: a part of the world, "shared" if the licensed data has it too, "aside" if it can't tell us anything.

    Aside is the Demacia Cup, where all champions came back for the deciding game, and what isn't club teams on a stage, which
    is where comfort is counted: the national teams of the Nations Cup and the online qualifiers for the Esports World Cup.
    """
    if SOURCE != "public":
        return REGIONS.get(s.league, s.league)
    day = s.scheduled.date().isoformat()
    if any(s.league.startswith(league) and first <= day <= last for league, first, last in GRID_HAS):
        return "shared"
    return "aside" if "Qualifier" in s.event else REGIONS.get(s.league, "aside")


def at_worlds(s: Series) -> bool:
    return s.league == "Worlds" and s.scheduled.year == 2026


# ---- one row per player and game ------------------------------------------------------------------
def one_day(store: Store, day: datetime, games: list[Game]) -> list[tuple[list[dict], list[dict]]]:
    """(rows for every player and game, look backs at the plan for both teams) for each series that started this day."""
    started = [s for s in (store.series[i] for i in dict.fromkeys(g.series_id for g in games)) if played(s)[0].started_at >= day]
    several = [s for s in started if len(played(s)) > 1]
    model = dm.DraftModel(store, as_of=day) if several else None
    out = []
    for s in several:
        teams, place = (played(s)[0].blue, played(s)[0].red), region(s)
        sides = (teams, teams[::-1]) if best_of(s) > 1 and place not in ("shared", "aside") else ()
        looks = [look_back(model, s, us, them, RUNS if at_worlds(s) else PLAN_RUNS) for us, them in sides]
        out.append(([{**row, "region": place} for row in series_rows(store, model, played(s), teams, day)], looks))
    return out


def series_rows(store: Store, model: dm.DraftModel, series: list[Game], teams: tuple[str, str], day: datetime) -> list[dict]:
    """For every player, game by game: what was gone, what they played, what we said."""
    lineups = {t: {p.role: p.player_id for p in series[0].picks if p.team_id == t and p.role} for t in teams}
    m = model.with_rosters(lineups)
    sim = simulate(m, *teams, games=len(series), runs=SERIES_RUNS, seed=int(series[0].series_id) % 2 ** 31)
    said, gone = [], set()
    for g in series:
        order = "us" if g.first_side == g.side_of(teams[0]) else "them"
        one = simulate(m, *teams, games=1, runs=GAME_RUNS, seed=g.number, gone=gone, first=order)
        said.append([off_comfort(m, t, one.played[i])[0].mean(0) for i, t in enumerate(teams)])
        gone |= {p.champion for p in g.picks}
    rows = []
    for t, team in enumerate(teams):
        before = _last_series(store, teams[1 - t], day, team)
        for r in range(5):
            rows += _player(m, series, teams, t, r, lineups[team][ROLES[r]], sim, said, before)
    return rows


def _last_series(store: Store, team: str, day: datetime, not_against: str) -> list[Game]:
    """The team's latest series before this day against somebody else."""
    past = [g for g in store.games_by_team[team] if g.started_at < day and g.opponent(team) != not_against]
    return [g for g in past if g.series_id == past[-1].series_id]


def _player(m: dm.DraftModel, series: list[Game], teams: tuple[str, str], t: int, r: int, player: str, sim, said: list,
            before: list[Game]) -> list[dict]:
    team, foe, role = teams[t], teams[1 - t], ROLES[r]
    comfort = m.comfort(team)[r]
    usual = m.view(team).share[r] * comfort  # how much of their pool each comfort champion makes up lately
    if comfort.sum() < MIN_POOL:
        return []
    usual = usual / usual.sum()

    def share(names: set[str]) -> float:
        return float(sum(usual[m.cidx[c]] for c in names if c in m.cidx))

    def count(names: set[str], which: np.ndarray = comfort) -> int:
        return sum(bool(which[m.cidx[c]]) for c in names if c in m.cidx)

    foreign = (m.role_dist[r] > dm.SUITS) & ~comfort  # champions of their role, by the same rule as in `comfort`, but not theirs
    picked = [{who: {p.champion for p in g.picks if p.team_id == who} for who in teams} for g in series]
    own, theirs = np.zeros(SERIES_RUNS), np.zeros(SERIES_RUNS)  # the same two shares in the simulated series
    sim_picks = [usual[sim.played[k]].sum(-1) for k in (t, 1 - t)]  # each (games, runs)
    sim_theirs, sim_foreign = (which[sim.played[1 - t]].sum(-1) for which in (comfort, foreign))
    rows = []
    for i, g in enumerate(series):
        used = {c for p in picked[:i] for c in p[team]}
        taken = {c for p in picked[:i] for c in p[foe]}
        now = picked[i][team] | picked[i][foe]
        later = {c for p in picked[i + 1:] for c in p[foe]}
        elsewhere = {p.champion for h in before[:i] for p in h.picks if p.team_id == foe}
        liked = [m.cidx[c] for c in elsewhere if c in m.cidx]
        me = next((p for p in g.picks if p.team_id == team and p.role == role), None)
        if me and me.player_id == player:
            c = m.cidx.get(me.champion)
            rows.append({
                "player": player, "series": g.series_id, "game_id": g.game_id, "team": team, "season": g.started_at.year,
                "game": i + 1, "to_come": len(series) - i - 1, "pool": int(comfort.sum()),
                "off": c is None or not comfort[c], "said": float(said[i][t][r]),
                "own": share(used), "taken": share(taken), "taken_n": count(taken),
                "bans": share({d.champion for d in g.draft if d.action == "ban" and d.team_id == foe}), "taken_now": count(picked[i][foe]),
                "foreign_n": count(taken, foreign), "elsewhere": share(elsewhere - used - taken),
                "later": share(later), "still_open": 1 - share(used | taken | now),
                "sim": {"off": ~comfort[sim.played[t, i, :, r]], "own": own.copy(), "taken": theirs.copy(),
                        "bans": usual[sim.bans[1 - t, i]].sum(-1), "taken_now": sim_theirs[i],
                        "taken_n": sim_theirs[:i].sum(0), "foreign_n": sim_foreign[:i].sum(0),
                        "later": sim_picks[1][i + 1:].sum(0), "elsewhere": ~sim.locked[i][:, liked] @ usual[liked],
                        "still_open": 1 - own - theirs - sim_picks[0][i] - sim_picks[1][i]}})
        own += sim_picks[0][i]
        theirs += sim_picks[1][i]
    return rows


def table(rows: list[dict]) -> Table:
    return {k: np.array([r[k] for r in rows]) for k in rows[0] if k != "sim"}


def simulated(rows: list[dict]) -> Table:
    """The same table for the simulated series: every real row becomes one row per run."""
    out = {k: np.repeat([r[k] for r in rows], SERIES_RUNS) for k in ("player", "series", "season", "game", "to_come", "pool")}
    return out | {k: np.concatenate([r["sim"][k] for r in rows]) for k in rows[0]["sim"]}


def where(t: Table, mask: np.ndarray) -> Table:
    return {k: v[mask] for k, v in t.items()}


# ---- comparing players with themselves --------------------------------------------------------------
def compare(t: Table, columns: list[np.ndarray], y: str = "off") -> tuple[np.ndarray, np.ndarray]:
    """Least squares on each player's own ups and downs. Coefficients of `columns`, and errors clustered by series.

    Held constant: the game number, the size of the pool and how much of it their own team had used. Pool size matters:
    pools grow over the season, and in a small one every lost champion is a big share while being off comfort is common
    anyway. Leaving it out made the effect look half as big again.
    """
    pool = t["pool"].astype(float)
    games = [t["game"] == n for n in np.unique(t["game"])[1:]]
    x = np.column_stack([*columns, t["own"], pool, 1 / pool, *games]).astype(float)
    _, who = np.unique(t["player"], return_inverse=True)
    size = np.bincount(who)
    x -= np.column_stack([np.bincount(who, c) / size for c in x.T])[who]
    out = t[y].astype(float)
    out -= (np.bincount(who, out) / size)[who]
    inverse = np.linalg.pinv(x.T @ x)
    w = inverse @ (x.T @ out)
    miss = x * (out - x @ w)[:, None]
    _, series = np.unique(t["series"], return_inverse=True)
    by_series = np.column_stack([np.bincount(series, c) for c in miss.T])
    errors = np.sqrt(np.diag(inverse @ (by_series.T @ by_series) @ inverse).clip(0))
    return w[:len(columns)], errors[:len(columns)]


def _row(points: float, error: float, n: int, digits: int = 1) -> dict:
    return {"points": round(float(points), digits), "error": round(float(error), digits), "z": round(float(points / error), 1), "n": int(n)}


def per_ten(t: Table, *columns: str, y: str = "off") -> list[dict]:
    """Points more often off comfort for each ten points of the pool, one entry per column."""
    w, e = compare(t, [t[c] for c in columns], y)
    return [_row(a * 10, b * 10, len(t[y])) for a, b in zip(w, e)]


def levels(t: Table, top: int = 3) -> list[dict]:
    """Off comfort by how many of their champions the opponent had taken: what happened, and what we said.

    These are rates for the average player at the average point of a series, not counts. See `counted` for those.
    """
    group = np.minimum(t["taken_n"], top)
    size = np.bincount(group, minlength=top + 1)
    out = [{"taken": k, "n": int(size[k])} for k in range(top + 1)]
    for y, name in (("off", "happened"), ("said", "said")):
        w, _ = compare(t, [group == k for k in range(1, top + 1)], y)
        step = np.r_[0, w]
        level = t[y].mean() + step - (step * size).sum() / size.sum()
        for row, v in zip(out, level):
            row[name] = round(float(v), 3)
    return out


def counted(t: Table) -> list[dict]:
    """The same steps as plain counts, which anybody can repeat, for players who know about equally many champions.

    Over everybody they look flat. Players who know many champions lose more of them, and cope better.
    """
    out = []
    for least, most in zip(POOLS, [*(n - 1 for n in POOLS[1:]), None]):
        here = where(t, (t["pool"] >= least) & (t["pool"] <= (most or np.inf)))
        group = np.minimum(here["taken_n"], 3)
        out.append({"from": least, "to": most, "levels": [
            {"taken": k, "n": int((group == k).sum()), "off": int(here["off"][group == k].sum())} for k in range(4)]})
    return out


def drained(t: Table, edges: tuple[float, ...] = (0, .1, .2, .3, .4, 1.01)) -> list[dict]:
    """The app's forecast for the next game against what happened, by the share of the pool the opponent had taken."""
    out = []
    for lo, hi in zip(edges, edges[1:]):
        m = (t["taken"] >= lo) & (t["taken"] < hi)
        if not m.any():
            continue  # only in a small league
        out.append({"from": lo, "to": min(hi, 1), "n": int(m.sum()), "said": round(float(t["said"][m].mean()), 3),
                    "happened": round(float(t["off"][m].mean()), 3)})
    return out


def placebo_role(t: Table) -> list[dict]:
    """The opponent takes about one champion of a player's role every game. Does it matter whether the player plays it?

    First: one of theirs instead of one they don't play. Second: one they don't play instead of one of another role. That can
    even help a little, in simulated series too, because it's one way less to end up off comfort.
    """
    each, error = compare(t, [t["taken_n"], t["taken_n"] + t["foreign_n"]])
    return [_row(a * 100, b * 100, len(t["off"])) for a, b in zip(each, error)]


def placebo_later(t: Table) -> dict:
    """Champions the opponent only took in later games can't have caused anything yet.

    Counted as they are, they seem to: a player who leaves their own champions alone leaves more for the opponent to take
    later. The same shows up in simulated series, where nothing else can be going on. As a share of what was still open
    after the game, that link is gone.
    """
    t = where(t, t["to_come"] > 0)
    t["left"] = t["to_come"].astype(float)
    raw, e = compare(t, [t["later"], t["taken"], t["left"]])
    t = where(t, t["still_open"] > 0.05)
    share, f = compare(t, [t["later"] / t["still_open"], t["taken"], t["left"]])
    return {"as_counted": _row(raw[0] * 10, e[0] * 10, len(t["off"])), "of_what_was_open": _row(share[0] * 10, f[0] * 10, len(t["off"]))}


def focus(rows: list[dict]) -> dict:
    """Champions lost to the opponent's picks by the most-hit of the five players, in real series and in simulated ones."""
    lost = defaultdict(lambda: defaultdict(lambda: np.zeros(1 + SERIES_RUNS)))
    for r in rows:
        lost[r["series"], r["team"]][r["player"]] += np.r_[r["taken_now"], r["sim"]["taken_now"]]
    fives = [np.stack(list(players.values())) for players in lost.values() if len(players) == 5]
    most = np.array([[five[:, 0].max(), five[:, 1:].max(0).mean()] for five in fives])
    gap = most[:, 0] - most[:, 1]
    return {"teams": len(most), "happened": round(float(most[:, 0].mean()), 2), "normal": round(float(most[:, 1].mean()), 2),
            "error": round(float(gap.std() / len(gap) ** 0.5), 2)}


def by_region(t: Table) -> dict[str, dict]:
    """The main result for each part of the world, the one with the most series first."""
    out = {}
    for name in np.unique(t["region"]):
        here = where(t, t["region"] == name)
        out[str(name)] = {"series": len(np.unique(here["series"])), "players": len(np.unique(here["player"])),
                          "happened": per_ten(here, "taken")[0], "levels": levels(here, 2)}
    return dict(sorted(out.items(), key=lambda x: -x[1]["series"]))


def calls(looks: list[dict]) -> dict:
    """The player the plan would have named: off comfort as often as it said? And all five? The errors are clustered by series."""
    out = {"plans": sum(bool(m["call"]) for m in looks)}
    for who, more in (("named", ""), ("all", "_all")):
        miss = defaultdict(lambda: np.zeros(2))
        for m in looks:
            for p in (p for p in m["players"] if who == "all" or p["role"] == m["call"]):
                for g in (g for n, g in enumerate(p["games"], 1) if n in m["late"] and g["off"] is not None):
                    miss[m["series_id"]] += (g["off"] - g["said"], 1)
        off, n = np.array(list(miss.values())).T
        gap = off.sum() / n.sum()
        out |= {f"series{more}": len(miss), f"gap{more}": round(float(gap), 3),
                f"error{more}": round(float(((off - gap * n) ** 2).sum() ** 0.5 / n.sum()), 3)}
    return out | summary(looks)


def taken(rows: list[dict]) -> dict:
    """Parts 1 to 4: everything that comes from the drafts alone."""
    real, sim = table(rows), simulated(rows)
    after, sim_after = where(real, real["game"] > 1), where(sim, sim["game"] > 1)

    def both(t: Table) -> dict:
        each, error = compare(t, [t["taken_n"]])
        return {"happened": per_ten(t, "taken")[0], "said": per_ten(t, "taken", y="said")[0],
                "each_champion": _row(each[0] * 100, error[0] * 100, len(t["off"])), "levels": levels(t), "drained": drained(t)}
    picks, bans = per_ten(after, "taken", "bans")
    sim_picks, sim_bans = per_ten(sim_after, "taken", "bans")
    (theirs, not_theirs), (sim_theirs, sim_not_theirs) = placebo_role(after), placebo_role(sim_after)
    seasons = {str(y): both(where(after, after["season"] == y)) for y in np.unique(after["season"])}
    return {
        "series": len(np.unique(after["series"])), "players": len(np.unique(after["player"])), "player_games": len(after["off"]),
        "pool": round(float(after["pool"].mean()), 1), "taken": both(after), "counted": counted(after), "seasons": seasons,
        "bans": {"picks": picks, "bans": bans, "picks_simulated": sim_picks["points"], "bans_simulated": sim_bans["points"]},
        "placebo": {
            "theirs_or_not": theirs, "theirs_or_not_simulated": sim_theirs["points"],
            "not_theirs": not_theirs, "not_theirs_simulated": sim_not_theirs["points"],
            "taken_in_another_series": per_ten(after, "elsewhere", "taken")[0],
            "taken_in_another_series_simulated": per_ten(sim_after, "elsewhere", "taken")[0]["points"],
            "later": placebo_later(real), "later_simulated": {k: v["points"] for k, v in placebo_later(sim).items()}},
        "focus": focus(rows), "regions": by_region(after),
        "off_comfort_and_winning": off_comfort_and_winning(get_store(), real), "pool_left_and_winning": pool_left_and_winning(get_store(), after),
    }


# ---- what we didn't find -----------------------------------------------------------------------------
def _elo(store: Store) -> dict[str, float]:
    """Blue's rating lead before each game, in hundreds of points, from earlier results only."""
    rating, lead = defaultdict(lambda: 1500.0), {}
    for g in store.valid_games:
        lead[g.game_id] = (rating[g.blue] - rating[g.red]) / 100
        change = K * ((g.winner == g.blue) - 1 / (1 + 10 ** (-lead[g.game_id] / 4)))
        rating[g.blue] += change
        rating[g.red] -= change
    return lead


def pool_left_and_winning(store: Store, t: Table) -> dict:
    """Does the team with more of its usual pools left win more, with strength, pick order and series score held fixed?"""
    elo, left = _elo(store), defaultdict(list)
    for game, team, gone in zip(t["game_id"], t["team"], t["own"] + t["taken"]):
        left[game, team].append(1 - gone)
    X, y = [], []
    for gid in dict.fromkeys(t["game_id"].tolist()):
        g = store.games[gid]
        a, b = left[gid, g.blue], left[gid, g.red]
        if len(a) < 4 or len(b) < 4:
            continue
        earlier = [h for h in store.series[g.series_id].games if h.valid and h.number < g.number]
        lead = sum(h.winner == g.blue for h in earlier) - sum(h.winner == g.red for h in earlier)
        X.append([1, elo[gid], 1 if g.first_side == "blue" else -1, lead, 10 * (np.mean(a) - np.mean(b))])
        y.append(g.winner == g.blue)
    w, e = _fit(np.array(X, float), np.array(y, float), 1e-6)
    return {"log_odds_per_ten": round(float(w[4]), 3), "z": round(float(w[4] / e[4]), 1), "games": len(y)}


def off_comfort_and_winning(store: Store, t: Table) -> dict:
    """Does a team win less in the games in which more of its players are off comfort? Points of winning for each player.

    Between teams it looks that way, but weaker teams have smaller pools to begin with, and a rating only corrects for part
    of that. So a game is only compared with the others of its series: the same teams and players on the same day.
    """
    off, X, y = defaultdict(list), [], []
    for game, team, was_off in zip(t["game_id"], t["team"], t["off"]):
        off[game, team].append(was_off)
    for gid in dict.fromkeys(t["game_id"].tolist()):
        g = store.games[gid]
        one = played(store.series[g.series_id])[0].blue
        ours, theirs = off[gid, one], off[gid, g.opponent(one)]
        if len(ours) >= 4 and len(theirs) >= 4:
            X.append([g.series_id, 5 * (np.mean(ours) - np.mean(theirs)), g.blue == one, g.first_side == g.side_of(one)])
            y.append(g.winner == one)
    _, series = np.unique([row[0] for row in X], return_inverse=True)
    x, size = np.array([row[1:] for row in X], float), np.bincount(series)
    x -= np.column_stack([np.bincount(series, c) / size for c in x.T])[series]
    won = np.array(y, float) - (np.bincount(series, np.array(y, float)) / size)[series]
    inverse = np.linalg.pinv(x.T @ x)
    w = inverse @ (x.T @ won)
    by_series = np.column_stack([np.bincount(series, c) for c in (x * (won - x @ w)[:, None]).T])
    error = np.sqrt((inverse @ (by_series.T @ by_series) @ inverse)[0, 0])
    return _row(w[0] * 100, error * 100, int(size[series][size[series] > 1].size))


LAST_SECOND = 1080  # enough to know the gold at 15 minutes


def early_game(path: str) -> list[tuple]:
    """(game, player, gold earned by 10 minutes, by 15, time on the top half of the map, the same at the start).

    A player's state comes with everything they do and with every full state of the game: 60 to 110 times a game.
    """
    seen: dict[tuple[str, str], list[tuple[int, dict]]] = defaultdict(list)
    with zstd.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if '"position"' not in line or not _is_early(line):
                continue
            for e in json.loads(line)["events"]:
                for g in (e.get("seriesState") or {}).get("games") or []:
                    clock = (g.get("clock") or {}).get("currentSeconds")
                    if clock is None or not 0 <= clock <= LAST_SECOND or g.get("finished"):
                        continue
                    if e.get("includesFullState"):
                        for p in (p for t in g.get("teams", []) for p in t.get("players", [])):
                            seen[g["id"], p["id"]].append((clock, p))
                        continue
                    for who in (e.get("actor") or {}, e.get("target") or {}):
                        if who.get("type") == "player" and (state := (who.get("state") or {}).get("game")):
                            seen[g["id"], who["id"]].append((clock, state))
    out = []
    for (game, player), states in seen.items():
        states.sort(key=lambda s: s[0])
        clock = np.array([c for c, _ in states], float)
        gold = np.maximum.accumulate([s.get("totalMoneyEarned") or 0 for _, s in states])
        at = [float(np.interp(m * 60, clock, gold)) if clock[-1] >= m * 60 else None for m in (10, 15)]
        spots = np.array([(c, s["position"]["y"] - s["position"]["x"]) for c, s in states if s.get("position")], float)
        out.append((game, player, *at, _time_on_top(spots, 180, 600), _time_on_top(spots, 90, 210)))
    return out


def _is_early(line: str) -> bool:
    """Skip most of a feed without parsing it. Full states list every game, so they are always read."""
    if '"includesFullState":true' in line or '"includesFullState": true' in line:
        return True
    clock = line[line.rfind('"currentSeconds"') + 16:][:12].lstrip(": ").split(",")[0].split("}")[0]
    return not clock.isdigit() or int(clock) <= LAST_SECOND


def _time_on_top(spots: np.ndarray, start: int, end: int) -> float | None:
    """The share of this time spent above the line from base to base, where the gaps between two sightings are short."""
    grid = np.arange(start, end, 10)
    if len(spots) < 3:
        return None
    clock = spots[:, 0]
    after = np.searchsorted(clock, grid)
    ok = (after > 0) & (after < len(clock))
    ok[ok] &= clock[after[ok]] - clock[after[ok] - 1] <= 45
    return float((np.interp(grid[ok], clock, spots[:, 1]) > 0).mean()) if ok.mean() >= 0.35 else None


def read_feeds(data_dir: Path = DATA_DIR) -> dict[tuple[str, str], tuple]:
    files = [str(data_dir / r["file"]) for r in read_csv(data_dir / "lol" / "series.csv", title=None)]
    with ProcessPoolExecutor(WORKERS) as pool:
        return {(g, p): rest for rows in pool.map(early_game, files, chunksize=4) for g, p, *rest in rows}


def gold_in_lane(store: Store, early: dict[tuple[str, str], tuple]) -> dict:
    """Is a player off comfort behind in gold against the one they face?

    One row per lane: blue's gold lead, explained by team strength, who is off comfort, who picked last, which two
    players and which two champions. Players and champions are pulled slightly towards zero, so rare ones don't run wild.
    """
    elo, played, rows = _elo(store), Counter(), []
    for g in store.valid_games:
        lane = {(p.team_id, p.role): p for p in g.picks if p.role}
        if g.started_at >= SINCE and g.complete_draft and len(lane) == 10:
            order = {d.champion: d.seq for d in g.draft if d.action == "pick"}
            for role in ROLES:
                a, b = lane[g.blue, role], lane[g.red, role]
                x, y = early.get((g.game_id, a.player_id)), early.get((g.game_id, b.player_id))
                off = [played[p.player_id, p.champion] < dm.COMFORT_GAMES for p in (a, b)]
                if x and y:
                    rows.append((g.series_id, [1, elo[g.game_id], off[0] - off[1], 1 if order.get(a.champion, 0) > order.get(b.champion, 0) else -1],
                                 [(a.player_id, 1), (b.player_id, -1), ((role, a.champion), 1), ((role, b.champion), -1)],
                                 [None if None in pair else pair[0] - pair[1] for pair in zip(x[:2], y[:2])]))
        for p in g.picks:
            played[p.player_id, p.champion] += 1
    out = {}
    for i, minute in enumerate((10, 15)):
        use = [r for r in rows if r[3][i] is not None]
        ids = {k: 4 + n for n, k in enumerate(dict.fromkeys(k for r in use for k, _ in r[2]))}
        X, y = np.zeros((len(use), 4 + len(ids))), np.array([r[3][i] for r in use])
        for row, (_, known, who, _) in zip(X, use):
            row[:4] = known
            for k, sign in who:
                row[ids[k]] += sign
        inverse = np.linalg.inv(X.T @ X + np.diag(np.r_[[1e-6] * 4, [2.0] * len(ids)]))
        w = inverse @ (X.T @ y)
        _, series = np.unique([r[0] for r in use], return_inverse=True)
        miss = np.zeros((series.max() + 1, X.shape[1]))
        np.add.at(miss, series, X * (y - X @ w)[:, None])
        error = np.sqrt((inverse @ (miss.T @ miss) @ inverse)[2, 2])
        out[f"minute_{minute}"] = {"gold": round(float(w[2])), "error": round(float(error)), "typical_gap": round(float(y.std())), "lanes": len(use)}
    return out


def map_habits(store: Store, early: dict[tuple[str, str], tuple]) -> dict:
    """Do players spend minutes 3 to 10 on the same half of the map from game to game?

    Splits the spread into players and games, with month and side taken out and lane swaps left out for supports.
    `reliability` is how much of a player's average over 20 games is habit rather than chance.
    """
    out = {}
    for role in ("jungle", "support"):
        for season in (2025, 2026):
            seen = []
            for g in store.valid_games:
                if g.started_at >= SINCE and g.started_at.year == season:
                    for p in g.picks:
                        *_, top, start = early.get((g.game_id, p.player_id), (None, None))
                        if p.role == role and top is not None and (role == "jungle" or (start is not None and start <= 0.5)):
                            seen.append((p.player_id, (g.started_at.month, p.side), top))
            usual, mine = defaultdict(list), defaultdict(list)
            for _, when, top in seen:
                usual[when].append(top)
            for player, when, top in seen:
                mine[player].append(top - np.mean(usual[when]))
            groups = [np.array(v) for v in mine.values() if len(v) >= 10]
            n = np.array([len(v) for v in groups])
            within = sum(((v - v.mean()) ** 2).sum() for v in groups) / (n.sum() - len(n))
            mean = np.concatenate(groups).mean()
            between = sum(len(v) * (v.mean() - mean) ** 2 for v in groups) / (len(n) - 1)
            players = max(0.0, (between - within) / ((n.sum() - (n ** 2).sum() / n.sum()) / (len(n) - 1)))
            out[f"{role}_{season}"] = {"games": len(seen), "players": len(groups), "average": round(float(np.mean([s[2] for s in seen])), 3),
                                       "spread_players": round(float(players ** 0.5), 3), "spread_games": round(float(within ** 0.5), 3),
                                       "reliability": round(float(players / (players + within / 20)), 2)}
    return out


# ---- run ----------------------------------------------------------------------------------------------
def measure(store: Store, rows: list[dict], looks: list[dict]) -> dict:
    """Everything that comes from the index alone."""
    counted = [r for r in rows if r["region"] not in ("shared", "aside")]
    out = {"start": SINCE.date().isoformat(), "end": store.latest_date.date().isoformat(), **taken(counted), "calls": calls(looks)}
    out["calls"]["seasons"] = {y: calls([m for m in looks if m["date"].startswith(y)]) for y in out["seasons"]}
    if SOURCE == "public":
        def again(*regions: str) -> dict:
            t = table([r for r in rows if r["game"] > 1 and r["region"] in regions])
            return {"series": len(np.unique(t["series"])), "happened": per_ten(t, "taken")[0]}
        out["worlds"] = calls([m for m in looks if at_worlds(store.series[m["series_id"]])])
        # The first should repeat what the licensed data said. The second is what we decided not to count, next to the rest.
        out["shared"], out["with_aside"] = again("shared"), again(*out["regions"], "aside")
    return out


def main() -> None:
    t0, store = time.time(), get_store()
    days = map_days(one_day, SINCE, workers=WORKERS)
    rows, looks = ([x for part in days for x in part[i]] for i in (0, 1))
    out = measure(store, rows, looks)
    main_, bans = out["taken"], out["bans"]
    print(f"{SOURCE}: {out['series']} series, {out['players']} players, {out['player_games']} player-games ({time.time() - t0:.0f}s)")
    places = {store.series[r["series"]].event: r["region"] for r in rows}
    for place in dict.fromkeys(places.values()):
        print(f"  {place}:", ", ".join(sorted(event for event, p in places.items() if p == place)))
    print("ten points of a pool taken by the opponent: off comfort", main_["happened"], "| we said", main_["said"])
    for kind in ("seasons", "regions"):
        for name, s in out[kind].items():
            here = s.get("taken", s)
            print(f"  {name}:", here["happened"], [(b["taken"], b["happened"], b["n"]) for b in here["levels"]])
    print("  by champions taken (real, said):", [(b["taken"], b["happened"], b["said"], b["n"]) for b in main_["levels"]])
    print("  counted, by how many champions they know:", [(p["from"], [f"{round(100 * x['off'] / max(x['n'], 1))}% of {x['n']}" for x in p["levels"]]) for p in out["counted"]])
    print("  by share taken (real, said):", [(f"{b['from']:.0%}+", b["happened"], b["said"], b["n"]) for b in main_["drained"]])
    for kind in ("bans", "picks"):
        print(f"{kind}, with the other kind held constant:", bans[kind], "| simulated", bans[f"{kind}_simulated"])
    print("placebos:", out["placebo"])
    print("champions the most-hit player loses:", out["focus"])
    print("the player the plan names:", out["calls"])
    print("points of winning for each player off comfort, within a series:", out["off_comfort_and_winning"])
    print("fuller pools and winning:", out["pool_left_and_winning"])
    for name in ("worlds", "shared", "with_aside"):
        if name in out:
            print(f"{name}:", out[name])
    if DEMO:
        print("These matches are made up, so the published evidence stays as it is.")
        return
    out["plan"] = {str(best_of): parts.measure(rosters.live()[0], best_of, workers=WORKERS) for best_of in (5, 3)}
    for best_of, found in out["plan"].items():
        print(f"what a plan does in a best of {best_of}:", {k: v["target"] if isinstance(v, dict) else v for k, v in found.items()})
    if SOURCE == "grid":
        early = read_feeds()
        out |= {"gold_in_lane": gold_in_lane(store, early), "map_habits": map_habits(store, early)}
        print("gold in lane when off comfort:", out["gold_in_lane"])
        print("early map habits:", out["map_habits"])
    path = shipped("evidence")
    path.write_text(json.dumps(out | {"generated": datetime.now(timezone.utc).isoformat(timespec="seconds")}, indent=1) + "\n", encoding="utf-8")
    print(f"Wrote {path} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
