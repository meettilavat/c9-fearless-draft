"""Fearless for AI agents: an MCP server on stdin and stdout, so Junie, JetBrains Air or any other MCP client can ask
"Who on LYON can we run out of champions, and what do we take in game 1?" and answer with the app's own numbers.

  uv run fearless mcp           the licensed matches once `fearless setup` has run, the public record before that
  uv run fearless mcp --demo    always the public record

A tool here is a short text around a function the web app calls too (api.py), so the two can't disagree. To add one,
write a function that takes names and returns text, and put @tool("Title") above it. Its docstring is what the agent
reads when it chooses a tool. `team_id`, `player_id` and `champion` take any spelling; ToolError says what to fix.
"""
from __future__ import annotations

import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable
from contextlib import redirect_stdout
from difflib import get_close_matches
from functools import wraps
from math import floor
from threading import Lock, Thread
from typing import Annotated, Literal

from fastapi import HTTPException
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from . import api, demo, rosters
from .config import DEMO, INDEX_PATH, ROLES, SOURCE
from .data import DRAFT_ORDER, draft_order, get_store, other
from .draft import COMFORT_GAMES, DraftModel

OFF_COMFORT = f"Off comfort means on a champion the player has fewer than {COMFORT_GAMES} stage games on in the data, or that hardly anybody plays in their role."
SIMULATED = "Simulated with the draft model choosing for both teams. It says how teams draft, not who wins."
MADE_UP = "This is the made-up demo league: its teams, players and matches are invented."
PUBLIC = "The matches come from Leaguepedia, the public record of pro games (https://lol.fandom.com, CC BY-SA 3.0)."
LICENSED = """The match data is licensed for local use. Don't write it to files in the repository and don't send it to \
other services. Short summaries and totals are fine."""

mcp = MCPServer("Fearless", log_level="WARNING", instructions=f"""\
Fearless plans League of Legends series under hard Fearless rules: a champion either team picks is gone for both teams \
for the rest of the series. Ask it whose champion pool can be run dry, what to pick and ban for that in each game, how \
a team or player drafts, what comes next in a draft, and how a past series went. Names can be short: "C9", "ksante".
Say what a number is when you pass it on. Plans and drafts are simulated or predicted, scouting facts are counted from \
matches. {OFF_COMFORT} Nothing here is a chance of winning.
{dict(demo=MADE_UP, public=PUBLIC, grid=LICENSED)[SOURCE]}""")


def tool(title: str, always_real: bool = False) -> Callable[[Callable[..., str]], Callable[..., str]]:
    """Offer a function to the agent. What the API would refuse reaches the agent as an error it can act on."""
    note = f"\n\n{MADE_UP}" if DEMO and not always_real else ""

    def add(answer: Callable[..., str]) -> Callable[..., str]:
        @wraps(answer)
        def run(*args, **kwargs) -> str:
            try:
                return answer(*args, **kwargs) + note
            except ToolError as e:
                raise ToolError(f"{e}{note}") from e
            except HTTPException as e:
                raise ToolError(f"{e.detail}{note}") from e
        read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)
        return mcp.tool(title=title, annotations=read_only, structured_output=False)(run)
    return add


# ---- names ----------------------------------------------------------------------------------------------
Team = Annotated[str, Field(description="A team's name or short name, such as LYON, Cloud9 or C9")]
Us = Annotated[str | None, Field(
    description="Our team. Leave it out for the app's default, which is Cloud9 in the real data")]
Disabled = Annotated[list[str] | None, Field(
    description="Champions that are disabled at the moment, so neither team can pick or ban them")]

_LOADING = Lock()


def live() -> DraftModel:
    """The current model. Tools run in threads: the first to get here loads it, the others wait for that."""
    with _LOADING:
        return rosters.live()[0]


def key(name: str) -> str:
    return rosters.norm(unicodedata.normalize("NFKD", name.replace("Ø", "O")))  # LEVIATÁN is leviatan, LØS is los


def initials(name: str) -> str:
    """Cloud9 Kia -> c9k, 100 Thieves -> 100t, Miss Fortune -> mf."""
    words = re.findall(r"[A-Z]+(?![a-z])\d*|[A-Z]?[a-z]+\d*|\d+", name)
    return "".join(key(w)[0] + re.sub(r"\D", "", w[1:]) for w in words)


