"""What if they see it coming?

The plan expects the other team to draft the way it always has. Here they know whom we are after, and answer. Banning the
champions we mean to take doesn't save them: a ban lasts one game, and we take the next one. Our own recipe turned round
does: they open every late game with one of the target's champions. That takes away more than the plan had gained.

Then it's our move. More bans hardly help, because their first pick comes right after our third ban. But a team that opens
with one player's champions leaves the other four alone, so from the next game on we go after somebody else.

`answered` works out both for a plan. `study` tries every answer on all pairings of the LCS teams, and `on_stage` looks up
how often teams have done it. Run both with:  uv run python -m fearless.counter
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from itertools import permutations

import numpy as np

from . import meetings, planner, rosters
from .config import ROLES
from .data import Game, Store
from .draft import DraftModel, bans_before, fearless_locks_before, state_from_game
from .simulate import Lean, Runs, clear, off_comfort, share, simulate
from .walk import map_days

KEEP_OFF = -4.0  # log-odds at which a team hardly ever picks a champion
LOST = 3  # comfort champions a player has lost to the opponent before we call them short of champions


def open_with(pool: list[dict], games: list[int], best_of: int) -> planner.Wants:
    """The plan against a player turned round: in these games their own team goes down the list, and bans as usual."""
    own = [{**x, "can": True, "comfort": True} for x in pool]  # whatever our players can do, the target plays them all
    return {g: {**want, "bans": 0} for g, want in planner.one_per_game(own, games, best_of).items()}


def turn_to(pool: list[dict], plan: planner.Wants, seen: int, games: list[int], best_of: int, strength: str = "lean",
            wants: planner.Wants | None = None, whose: dict[str, str | None] | None = None) -> planner.Wants:
    """The plan up to game `seen`, and from then on one against the player this pool belongs to, beginning with their best
    champion that we haven't picked yet."""
    ours = {c for g in games if g <= seen for c in (*plan[g]["pick"], *plan[g]["theirs"])}
    return {**{g: plan[g] for g in games if g <= seen},
            **planner.one_per_game([x for x in pool if x["champion"] not in ours], [g for g in games if g > seen], best_of, strength, wants, whose)}


def answered(model: DraftModel, us: str, them: str, role: str, strength: str = "lean", best_of: int = 5, games_played: int = 0,
             gone: set[str] | None = None, wants: planner.Wants | None = None, first: str | None = None,
             past_bans: dict[str, dict[str, float]] | None = None) -> dict:
    """How often the target is off comfort late if they open every late game with one of the target's champions.

    "next" is whom we'd better go after once we have seen it, so from the second late game on, and None if that does nothing
    either. The luck is the plan's own, so the figures can stand next to the plan's.
    """
    games, late = planner.games_left(best_of, games_played)
    wants, gone = wants or {}, gone or set()
    model.view(us)  # build both views before the threads share them
    known = [ROLES[r] for r in np.flatnonzero(model.view(them).known)]

    def play(plan: planner.Wants, answer: planner.Wants) -> Runs:
        ours, theirs = (planner.make_lean(model, games, x) for x in (plan, answer))
        return simulate(model, us, them, len(games), planner.RUNS, seed=11, lean=ours, gone=gone, first=first, past_bans=past_bans,
                        their_lean=theirs)

    def off(sim: Runs, x: str, when: list[int]) -> np.ndarray:
        """How much of these games one of them is off comfort, per simulated series."""
        return off_comfort(model, them, sim.played[1])[when][..., ROLES.index(x)].mean(0)

    usual, whose = play(wants, {}), planner.given(model, us, wants, gone)
    pools = {x: planner.theirs(model, us, them, x, usual, late, gone) for x in known}
    plans = {x: planner.one_per_game(pool, games, best_of, strength, wants, whose) for x, pool in pools.items()}
    answer, seen, after = open_with(pools[role], [games[i] for i in late], best_of), games[late[0]], late[1:]
    others = [x for x in known if x != role] if after else []
    turned = [turn_to(pools[x], plans[role], seen, games, best_of, strength, wants, whose) for x in others]
    left, *then = planner.side_by_side(lambda plan: play(plan, answer), [plans[role], *turned])
    gains = {x: off(sim, x, after) - off(usual, x, after) for x, sim in zip(others, then)}
    best = max(gains, key=lambda x: gains[x].mean(), default=None)
    out = {"them": them, "role": role, "strength": strength, "from": seen + 1, "runs": planner.RUNS, "answered": share(off(left, role, late)), "next": None}
    if best and clear(gains[best]):
        out["next"] = {"role": best, "from": games[after[0]] + 1, "normal": share(off(usual, best, after)), "off": share(off(then[others.index(best)], best, after))}
    return out


