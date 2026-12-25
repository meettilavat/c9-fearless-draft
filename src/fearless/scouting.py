"""Opponent scouting report: who they are, what each player can play, how they draft and what stands out.

`standouts` lists what a coach can act on: the players first, then how they draft, then what they do on the map. A habit has to
be clearly different from what other teams do at the same events. Teams put together from random series have one in about 1 of
30 reports, real teams in half of them, and having none is worth knowing too. The public record has no gold and no objectives,
so there the report says nothing about the map.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from functools import lru_cache
from math import sqrt
from statistics import fmean

from .config import ROLES
from .data import Game, Store
from .draft import COMFORT_GAMES, DraftModel
from .planner import players

SEASON_START = "2026-01-01"
MIN_SEASON_GAMES = 10
OFTEN = 0.2  # of their games: what's rarer than this is no habit
CLEAR = 3  # standard errors, see `next_to`
THIN = 6  # comfort champions. A best of five needs five, and the opponents pick and ban from the same ones
FIRSTS = {"slayVoidGrub": "the first void grub", "slayDragon": "the first dragon", "slayRiftHerald": "Rift Herald",
          "destroyTower": "the first tower", "slayBaron": "the first Baron"}


# ---- games ------------------------------------------------------------------------------------------
def team_games(store: Store, team: str, last: int | None = None) -> list[Game]:
    """This season's games; for teams without a 2026 season in the data, their last 40."""
    games = sorted((g for g in store.games_by_team.get(team, []) if g.picks), key=lambda g: g.started_at)
    season = [g for g in games if g.started_at.date().isoformat() >= SEASON_START]
    games = season if len(season) >= MIN_SEASON_GAMES else games[-40:]
    return games[-last:] if last else games


@lru_cache(maxsize=2)
def _games_before(store: Store) -> dict[tuple[str, str], int]:
    """(game id, player id) -> stage games the player had on that champion before this game."""
    seen, out = Counter(), {}
    for g in store.valid_games:
        for p in g.picks:
            out[g.game_id, p.player_id] = seen[p.player_id, p.champion]
        for p in g.picks:
            seen[p.player_id, p.champion] += 1
    return out


@lru_cache(maxsize=8192)
def _side(store: Store, game_id: str, team: str) -> dict:
    """What one team did in one game. What the data doesn't say is left out."""
    g = store.games[game_id]
    five = [p for p in g.picks if p.team_id == team]
    side = {"series": (g.series_id, team), "event": g.event, "game": min(g.number, 5), "won": g.winner == team, "side": g.side_of(team),
            "before": [_games_before(store)[game_id, p.player_id] for p in five], "gold": g.gold_diff_at(team, 900)}
    if g.complete_draft:
        def drafted(action: str, by_them: bool) -> list[str]:
            return [d.champion for d in g.draft if d.action == action and (d.team_id == team) == by_them]
        picks = drafted("pick", True)
        side |= {"picks": picks, "bans": drafted("ban", True), "against": drafted("ban", False), "first": g.side_of(team) == g.first_side,
                 "last": next((p.role for p in five if p.champion == picks[-1]), None)}
    side["took"] = {}
    for _, kind, t, *_ in g.objectives:
        if t and kind in FIRSTS:
            side["took"].setdefault(kind, t == team)
    return side


# ---- next to other teams --------------------------------------------------------------------------------
def next_to(ours: list[dict], others: list[dict], value: Callable[[dict], float | None]) -> tuple[float, float, float, int] | None:
    """One number per game, on average: (theirs, what other teams have, the difference in standard errors, their games).

    What other teams have is taken event by event, as often as this team played there: what gets banned at Worlds says nothing
    about the spring. The error is measured over whole series, because a team repeats itself within one. It uses the larger of
    the two spreads, because a few series can be alike by chance, and grows when there are few, as Student's t does.
    """
    mine, rest = ([(r["series"], r["event"], float(x)) for r in rows if (x := value(r)) is not None] for rows in (ours, others))
    at = defaultdict(list)
    for _, event, x in rest:
        at[event].append(x)
    usual = {event: fmean(xs) for event, xs in at.items()}
    mine = [m for m in mine if m[1] in usual]
    if not mine:
        return None
    theirs, base = fmean(x for *_, x in mine), fmean(usual[event] for _, event, _ in mine)

    def spread(rows: list[tuple], off: float = 0.0) -> float:
        series = defaultdict(float)
        for s, event, x in rows:
            series[s] += x - usual[event] - off
        return sum(d * d for d in series.values()) / len(rows) * len(series) / (len(series) - 3)

    if len({s for s, *_ in mine}) < 5:
        return theirs, base, 0.0, len(mine)
    error = sqrt(max(spread(mine, theirs - base), spread(rest)) * (1 / len(mine) + 1 / len(rest)))
    return theirs, base, (theirs - base) / (error or 1e-9), len(mine)