def find(kind: str, name: str, names: dict[str, list[str]], hint: str = "") -> str:
    """The id of the one thing `name` can mean. `names` lists every spelling per id, the official one first."""
    q = key(name)
    tests: list[tuple[int, Callable[[str], bool]]] = [
        (1, lambda n: key(n) == q), (2, lambda n: initials(n) == q), (2, lambda n: q in map(key, n.split())),
        (3, lambda n: key(n).startswith(q)), (2, lambda n: initials(n).startswith(q)),
        (3, lambda n: any(key(w).startswith(q) for w in n.split()))]
    if kind == "team":
        tests.append((3, lambda n: bool(re.match(".*".join(q), key(n)))))  # BLG is Bilibili Gaming, FNC is Fnatic
    for shortest, same in tests:
        hits = [i for i, spellings in names.items() if len(q) >= shortest and any(map(same, spellings))]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise ToolError(f"{name!r} could be {listed((names[i][0] for i in hits[:8]), 'or')}. Which {kind} is it?")
    close = {key(s): spellings[0] for spellings in names.values() for s in spellings}
    near = list(dict.fromkeys(close[k] for k in get_close_matches(q, close, n=4, cutoff=0.5)))
    raise ToolError(f"There is no {kind} called {name!r} in the data."
                    + (f" The closest: {listed(near, 'or')}." if near else "") + hint)


def team_id(name: str | None) -> str:
    m = live()
    if not name:
        return api.meta()["us"]
    others = {t: r["other_names"] for t, r in get_store().teams.items() if r["other_names"]}
    return find("team", name, {t: [m.team_name(t), *others.get(t, "").split("; ")] for t in m.lineup})


def player_id(name: str) -> str:
    m = live()
    shared = Counter(map(key, m.player_name.values()))  # two players with one name go by their teams too
    return find("player", name, {p: [f"{n} of {get_store().team_name(m.player_team.get(p))}", n] if shared[key(n)] > 1 else [n]
                                 for p, n in m.player_name.items()})


def champion(name: str) -> str:
    return find("champion", name, {c: [c] for c in live().champions},
                " If the name is right, nobody has played it in the data, so leave it out. "
                'In a draft, write "none" for it.')


# ---- wording ----------------------------------------------------------------------------------------------
def whole(x: float) -> int:
    """Rounds a half up, like the web app. Python's own rounding goes to the even number, and 62.5% would differ."""
    return floor(x + 0.5)


def pct(x: float) -> str:
    return f"{whole(x * 100)}%" if x >= 0.095 or x == 0 else f"{x:.1%}"


def count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def listed(items: Iterable[str], word: str = "and") -> str:
    *most, last = list(items) or ["nobody"]
    return f"{', '.join(most)} {word} {last}" if most else last


def game_range(games: list[int]) -> str:
    first, last = games[0], games[-1]
    return f"game {first}" if first == last else f"games {first} {'and' if last == first + 1 else 'to'} {last}"


def shares(rows: Iterable[list]) -> str:
    return ", ".join(f"{c} ({pct(p)})" for c, p, *_ in rows)


def if_they_see_it(seen: dict, aim: dict, late: list[int], names: dict[str, str | None]) -> str:
    """What the Plan page says about the other team's best answer, and whom we go after then."""
    left, after, planned = seen["answered"], seen["next"], aim[seen["strength"]]
    opens = (f"the other team sees it coming and uses its first pick on one of {names[aim['role']]}'s champions"
             + (f" from game {seen['from']} on" if len(late) > 1 else ""))
    if 2 * left >= aim["normal"] + planned:  # at least half of what the plan gains
        return f"Even if {opens}, it's still {pct(left)}."
    return f"If {opens}, the {pct(planned)} drops to {pct(left)}." + (
        f" Then go after {names[after['role']]}: off comfort {pct(after['off'])} of the time in "
        f"{game_range([after['from'], late[-1]])}, instead of {pct(after['normal'])}." if after else "")


def pool(champions: list[dict], typed: bool = False) -> str:
    """Champions with games and wins. A pool typed in from public statistics has no wins."""
    return ", ".join(f"{c['champion']} {c['games']}" + ("" if typed else f" ({c['wins']} won)") for c in champions)


# ---- tools --------------------------------------------------------------------------------------------------
@tool("Teams and line-ups")
def list_teams(league: Annotated[str | None, Field(description="Only this league, such as LCS or LEC")] = None) -> str:
    """Every team Fearless can plan for or scout, with its league and current five players."""
    live()
    meta = api.meta()
    data, teams = meta["data"], [t for t in meta["teams"] if not league or key(league) == key(t["league"])]
    if not teams:
        leagues = sorted({t["league"] for t in meta["teams"]})
        raise ToolError(f"There is no league called {league!r} in the data. Choose {listed(leagues, 'or')}.")
    return "\n".join([f"{data['games']} games from {data['from']} to {data['to']}, latest patch {data['patch']}."
                      + (f" {PUBLIC}" if SOURCE == "public" else ""), "",
                      *(f"- {t['name']} ({t['league']}, {count(t['games'], 'game')}): "
                        + ", ".join(f"{p['name']} {role}" for role, p in t["lineup"].items()) for t in teams)])