# ---- every answer, on many matchups ---------------------------------------------------------------------
COLUMNS = ("target late", "than normally", "if it can end early", "target in all games", "their other four late", "second target after",
           "our most exposed late")


def needed(store: Store, best_of: int) -> np.ndarray:
    """How often each game of a series this long gets played."""
    lengths = np.zeros(best_of)
    for s in store.series.values():
        games = meetings.played(s)
        if meetings.best_of(s) == best_of and games and max(Counter(g.winner for g in games).values()) > best_of // 2:
            lengths[:len(games)] += 1
    return lengths / lengths[0]


def study(model: DraftModel, pairs: list[tuple[str, str]], best_of: int, runs: int = 400) -> dict[str, np.ndarray]:
    """We go after their most exposed player, and both teams try what they can. How often are these off comfort?

    The target late, how much more that is than if we draft normally, and what it is if a series ends once somebody has won
    it. The target in all games, their other four late, the second target from the second late game on, and our most exposed
    player late. For each case the averages over the pairs, and their errors.
    """
    games, late = planner.games_left(best_of, 0)
    early, deep = games[:late[0]], games[late[0]:]
    before, weights = np.arange(best_of)[:, None] < late[0], needed(model.store, best_of)[late]
    found, opponents = {}, []
    for us, them in pairs:
        targets, ours = (planner.plan(model, *teams, best_of, runs=runs)["targets"] for teams in ((us, them), (them, us)))
        if len(targets) < 2 or not ours:
            continue
        opponents.append(them)
        a, b, x = (t["role"] for t in (*targets[:2], ours[0]))
        usual, swapped = (simulate(model, *teams, best_of, runs, seed=11) for teams in ((us, them), (them, us)))
        first, second = (planner.theirs(model, us, them, role, usual, late, set()) for role in (a, b))
        exposed = planner.theirs(model, them, us, x, swapped, late, set())
        listed = [c["champion"] for c in planner.take_order(first)]
        opens = open_with(first, deep, best_of)
        shy = Lean(KEEP_OFF * before * model.comfort(them)[ROLES.index(a)], np.zeros((best_of, len(model.champions))))
        cases: dict[str, tuple] = {"we draft normally": ({}, {}), "we draft normally, they open every late game with one all the same": ({}, opens)}
        for how, strength in (("we lean in", "lean"), ("we go all in", "commit")):
            plan, back = (planner.one_per_game(pool, games, best_of, strength) for pool in (first, exposed))
            hidden = planner.one_per_game(first, deep, best_of, strength)
            cases |= {how + name: case for name, case in {
                "": (plan, {}),
                ", they ban the champion we are about to take": (plan, {g: {"ban": plan[g]["theirs"]} for g in games}),
                ", they ban our first five before the late games": (plan, {g: {"deny": listed, "bans": 5} for g in early}),
                ", they keep off their champions before the late games": (plan, shy),
                ", they take the champion we are about to take": (plan, {g: {"theirs": plan[g]["theirs"]} for g in deep}),
                ", they open every late game with one": (plan, opens),
                ", they open with one and keep off them before": (plan, replace(planner.make_lean(model, games, opens) or shy, pick=shy.pick)),
                ", they open with one and we ban five": ({g: {**want, "bans": 5} for g, want in plan.items()}, opens),
                ", they open with one and we go after the second target": (turn_to(second, plan, deep[0], games, best_of, strength), opens),
                ", they open with one from the second late game on": (plan, {g: opens[g] for g in deep[1:]}),
                " only from the first late game on": (hidden, {}),
                " only from the first late game on, they open with one after that": (hidden, {g: opens[g] for g in deep[1:]}),
                ", they do the same to us": (plan, back)}.items()}

        def measure(case: tuple) -> list[float]:
            mine, theirs = (side if isinstance(side, Lean) else planner.make_lean(model, games, side) for side in case)
            sim = simulate(model, us, them, best_of, runs, seed=21, lean=mine, their_lean=theirs)
            our_off, their_off = (off_comfort(model, t, played) for t, played in zip((us, them), sim.played))
            target, rest = their_off[..., ROLES.index(a)].mean(1), [r for r in range(5) if r != ROLES.index(a)]
            return [target[late].mean(), np.average(target[late], weights=weights), target.mean(), their_off[late][..., rest].mean(),
                    their_off[late[1:]][..., ROLES.index(b)].mean(), our_off[late][..., ROLES.index(x)].mean()]
        rows = np.array(planner.side_by_side(measure, list(cases.values())))
        for name, row in zip(cases, np.insert(rows, 1, rows[:, 0] - rows[0, 0], axis=1)):
            found.setdefault(name, []).append(row)
    return {name: np.stack([np.mean(rows, 0), _error(np.array(rows), opponents)]) for name, rows in found.items()}