# ---- drafts -----------------------------------------------------------------------------------------
def draft_habits(ours: list[dict], others: list[dict]) -> dict:
    drafts = [r for r in ours if "picks" in r]

    def most(lists: list[list[str]], k: int) -> list[dict]:
        counts = Counter(c for champions in lists for c in champions)
        return [{"champion": c, "games": x, "rate": round(x / len(lists), 3)} for c, x in counts.most_common(k)]

    def habits(key: str) -> list[dict]:
        rows = most([r[key] for r in drafts], 8)
        for row in rows:
            _, base, z, _ = next_to(drafts, others, lambda r: row["champion"] in r[key] if key in r else None)
            row.update(others=round(base, 3), z=round(z, 1), unusual=row["rate"] >= OFTEN and z >= CLEAR)
        return rows
    # With first pick a team opens with one champion, with second pick with two back to back.
    opening = {"first": [r["picks"][:1] for r in drafts if r["first"]], "second": [r["picks"][:2] for r in drafts if not r["first"]]}
    last = Counter(r["last"] for r in drafts)
    return {
        "games": len(drafts), "picks": habits("picks"), "bans": habits("bans"), "banned_against": habits("against"),
        "opening": {order: {"games": len(lists), "champions": most(lists, 5)} for order, lists in opening.items()},
        "last_pick_roles": {r: round(last[r] / (len(drafts) or 1), 3) for r in ROLES},
    }


def setups(ours: list[dict]) -> list[dict]:
    """Their record for each combination of side and pick order."""
    out = []
    for side in ("blue", "red"):
        for order in ("first", "second"):
            won = [r["won"] for r in ours if "picks" in r and r["side"] == side and r["first"] == (order == "first")]
            out.append({"side": side, "order": order, "games": len(won), "wins": sum(won)})
    return out


def by_game_number(rows: list[dict]) -> list[dict]:
    """How far into their pools teams go as a series gets longer."""
    games = defaultdict(list)
    for r in rows:
        games[r["game"]] += r["before"]
    return [{"game": n, "picks": len(before), "comfort": round(fmean(k >= COMFORT_GAMES for k in before), 3),
             "new": round(fmean(k == 0 for k in before), 3)} for n, before in sorted(games.items()) if before]


# ---- what stands out ------------------------------------------------------------------------------------
def about_players(five: list[dict]) -> list[dict]:
    """Whom to go after, and of whom to expect anything. Players of whom the same is true share a line."""
    out: list[dict] = []

    def add(who: list[dict], one: str, several: str, detail: str) -> None:
        *most, last = (p["player"] for p in who)
        names = f"{', '.join(most)}{',' * (len(most) > 1)} and {last}" if most else last
        out.append({"kind": "player", "text": f"{names} {several}." if most else f"{names} {one} {who[0]['role']}.", "detail": detail})

    settled = []
    for p in five:
        if not p["player"]:
            continue  # nobody plays there yet
        if p["role_swap"]:
            role, n = p["usual"]
            add([p], "is new to", "", f"All {n} of their stage games in the data are at {role}. Expect a pool nobody has seen.")
        else:
            settled.append(p)
    thin = sorted((p for p in settled if p["known"] and p["depth"] <= THIN), key=lambda p: p["depth"])
    if thin:
        n = thin[0]["depth"]
        sizes = ", ".join(f"{p['player']} {p['depth']}" for p in thin)
        add(thin, "has a thin pool at", "have thin pools", f"Champions with three or more stage games: {sizes}." if thin[1:]
            else f"Only {n} champion{'s' * (n > 1)} with three or more stage games.")
    unknown = [p for p in settled if not p["known"]]
    if unknown:
        add(unknown, "is an unknown at", "are unknowns", "Fewer than three stage games on any champion in the data.")
    return out