class Played(BaseModel):
    """A game of this series that is over. The ten champions picked in it are gone for both teams."""
    us: list[str] = Field(description="The champions our team picked")
    them: list[str] = Field(description="The champions they picked")
    our_bans: list[str] = Field(default_factory=list,
                                description="The champions we banned, if known. Teams often repeat a ban")
    their_bans: list[str] = Field(default_factory=list, description="The champions they banned, if known")


class Wish(BaseModel):
    """What we already want to do in one game."""
    game: int = Field(ge=1, le=5)
    pick: list[str] = Field(default_factory=list, description="Champions to pick")
    ban: list[str] = Field(default_factory=list, description="Champions to ban")


def played_games(games: list[Played] | None) -> list[api.PlayedGame]:
    def names(champions: list[str]) -> list[str]:
        return [champion(c) for c in champions if key(c) not in ("", "none")]
    return [api.PlayedGame(us=names(g.us), them=names(g.them),
                           bans=api.Bans(us=names(g.our_bans), them=names(g.their_bans))) for g in games or []]


def left_out(disabled: list[str] | None) -> tuple[rosters.Edits, str]:
    """The disabled champions as the app sends them, and the sentence that tells the agent they count."""
    names = list(dict.fromkeys(map(champion, disabled or [])))
    return rosters.Edits(disabled=names), f" Neither team can pick or ban {listed(names, 'or')}." if names else ""


def role_to_target(m: DraftModel, them: str, target: str) -> str:
    """The role of the player we want to run out of champions, given by role or by name."""
    names = {r: m.player_name[p] for r, p in m.lineup[them].items()}
    can = [r for r, known in zip(ROLES, m.view(them).known) if known]
    choose = f"Choose {listed((names[r] for r in can), 'or')}."
    role = target.lower() if target.lower() in ROLES else None
    if not role:
        who = player_id(target)
        role = next((r for r, p in m.lineup[them].items() if p == who), None)
        if not role:
            raise ToolError(f"{m.player_name[who]} doesn't play for {m.team_name(them)}. {choose}")
    if role not in can:
        raise ToolError(f"What {names.get(role, 'they')} can play at {role} is unknown. {choose}")
    return role