def _error(rows: np.ndarray, groups: list[str]) -> np.ndarray:
    """The error of the averages. Rows of one group aren't independent: against the same team we go after the same players."""
    names, group = np.unique(groups, return_inverse=True)
    pull = np.zeros((len(names), rows.shape[1]))
    np.add.at(pull, group, rows - rows.mean(0))
    return np.sqrt((pull ** 2).sum(0) * len(names) / max(len(names) - 1, 1)) / len(rows)


# ---- do teams do it? -----------------------------------------------------------------------------------
def on_stage(since: datetime = datetime(2025, 3, 1, tzinfo=timezone.utc), workers: int | None = None) -> dict[str, dict]:
    """How often teams spend their first pick, or a ban, on a champion one of their own players is comfortable on. Games 2 to 5.

    "short" are players who have lost LOST or more of those to the opponent, "others" everybody else. "expected" is what the
    draft model says about the same drafts, and "error" that of the difference.
    """
    rows, out = map_days(_own_champions, since, workers=workers), {}
    for name, action in (("first pick", "pick"), ("bans", "ban")):
        for who, is_short in (("short", True), ("others", False)):
            series, did, expected = (np.array(x) for x in zip(*((s, d, e) for s, a, short, d, e in rows if a == action and short == is_short)))
            pull = np.bincount(np.unique(series, return_inverse=True)[1], did - expected)  # one series' games aren't independent
            out[f"{name}, {who}"] = {"n": len(did), "did": share(did), "expected": share(expected), "error": share(np.sqrt((pull ** 2).sum()) / len(did))}
    return out


def _own_champions(store: Store, day: datetime, games: list[Game]) -> list[tuple]:
    """Per player and game: was one of their comfort champions the team's first pick, or among its bans? And how likely was that?"""
    model, rows = DraftModel(store, as_of=day), []
    for g in games:
        earlier = [p for x in store.series[g.series_id].games if x.number < g.number for p in x.picks if p.champion in model.cidx]
        m = model.with_rosters({t: {p.role: p.player_id for p in g.picks if p.team_id == t and p.role} for t in (g.blue, g.red)})
        locks, bans = fearless_locks_before(store, g), bans_before(store, g)
        there = ~np.isin(m.champions, list(locks))
        for team in (g.blue, g.red) if earlier else ():
            comfort = m.comfort(team)
            lost = comfort[:, [m.cidx[p.champion] for p in earlier if p.team_id != team]].sum(1)
            for action, most in (("pick", 1), ("ban", 5)):
                did, none = np.zeros(5, bool), np.ones(5)  # by role: it happened, and how likely it was not to
                for step in [i for i, d in enumerate(g.draft) if d.team_id == team and d.action == action][:most]:
                    champion = m.cidx.get(g.draft[step].champion)
                    none *= 1 - comfort @ m.probabilities(state_from_game(g, step, locks, bans), action, g.side_of(team))
                    if champion is not None:
                        did |= comfort[:, champion]
                rows += [(g.series_id, action, bool(lost[r] >= LOST), bool(did[r]), float(1 - none[r]))
                         for r in np.flatnonzero(m.view(team).known & (comfort & there).any(1))]
    return rows



def main() -> None:
    model, reported = rosters.live()
    pairs = list(permutations(reported or model.lineup, 2))
    for best_of in (5, 3):
        print(f"\nBest of {best_of}, {len(pairs)} pairings. How often each game is played:", *(f"{x:.0%}" for x in needed(model.store, best_of)))
        print("Off comfort, in points and with the error:", "  ".join(COLUMNS))
        for name, (off, error) in study(model, pairs, best_of).items():
            print(f"  {name:75}", " ".join(f"{100 * x:5.1f} ({100 * e:3.1f})" for x, e in zip(off, error)))
    for name, found in on_stage().items():
        print(name, found)


if __name__ == "__main__":
    main()