def standouts(five: list[dict], draft: dict | None, ours: list[dict], others: list[dict]) -> list[dict]:
    """What a coach can act on, each with the evidence behind it: whom to go after, then their drafts, then the map."""
    if not draft:
        return about_players(five)
    out: list[tuple] = []

    def add(kind: str, z: float, text: str, detail: str, still_there: bool = True) -> None:
        out.append(((kind == "map", not still_there, -abs(z)), {"kind": kind, "text": text, "detail": detail, "z": round(abs(z), 1)}))

    def clear(value: Callable[[dict], float | None]) -> tuple[float, float, float, int] | None:
        found = next_to(ours, others, value)
        return found if found and abs(found[2]) >= CLEAR else None

    def whose(champion: str) -> tuple[str, bool]:
        """Who plays it now, and were they there? If not, this was about somebody who has left."""
        plays = [(not p["joined"], c["games"], p["player"]) for p in five for c in p["champions"] if c["champion"] == champion]
        if not plays:
            return " Nobody in the line-up plays it now.", False
        there, games, player = max(plays)
        who = player if there else f"{player}, who joined later,"
        return f" {who} has played it {games} times on stage." if games else f" It's in {player}'s pool.", there

    for key, habit in (("picks", "They keep picking {}."), ("banned_against", "Opponents ban {} against them."),
                       ("bans", "They keep banning {}.")):
        for r in draft[key]:
            if r["unusual"]:
                who, there = ("", True) if key == "bans" else whose(r["champion"])
                add("draft", r["z"], habit.format(r["champion"]), f"{r['rate']:.0%} of games, others {r['others']:.0%}.{who}", there)
    for role in ROLES:
        if (found := clear(lambda r: r["last"] == role if r.get("last") else None)) and found[2] > 0:
            share, base, z, _ = found
            saved = share >= 0.3 and role == max(ROLES, key=draft["last_pick_roles"].get)
            add("draft", z, f"They save their last pick for {role}." if saved else f"Their last pick goes to {role} more than usual.",
                f"{share:.0%} of games, others {base:.0%}.")
    if found := clear(lambda r: fmean(k == 0 for k in r["before"]) if r["game"] >= 3 and r["before"] else None):
        share, base, z, _ = found
        add("draft", z, "They bring out new champions late in a series." if z > 0 else "They stick to known champions late in a series.",
            f"{share:.0%} of picks from game 3 on were stage debuts for the player, others {base:.0%}.")

    for kind, what in FIRSTS.items():
        if found := clear(lambda r: r["took"].get(kind)):
            share, base, z, _ = found
            add("map", z, f"{'They usually take' if z > 0 else 'They often give up'} {what}.", f"{share:.0%} of games, others {base:.0%}.")
    if found := clear(lambda r: r["gold"]):
        gold, _, z, n = found
        add("map", z, "They are ahead by 15 minutes." if z > 0 else "They fall behind early.",
            f"{gold:+,.0f} gold at 15 minutes on average over {n} games.")
    # The clearest habits come first. What was about somebody who has left can wait.
    return about_players(five) + [line for _, line in sorted(out, key=lambda x: x[0])]


# ---- report ------------------------------------------------------------------------------------------
def report(store: Store, model: DraftModel, team: str, roster: dict | None = None, last: int | None = None) -> dict:
    games = team_games(store, team, last)
    five = players(model, team)
    now = {p["player_id"] for p in five}
    for p in five:
        pid = p["player_id"]
        roles = model.player_role.get(pid, Counter())
        p.update(depth=len(p["champions"]), usual=list(roles.most_common(1)[0]) if roles else None,
                 last_team=store.team_name(model.player_team[pid]) if pid in model.player_team else None,
                 joined=model.player_team.get(pid, team) != team,  # since the games below
                 stage_games=max(roles.total(), sum(c["games"] for c in p["champions"])))  # a few pools come from public counts
    rep = {"team": {"id": team, "name": model.team_name(team), "league": store.team_league(team) or "LCS"},
           "roster": roster, "players": five, "games": len(games)}
    if not games:
        return {**rep, "standouts": standouts(five, None, [], []), "draft": None, "setups": [], "by_game": None, "series": []}

    events = {g.event for g in games}
    ours = [_side(store, g.game_id, team) for g in games]
    others = [_side(store, g.game_id, t) for g in store.valid_games if g.event in events for t in (g.blue, g.red) if t != team]
    draft, wins = draft_habits(ours, others), sum(r["won"] for r in ours)
    by_game = {"team": by_game_number(ours), "others": by_game_number(others)}
    for row in by_game["team"]:
        there = [[r for r in rows if r["game"] == row["game"] and r["before"]] for rows in (ours, others)]
        row["unusual"] = next_to(*there, lambda r: fmean(k < COMFORT_GAMES for k in r["before"]))[2] >= CLEAR
    return {**rep, "standouts": standouts(five, draft, ours, others),
            "window": {"from": games[0].started_at.date().isoformat(), "to": games[-1].started_at.date().isoformat(),
                       "same_players": max(sum(p.player_id in now for p in g.picks if p.team_id == team) for g in games)},
            "record": {"wins": wins, "losses": len(games) - wins}, "draft": draft, "setups": setups(ours), "by_game": by_game,
            "series": _series(store, games, team)}


def _series(store: Store, games: list[Game], team: str) -> list[dict]:
    out = []
    for sid in reversed(list(dict.fromkeys(g.series_id for g in games))):
        s = store.series[sid]
        opp = next(g.opponent(team) for g in s.games if team in (g.blue, g.red))
        out.append({"series_id": sid, "date": s.scheduled.date().isoformat(), "event": s.event, "stage": s.stage,
                    "opponent": store.team_name(opp), "won": s.wins(team), "lost": s.wins(opp)})
    return out