@tool("Plan a series")
def plan_series(
        them: Team, us: Us = None, best_of: Literal[1, 3, 5] = 5,
        played: Annotated[list[Played] | None, Field(
            description="Games of this series that are over, in order")] = None,
        target: Annotated[str | None, Field(
            description="Player or role to go after. Leave it out for the best one")] = None,
        how_hard: Annotated[Literal["lean in", "all in"], Field(
            description="How many of our bans go at them in each late game: one, or three for all in")] = "lean in",
        picks_first: Annotated[Literal["us", "them"] | None, Field(
            description="Who picks first in the next game, if known")] = None,
        our_plan: Annotated[list[Wish] | None, Field(
            description="Champions we already mean to pick or ban, per game")] = None,
        disabled: Disabled = None
) -> str:
    """Who can we run out of champions, and what do we take and ban for it, game by game?

    Simulates the rest of the series drafting normally and going after each opposing player, says what each choice costs us
    and what is left of it if they see it coming. Use it for any question about whom to target, what to pick or ban in game 1
    to 5, or what is left later.
    """
    m, a, b = live(), team_id(us), team_id(them)
    wanted = role_to_target(m, b, target) if target else None
    wants = {w.game: {"pick": list(map(champion, w.pick)), "ban": list(map(champion, w.ban))} for w in our_plan or []}
    edits, without = left_out(disabled)
    series = {"us": a, "them": b, "best_of": best_of, "first": picks_first, "played": played_games(played),
              "wants": wants, "edits": edits}
    plan = api.series_plan(api.PlanRequest(**series))
    games, late = plan["games"], game_range(plan["late"])
    names = {p["role"]: p["player"] for p in plan["teams"][1]["players"]}
    unknown = [f"{p['player']} ({p['role']})" for p in plan["teams"][1]["players"] if not p["known"]]
    out = [f"{m.team_name(a)} against {m.team_name(b)}, best of {best_of}, before game {games[0]}. "
           f"{plan['runs']} simulated series per option.{without}"]
    if plan["targets"]:
        out += ["", f"How often each player is off comfort in {late}, if we draft normally, lean in on them "
                    "or go all in:",
                *(f"- {names[t['role']]} ({t['role']}): {pct(t['normal'])}, {pct(t['lean'])}, {pct(t['commit'])}"
                  for t in plan["targets"])]
    if unknown:
        out += ["", f"Can't be targeted, their pools are unknown: {listed(unknown)}. "
                    "A coach can add what they play in the app."]
    if not plan["targets"]:
        return "\n".join(out)

    aim = next(t for t in plan["targets"] if wanted in (None, t["role"]))  # the best one comes first
    hard = {"lean in": "lean", "all in": "commit"}[how_hard]
    role, cost, board = aim["role"], aim["cost"][hard], plan["boards"][f"{aim['role']}:{hard}"]
    ours = {p["role"]: p["player"] for p in plan["teams"][0]["players"]}
    r, normal, name = ROLES.index(role), plan["boards"]["none"], names[role]
    order = [c["champion"] for c in aim["order"]]
    seen = api.what_if_they_see_it_coming(api.CounterRequest(**series, role=role, strength=hard))
    out += ["", f"{'Go after' if target else 'Best target'}: {name} ({role}). "
                f"{pct(aim[hard])} of {late} off comfort{f' if it goes to game {best_of}' if len(plan['late']) > 1 else ''}, instead of {pct(aim['normal'])}."
                + (f" The price: {ours[cost['role']]} is off comfort {count(whole(cost['more'] * 100), 'point')} more often"
                   + (f", most of all in {game_range(cost['most_in'])}." if cost["most_in"] else ".") if cost else ""),
            if_they_see_it(seen, aim, plan["late"], names),
            f"Take one of their champions in every game, and if it's gone the next one: {', '.join(order[:len(games) + 3])}. "
            f"They are what {name} would fall back on in {late}, and our players can play them." if order
            else f"None of our players can play one of {name}'s champions, so only bans can take them away.",
            "", f"Game by game, {how_hard} on {name}:"]
    for i, g in enumerate(games):
        take = listed(f"{c}{'' if there == 1 else f' (still there in {pct(there)} of the series)'}" for c, there in board["take"][i])
        out.append(f"- Game {g}: {board['left'][1][i][r]:.1f} comfort champions left "
                   f"({normal['left'][1][i][r]:.1f} normally), "
                   f"off comfort {pct(board['off'][1][i][r])} ({pct(normal['off'][1][i][r])} normally). "
                   f"Take {take if board['take'][i] else 'what we want'}."
                   + (f" Ban {shares(board['ban'][i])}." if board["ban"][i] else ""))
    out.append("The percentage behind a ban is how often we ban that champion in the simulated series."
               + (f" From game {plan['late'][0]} on {count(plan['bans'][hard], 'ban')} per game "
                  f"{'goes' if plan['bans'][hard] == 1 else 'go'} at {name}. Earlier ones would do less: a banned champion "
                  "is back in the next game." if games[0] < plan["late"][0] else ""))
    for when, rows in (("first", "gain_first"), ("second", "gain_second")):
        gains = (plan["first_pick"] or {}).get(rows)
        if gains:
            out.append(f"Picking {when} in game {games[0]} we get more of {listed(c for c, *_ in gains)}.")
    return "\n".join([*out, "", f"{SIMULATED} {OFF_COMFORT}"])


@tool("The whole league at a glance")
def league_overview(us: Us = None, best_of: Literal[1, 3, 5] = 5, disabled: Disabled = None) -> str:
    """Where would every team in our league break if we met it? Which of their players runs out of champions first if we go
    after them, how often and what to take, the easiest first. And the other way round: which of ours is the most exposed.

    Use it for a season or a week with several opponents. For one of them, plan_series says what to take and ban, and whom
    our drafting changes most.
    """
    m, a = live(), team_id(us)
    edits, without = left_out(disabled)
    our = {"us": a, "best_of": best_of, "edits": edits}
    league = api.our_league(api.LeagueRequest(**our))
    if not league["teams"]:
        raise ToolError(f"{m.team_name(a)} isn't in a league that is still being played, so there is nobody to compare.")
    rows = [api.league_row(api.LeagueRow(**our, them=t["id"])) for t in league["teams"]]
    known = sorted((r for r in rows if r["targets"]), key=lambda r: -r["targets"][0]["lean"])
    unknown = [f"{u['player']} ({r['team']['name']})" for r in rows for u in r["unknown"]]
    late = rows[0]["late"]
    lean = "take one of their champions and ban another" if best_of == 1 else f"take one of their champions per game and ban one from game {late[0]} on"
    out = [f"{m.team_name(a)} against every other team in the {league['league']}, best of {best_of}. "
           f"{rows[0]['runs']} simulated series per option. The line-ups are "
           + (f"the ones reported for {league['season']}." if league["season"] else "from each team's last match in the data.") + without,
           "", f"The most exposed player on each team, and how often they are off comfort in {game_range(late)} if we lean in "
               f"({lean}), or if we draft normally:"]
    for r in known:
        top = r["targets"][0]
        out.append(f"- {r['team']['name']}: {top['player']} ({top['role']}), {pct(top['lean'])}, or {pct(top['normal'])}."
                   + (f" Take {listed(r['take'], 'or') if best_of == 1 else ', then '.join(r['take'])}." if r["take"] else ""))
    if unknown:
        out.append(f"Not counted, because their pools are unknown: {listed(unknown)}.")
    back = api.our_own_row(api.LeagueRequest(**our))
    if back["players"]:
        most = back["players"][0]
        out += ["", f"On our side, {most['player']} ({most['role']}) is the most exposed: off comfort {pct(most['lean'])} as their "
                    f"target, on average against the {back['opponents']} others."]
    return "\n".join([*out, "", f"{SIMULATED} {OFF_COMFORT}"])


@tool("What to practice")
def what_to_practice(them: Team, us: Us = None, best_of: Literal[3, 5] = 5, disabled: Disabled = None) -> str:
    """Whom of our own players can they run out of champions, and which new champion would help that player most?

    Lets them go after each of our players in turn, gives that player one more champion and plays the series again.
    Use it for questions about preparation: what to learn, what to scrim, who on our side has too small a pool.
    """
    m, a, b = live(), team_id(us), team_id(them)
    edits, without = left_out(disabled)
    r = api.what_to_practice(api.PlanRequest(us=a, them=b, best_of=best_of, edits=edits))
    late = game_range(r["late"])
    out = [f"{m.team_name(a)} before a best of {best_of} against {m.team_name(b)}. "
           f"{r['runs']} simulated series per champion, with them going after that player.{without}", "",
           f"How often our players are off comfort in {late} as their target, the most exposed first, "
           "and with one more champion ready:"]
    for p in r["players"]:
        if not p["known"]:
            out.append(f"- {p['player']} ({p['role']}): pool unknown. A coach can add what they play in the app.")
            continue
        learn = ", ".join(f"{c['champion']} {pct(c['off'])}" for c in p["learn"][:3])
        out.append(f"- {p['player']} ({p['role']}, {count(p['comfort'], 'comfort champion')}): {pct(p['now'])}, "
                   f"or {pct(p['normal'])} if they draft normally. "
                   + (f"With {learn}." if learn else "No champion we tried makes a clear difference."))
    if r["answer"]:
        player = next(p for p in r["players"] if p["role"] == r["answer"]["role"])
        best, popular = player["learn"][0], r["answer"]["popular"]
        out += ["", f"Start with {best['champion']} for {player['player']}: it is neither gone nor banned in "
                    f"{pct(best['there'])} of {late}."
                    + (f" {popular['champion']} would help less, because everybody wants it: "
                       f"it is still there in only {pct(popular['there'])}." if popular else "")]
    return "\n".join([*out, "", "A difference of a point or two between champions is noise. A new champion counts like a "
                      f"few stage games, and they are assumed to know about it. {SIMULATED} {OFF_COMFORT}"])


@tool("Scouting report")
def scout_team(
        team: Team,
        last: Annotated[int | None, Field(ge=5, description="Only their last so many games")] = None) -> str:
    """How a team plays: its record, its five players and their champion pools, what sets it apart from other teams at the
    same events, what it picks and bans, and its results by side and pick order. Counted from matches, nothing is predicted."""
    live()
    rep = api.scout(api.ScoutRequest(team=team_id(team), last=last))
    head = f"{rep['team']['name']} ({rep['team']['league']})"
    if not rep["games"]:
        out = [f"{head}: no stage games in the data."]
    else:
        w, rec = rep["window"], rep["record"]
        out = [f"{head}: {rec['wins']} won and {rec['losses']} lost from {w['from']} to {w['to']}. "
               f"Up to {w['same_players']} of the current five played in those games."]
    if five := rep["roster"]:
        out.append(f"The line-up is the {five['season']} one ({five['status']}, checked {five['checked']}).")
    out += ["", f"Players, with their comfort champions ({COMFORT_GAMES} or more stage games):"]
    for p in rep["players"]:
        out.append(f"- {p['player']} ({p['role']}): {p['depth']}. "
                   + (pool(p["champions"][:5], p["edited"]) or "Nothing known yet."))
    out += ["", "What stands out (habits only if they are clearly different from other teams at the same events):",
            *(f"- {s['text']} {s['detail']}" for s in rep["standouts"])]
    if not any(s["kind"] == "draft" for s in rep["standouts"]):
        out.append("- Nothing about their drafts." if rep["games"] else "- No drafts to look at yet.")
    if d := rep["draft"]:
        def often(rows: list[dict]) -> str:
            return ", ".join(f"{r['champion']} {pct(r['rate'])}" for r in rows[:5])
        record = [f"{s['wins']} of {s['games']} on {s['side']} picking {s['order']}"
                  for s in rep["setups"] if s["games"]]
        out += ["", f"Drafts, share of {d['games']} games:",
                f"- They pick {often(d['picks'])}.",
                f"- They ban {often(d['bans'])}.",
                f"- Opponents ban {often(d['banned_against'])}.",
                *(f"- Picking {order} they open with {often(o['champions'][:3])}."
                  for order, o in d["opening"].items() if o["games"]),
                f"- They won {listed(record)}."]
    return "\n".join(out)


@tool("A player's champions")
def player_pool(player: Annotated[str, Field(description="A player's name, such as Blaber")]) -> str:
    """Every champion a player has brought to stage in the data, with games and wins, and their role and team."""
    m, pid = live(), player_id(player)
    p = api.player(pid)
    reported = rosters.live()[1]  # these line-ups first: the last one of a team they have left names them too
    now = next(((t, role) for t in sorted(m.lineup, key=lambda t: t not in reported) for role, q in m.lineup[t].items() if q == pid), None)
    comfort = [c for c in p["champions"] if c["games"] >= COMFORT_GAMES]
    rare = [c["champion"] for c in p["champions"] if c["games"] < COMFORT_GAMES]
    out = [f"{m.player_name[pid]}: {count(p['stage_games'], 'stage game')} in the data"
           + (f", most at {p['usual']}, last for {p['last_team']}" if p["usual"] else "") + "."]
    typed = pid in m.edited
    if typed:
        out.append("Not all of their games are in the data, so what follows also has games from public statistics.")
    title = "Comfort champions, "
    if now:
        out.append(f"Now {now[1]} for {m.team_name(now[0])}.")
        if m.role_swap(pid, now[1]):
            out.append("That is a new role, so none of the champions below count as comfort there.")
            title = "Played "
    return "\n".join([
        *out, "",
        f"{title}{COMFORT_GAMES} or more games, most used lately first ({len(comfort)}): {pool(comfort, typed) or 'none'}.",
        f"Played once or twice ({len(rare)}): {', '.join(rare) or 'none'}."])


@tool("What's next in a draft")
def draft_next(
        them: Team, us: Us = None, our_side: Literal["blue", "red"] = "blue",
        first_pick: Annotated[Literal["blue", "red"], Field(
            description="The side that starts the draft. Not always blue")] = "blue",
        so_far: Annotated[list[str] | None, Field(
            description='Every ban and pick so far, in order. "none" is a missed ban')] = None,
        played: Annotated[list[Played] | None, Field(
            description="Games of this series that are over, in order")] = None,
        disabled: Disabled = None
) -> str:
    """The next step of a live draft: what we should take or ban on our turn, or what they will probably do on theirs.

    Give the champions in order, bans and picks mixed: the turn order is fixed, so sides and actions follow from it.
    """
    m, a, b = live(), team_id(us), team_id(them)
    names = ["" if key(c) in ("", "none") else champion(c) for c in so_far or []]
    before, (edits, without) = played_games(played), left_out(disabled)
    locked, seen = [c for g in before for c in (*g.us, *g.them)], set()
    if len(names) > len(DRAFT_ORDER):
        raise ToolError(f"A draft has {len(DRAFT_ORDER)} bans and picks, not {len(names)}.")
    for c in filter(None, names):
        if c in seen or c in locked or c in edits.disabled:
            raise ToolError(f"{c} is in the draft twice." if c in seen
                            else f"{c} was picked in an earlier game, so it is gone." if c in locked
                            else f"{c} is in the draft, so it can't be disabled.")
        seen.add(c)
    order = draft_order(first_pick)
    d = api.draft(api.DraftRequest(
        us=a, them=b, us_side=our_side, first_side=first_pick, locked=locked, bans_before=[g.bans for g in before], edits=edits,
        actions=[api.Action(action=act, side=side, champion=c) for (act, side), c in zip(order, names)]))
    whose = {our_side: m.team_name(a), other(our_side): m.team_name(b)}
    out = [f"{whose['blue']} on blue against {whose['red']} on red, {first_pick} goes first.{without}"]
    for side, who in whose.items():
        picks, bans = ([c or "nobody" for turn, c in zip(order, names) if turn == (action, side)] or ["nothing yet"]
                       for action in ("pick", "ban"))
        out.append(f"- {who} picked {listed(picks)} and banned {listed(bans)}.")

    def who_plays(c: dict) -> str:
        return f"{c['champion']} for {c['player'] or 'their'} ({c['role']}, {count(c['player_games'], 'stage game')})"
    if turn := d["turn"]:
        step = f"Step {turn['seq']} of {len(DRAFT_ORDER)}"
        if turn["ours"]:
            out += ["", f"{step}: we {turn['action']}. Best first (how likely we are to pick it, how likely they are):",
                    *(f"- {who_plays(c)}: {pct(c['ours'])}, {pct(c['theirs'])}" for c in d["suggested"])]
        else:
            out += ["", f"{step}: they {turn['action']}. Most likely:",
                    *(f"- {who_plays(c)}: {pct(c['probability'])}" for c in d["predicted"])]
        out.append("The percentages come from what both teams did in earlier matches. They say nothing about who wins.")
    else:
        out += ["", "The draft is complete. Likely roles:"]
        for side, roles in d["roles"].items():
            in_order = sorted(roles.items(), key=lambda x: ROLES.index(x[1]))
            out.append(f"- {whose[side]}: " + ", ".join(f"{c} {role}" for c, role in in_order))
    free = [f"{p['player']} {sum(not c['gone'] for c in p['champions'])} of {len(p['champions'])}" if p["champions"]
            else f"{p['player']} unknown" for p in d["pools"]["them"]]
    return "\n".join([*out, "", f"Comfort champions still free for {m.team_name(b)}: {listed(free)}."])


@tool("A past series")
def past_series(
        team: Team, opponent: Annotated[str | None, Field(description="Only series against this team")] = None,
        date: Annotated[str | None, Field(description="YYYY-MM-DD. Leave it out for the latest one")] = None) -> str:
    """How a series that was played went: the score, who was pushed off their comfort champions in each game and how
    likely the model thought that was beforehand, and how many picks and bans it saw coming. Also lists the series
    around it."""
    live()
    a, rival = team_id(team), get_store().team_name(team_id(opponent)) if opponent else None
    rows = [r for r in api.series_list(a, limit=10_000) if not rival or r["teams"][1] == rival]
    if not rows:
        met = sorted({r["teams"][1] for r in api.series_list(a, limit=10_000)})
        raise ToolError(f"No series against {rival} in the data. They played {listed(met)}.")
    at = next((i for i, r in enumerate(rows) if not date or r["date"] == date), None)
    if at is None:
        raise ToolError(f"No series on {date}. The latest: {listed(r['date'] for r in rows[:8])}.")
    r = api.replay(rows[at]["series_id"])
    title = "{} {}-{} {}".format(rows[at]["teams"][0], *rows[at]["score"], rows[at]["teams"][1])
    out = [f"{title}, {r['event']}, {r['stage']}, {r['date']}."]
    for g in r["games"]:
        off = [f"{p['player']} on {p['champion']}" + (f" (expected {pct(p['said'])})" if p["said"] is not None else "")
               for p in g["played"] if p["off"]]
        order = "first" if g["first_side"] == g["winner"] else "second"
        out.append(f"- Game {g['number']}: {g[g['winner']]} won in {g['minutes']} minutes on {g['winner']}, "
                   f"picking {order}. Off comfort: {listed(off)}.")
    out += [f"Knowing only earlier matches, the model had {r['top5']} of the {r['actions']} real picks and bans in its "
            "top five. Expected is how often its simulations had that player off comfort in that game.", OFF_COMFORT]
    if near := [x for x in rows[max(0, at - 3):at + 6] if x is not rows[at]]:
        out += ["", "Other series:"]
        out += ["- {} {} {}-{} {}, {}".format(x["date"], x["teams"][0], *x["score"], x["teams"][1], x["event"])
                for x in near]
    return "\n".join(out)


@tool("Past meetings")
def past_meetings(
        them: Team, us: Us = None,
        season: Annotated[int | None, Field(description="A year. Leave it out for the latest season they met in")] = None
) -> str:
    """Every series two teams played against each other in a season, next to the plan the app would have made that
    morning: whom it would have gone after, and whether that player ended up off comfort."""
    live()
    r = api.past_meetings(team_id(us), team_id(them), season)
    if not r["meetings"]:
        raise ToolError(f"{r['us']} and {r['them']} have never met in a best of 3 or 5 in the data.")
    if season and season != r["season"]:
        raise ToolError(f"They didn't meet in {season}. Choose {listed(map(str, r['seasons']), 'or')}.")
    out = [f"{r['us']} against {r['them']} in {r['season']}, the latest series first. "
           "Each plan was made from the days before it."]
    for x in r["meetings"]:
        won, lost = x["score"]
        head = f"- {x['date']}, {x['stage']}: {'drew' if won == lost else 'won' if won > lost else 'lost'} {won}-{lost}."
        p = next((p for p in x["players"] if p["role"] == x["call"]), None)
        if not p:
            out.append(f"{head} No call, their pools weren't known yet.")
            continue
        games = [f"{g['champion']}{' (off comfort)' if g['off'] else ''}" for g in p["games"]]
        out.append(f"{head} The plan: go after {p['player']} ({p['role']}), off comfort in {pct(p['normal'])} of "
                   f"{game_range(x['late'])}, {pct(p['lean'])} if we lean in. {p['player']} played {listed(games)}. "
                   f"We took {sum(len(g['took']) for g in p['games'])} of their champions, "
                   f"about {p['took_normal']:.1f} is usual.")
    if (s := r["summary"]) and s["named"]["of"]:
        named, others = s["named"], s["others"]
        out += ["", f"The player it named was off comfort in {named['off']} of {named['of']} late games, "
                    f"and the plan expected about {whole(named['said'] * named['of'])}. "
                    f"For their other four players it was {others['off']} of {others['of']}."]
    return "\n".join([*out, "", "This is a look back, not a test: nobody drafted with the plan in hand. " + OFF_COMFORT])


@tool("How far to trust it", always_real=True)
def how_accurate() -> str:
    """How well the model did on real matches it had not seen, and what it can't do. Always from real matches, also in
    the demo. Use it when somebody asks whether to believe a number."""
    p, e = api.proof(), api.evidence()
    pick, ban, s, win = p["actions"]["pick"], p["actions"]["ban"], p["series"], p["winners"]

    def taken(record: dict) -> str:  # plain counts, for players who know about equally many champions
        none, _, two, _ = next(c["levels"] for c in record["counted"] if c["from"] == 9)
        return f"{pct(none['off'] / none['n'])} of the time with none of those taken and {pct(two['off'] / two['n'])} with two taken"
    return "\n".join([
        f"Tested on {p['games']} real LCS and LEC games from {p['start']} to {p['end']}, "
        "each predicted from earlier days only.",
        f"- The real pick was among its top five {pct(pick['model']['top5'])} of the time, "
        f"the real ban {pct(ban['model']['top5'])}. "
        "Naming the most popular champions for the roles that are still open manages "
        f"{pct(pick['popular_open']['top5'])} and {pct(ban['popular_open']['top5'])}.",
        f"- Over {s['series']} whole series, the players it thought safest were off comfort {pct(s['low_third'])} "
        f"of the time, the ones it thought most at risk {pct(s['high_third'])}.",
        "- The more of a player's champions the other team has taken, the more often they are off comfort. Counted over "
        f"{e['series']} series since {e['start']}, players who knew nine or ten champions were off comfort {taken(e)}.",
        f"- It held a second time, in {e['public']['series']} other series from Leaguepedia's public record: {taken(e['public'])}.",
        f"- It can't tell who wins: team strength alone calls {pct(win['strength']['accuracy'])} of games right, "
        f"with the draft added {pct(win['strength_and_draft']['accuracy'])}."])


def run() -> None:
    """Serve until the client hangs up. Only the protocol may use stdout, so anything printed earlier goes to stderr."""
    with redirect_stdout(sys.stderr):
        if DEMO and not INDEX_PATH.exists():
            demo.build()
        if SOURCE == "grid" and not INDEX_PATH.exists():
            sys.exit(f"There is no match data at {INDEX_PATH}.")
        Thread(target=live, daemon=True).start()  # connect at once, and have the model ready for the first question
    mcp.run()
