"""The MCP server, spoken to the way an IDE does it: a process of its own, over stdin and stdout."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest
from anyio.from_thread import start_blocking_portal
from mcp import Client, StdioServerParameters

from fearless import api, config, mcp_server
from fearless.data import DRAFT_ORDER

SERVER = [sys.executable, "-m", "fearless.cli", "mcp", "--demo"]


@pytest.fixture(scope="module")
def client():
    server = StdioServerParameters(command=SERVER[0], args=SERVER[1:], env=dict(os.environ))
    with start_blocking_portal() as portal, portal.wrap_async_context_manager(Client(server)) as connected:
        yield lambda method, *args: portal.call(getattr(connected, method), *args)


@pytest.fixture(scope="module")
def ask(client):
    def call(tool: str, refused: bool = False, **arguments) -> str:
        answer = client("call_tool", tool, arguments)
        assert answer.is_error == refused, answer.content
        return answer.content[0].text
    return call


@pytest.fixture(scope="module")
def foxes() -> str:
    """Our own team in the made-up league, when an agent doesn't name one."""
    return api.meta()["us"]


@pytest.fixture(scope="module")
def kestrel() -> str:
    return next(t["id"] for t in api.meta()["teams"] if t["name"] == "Kestrel Point")


@pytest.fixture(scope="module")
def plan(foxes, kestrel):
    """The same question, asked the way the web app does it."""
    return api.series_plan(api.PlanRequest(us=foxes, them=kestrel))


def test_agents_can_tell_what_each_tool_is_for(client):
    tools = {t.name: t for t in client("list_tools").tools}
    offered = {"list_teams", "league_overview", "plan_series", "what_to_practice", "scout_team", "player_pool", "draft_next",
               "past_series", "past_meetings", "how_accurate"}
    assert offered <= set(tools)
    for t in tools.values():
        assert t.title and len(t.description) > 60 and t.annotations.read_only_hint, t.name
        for name, parameter in t.input_schema["properties"].items():
            assert "description" in parameter or "enum" in parameter, f"{t.name}: {name}"


def test_whom_to_run_out_of_champions_and_what_to_take(ask, plan):
    text, best = ask("plan_series", them="kestrel"), plan["targets"][0]
    names = {p["role"]: p["player"] for p in plan["teams"][1]["players"]}
    often = mcp_server.pct(best["lean"])
    assert f"Best target: {names[best['role']]} ({best['role']}). {often} of games 3 to 5 off comfort" in text
    board = plan["boards"][f"{best['role']}:lean"]
    order = [c["champion"] for c in best["order"]]
    assert f"if it's gone the next one: {', '.join(order[:6])}" in text
    for game in range(5):  # the champions and numbers are the ones the app shows
        line = next(x for x in text.splitlines() if x.startswith(f"- Game {game + 1}:"))
        assert [c for c, _ in board["take"][game]] == [order[game]] and f"Take {order[game]}" in line
        assert f"Ban {mcp_server.shares(board['ban'][game])}" in line
    assert "Simulated" in text and "Off comfort means" in text and text.endswith(mcp_server.MADE_UP)
    assert f" of games 3 to 5 off comfort if it goes to game 5, instead of {mcp_server.pct(best['normal'])}." in text and ("The price: " in text) == bool(best["cost"]["lean"])
    seen = api.what_if_they_see_it_coming(api.CounterRequest(us=plan["teams"][0]["id"], them=plan["teams"][1]["id"], role=best["role"]))
    assert f"\nIf the other team sees it coming and uses its first pick on one of {names[best['role']]}'s champions from game 3 on, the {often} drops to " in text
    assert f"Then go after {names[seen['next']['role']]}: off comfort {mcp_server.pct(seen['next']['off'])} of the time in games 4 and 5" in text


def test_what_is_left_if_they_see_it_coming():
    aim, names = {"role": "mid", "normal": 0.4, "lean": 0.8}, {"mid": "Goblet", "top": "Fiddle"}
    then = {"role": "top", "from": 3, "normal": 0.3, "off": 0.55}

    def say(answered, late=(2, 3), then=then):
        return mcp_server.if_they_see_it({"strength": "lean", "from": late[0], "answered": answered, "next": then}, aim, list(late), names)
    assert say(0.12) == ("If the other team sees it coming and uses its first pick on one of Goblet's champions from game 2 on, the 80% drops to 12%. "
                         "Then go after Fiddle: off comfort 55% of the time in game 3, instead of 30%.")
    assert say(0.59, then=None).endswith("from game 2 on, the 80% drops to 59%.")
    assert say(0.61) == "Even if the other team sees it coming and uses its first pick on one of Goblet's champions from game 2 on, it's still 61%."
    assert say(0.1, late=(3,), then=None) == "If the other team sees it coming and uses its first pick on one of Goblet's champions, the 80% drops to 10%."


def test_a_series_that_has_started(ask):
    five, other_five = ["cho gath", "vi", "ahri", "MF", "nami"], ["ksante", "Lee", "azir", "jinx", "rell"]
    text = ask("plan_series", them="Kestrel Point", us="fox", played=[{"us": five, "them": other_five}],
               target="bot", how_hard="all in", picks_first="them", our_plan=[{"game": 2, "pick": ["draven"]}])
    assert "before game 2" in text and "Go after: Dumpling (bot)" in text and "- Game 1:" not in text
    assert "Take Draven." in text.split("- Game 2:")[1].splitlines()[0], "what the coach plans is what we take"
    assert not any(c in text for c in ("Miss Fortune", "Jinx", "Picking first")), "gone, and the order is known"


@pytest.mark.parametrize(("name", "meant"), [
    ("ksante", "K'Sante"), ("K’Sante", "K'Sante"), ("mf", "Miss Fortune"), ("lb", "LeBlanc"), ("jarvan", "Jarvan IV"),
    ("mundo", None)])
def test_champions_in_any_spelling(name, meant):
    if meant:
        assert mcp_server.champion(name) == meant
    else:
        with pytest.raises(mcp_server.ToolError, match="leave it out"):  # nobody plays Dr. Mundo in the made-up league
            mcp_server.champion(name)


def test_rounds_like_the_web_app():
    assert [mcp_server.pct(x) for x in (0.625, 0.385, 0.62, 0.0949, 0.06, 0)] == ["63%", "39%", "62%", "9.5%", "6.0%", "0%"]


def test_short_team_names():
    names = {"1": ["Cloud9 Kia"], "2": ["Team Liquid Alienware", "Team Liquid"], "3": ["LEVIATÁN"],
             "4": ["100 Thieves"], "5": ["Team Vitality"], "6": ["Karmine Corp"], "7": ["Karmine Corp Blue"],
             "8": ["Dplus KIA"]}
    wanted = {"C9": "1", "cloud 9": "1", "TL": "2", "liquid": "2", "leviatan": "3", "100t": "4", "vit": "5",
              "KC": "6", "kcb": "7", "dk": "8"}
    assert {q: mcp_server.find("team", q, names) for q in wanted} == wanted
    for unclear, answer in (("kia", "Cloud9 Kia or Dplus KIA"), ("Cluod9", "The closest: Cloud9 Kia"),
                            ("?", "no team called")):
        with pytest.raises(mcp_server.ToolError, match=answer):
            mcp_server.find("team", unclear, names)


def test_mistakes_get_an_answer_that_helps(ask):
    for answer, tool, question in (
            ("The closest: Kestrel Point", "scout_team", {"team": "Kestral Pt"}),
            ("Acorn doesn't play for Kestrel Point. Choose ", "plan_series", {"them": "kestrel", "target": "acorn"}),
            ("two different teams", "plan_series", {"them": "fox", "us": "fox"}),
            ("Azir is in the draft twice", "draft_next", {"them": "kestrel", "so_far": ["Azir", "azir"]}),
            ("Azir was picked in an earlier game", "draft_next",
             {"them": "kestrel", "so_far": ["Azir"], "played": [{"us": ["azir"], "them": []}]}),
            ("They didn't meet in 1999. Choose 20", "past_meetings", {"them": "kestrel", "season": 1999}),
            ("No series on 1999-01-01. The latest: 2026-", "past_series", {"team": "kestrel", "date": "1999-01-01"})):
        assert answer in ask(tool, refused=True, **question)


def test_teams_repeat_their_bans(ask):
    """What was banned in the game before is passed on: it makes the same ban more likely."""
    def chances(**bans) -> dict[str, float]:
        text = ask("draft_next", them="kestrel", our_side="red", first_pick="blue", played=[{"us": [], "them": [], **bans}])
        return {champion: float(percent) for champion, percent in re.findall(r"^- (.+?) for .*: ([\d.]+)%$", text, re.M)}
    normal = chances()
    *_, last = normal
    assert chances(their_bans=[last, "none"])[last] > normal[last]


def test_the_whole_league(ask, foxes, kestrel):
    text = ask("league_overview", best_of=3)
    lines = [x for x in text.splitlines() if x.startswith("- ")]
    row = api.league_row(api.LeagueRow(us=foxes, them=kestrel, best_of=3))
    top, take = row["targets"][0], ", then ".join(row["take"])
    assert f"- Kestrel Point: {top['player']} ({top['role']}), {mcp_server.pct(top['lean'])}, or {mcp_server.pct(top['normal'])}. Take {take}." in lines
    often = [float(x) for x in re.findall(r"\), ([\d.]+)%, or", text)]
    assert len(lines) == len(often) == 9 and often == sorted(often, reverse=True)
    us = api.our_own_row(api.LeagueRequest(us=foxes, best_of=3))["players"][0]
    assert f"{us['player']} ({us['role']}) is the most exposed: off comfort {mcp_server.pct(us['lean'])}" in text
    one = api.league_row(api.LeagueRow(us=foxes, them=kestrel, best_of=1))["take"]
    assert f"Take {mcp_server.listed(one, 'or')}." in ask("league_overview", best_of=1), "one game has room for one of them"
    text = ask("league_overview", best_of=1, disabled=[one[0].lower()])
    assert f"Neither team can pick or ban {one[0]}." in text and text.count(one[0]) == 1


def test_what_to_practice(ask, foxes, kestrel):
    asked, text = api.what_to_practice(api.PlanRequest(us=foxes, them=kestrel)), ask("what_to_practice", them="kestrel")
    for p in asked["players"]:
        line = next(x for x in text.splitlines() if x.startswith(f"- {p['player']} ({p['role']}, "))
        assert mcp_server.pct(p["now"]) in line and all(c["champion"] in line for c in p["learn"][:3])
    first = asked["players"][0]
    assert f"Start with {first['learn'][0]['champion']} for {first['player']}" in text and "noise" in text


def test_disabled_champions_are_out_for_both_teams(ask, plan):
    """The server can't see the list a coach keeps in the app, so an agent passes it on."""
    best = plan["boards"][f"{plan['targets'][0]['role']}:lean"]["take"][1][0][0]  # what we would take from them in game 2
    text = ask("plan_series", them="kestrel", disabled=[best.lower()])
    assert best in ask("plan_series", them="kestrel") and f"Neither team can pick or ban {best}." in text and text.count(best) == 1
    learn = re.search(r"Start with (.+?) for ", ask("what_to_practice", them="kestrel"))[1]
    text = ask("what_to_practice", them="kestrel", disabled=[learn])
    assert f"Neither team can pick or ban {learn}." in text and text.count(learn) == 1
    likely = re.findall(r"^- (.+?) for .*%$", ask("draft_next", them="kestrel", our_side="red"), re.M)
    left = re.findall(r"^- (.+?) for .*%$", ask("draft_next", them="kestrel", our_side="red", disabled=likely[:2]), re.M)
    assert likely[2:] == left[:4] and not {*likely[:2]} & {*left}
    assert f"{best} is in the draft, so it can't be disabled" in ask(
        "draft_next", refused=True, them="kestrel", so_far=[best], disabled=[best])


def test_past_meetings_of_two_teams(ask, foxes, kestrel):
    seen, text = api.past_meetings(foxes, kestrel), ask("past_meetings", them="kestrel")
    assert text.count("- 20") == len(seen["meetings"]) and f"in {seen['season']}" in text
    named = seen["summary"]["named"]
    assert f"in {named['off']} of {named['of']} late games" in text and "not a test" in text


def test_a_draft_step_by_step(ask):
    first = ask("draft_next", them="kestrel", our_side="red", first_pick="red")
    assert "Step 1 of 20: we ban." in first
    second = ask("draft_next", them="kestrel", our_side="red", first_pick="red", so_far=["none"])
    assert "Copper Foxes picked nothing yet and banned nobody." in second
    assert "Step 2 of 20: they ban. Most likely:" in second
    whole = [c["name"] for c in api.meta()["champions"]][:len(DRAFT_ORDER)]
    assert "The draft is complete" in ask("draft_next", them="kestrel", so_far=whole)
    assert "20 bans and picks, not 21" in ask("draft_next", refused=True, them="kestrel", so_far=[*whole, "none"])


def test_scouting_a_team_a_player_and_a_past_series(ask):
    teams = ask("list_teams")
    assert teams.count("Demo League") == 10 and "- Kestrel Point (Demo League, " in teams
    report = ask("scout_team", team="kestrel", last=20)
    assert all(player in report for player in ("Compass (top)", "Fennel (support)")) and "They ban " in report
    assert "stage games in the data, most at top" in ask("player_pool", player="compass")
    series = ask("past_series", team="kestrel", opponent="fox")
    assert series.startswith("Kestrel Point ") and "- Game 1: " in series and "in its top five" in series


def test_how_accurate_is_about_real_matches_even_in_the_demo(ask):
    text = ask("how_accurate")
    assert f"{api.proof()['games']} real LCS and LEC games" in text and mcp_server.MADE_UP not in text
    assert f"in {api.evidence()['public']['series']} other series" in text


def talk(server: list[str], env: dict[str, str], tool: str, **arguments) -> str:
    """Starts a server the way an IDE does, asks one thing and hangs up. Everything it prints has to be an answer."""
    hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
    messages = [{"id": 1, "method": "initialize", "params": hello}, {"method": "notifications/initialized"},
                {"id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}]
    with subprocess.Popen(server, env=env, encoding="utf-8",
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        process.stdin.writelines(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
        process.stdin.flush()
        answers = [json.loads(process.stdout.readline()) for _ in range(2)]
        rest, _ = process.communicate(timeout=30)  # hangs up, and the server stops by itself
    assert [a["id"] for a in answers] == [1, 2] and rest == "" and process.returncode == 0
    return answers[1]["result"]["content"][0]["text"]


def test_a_first_start_builds_the_league_and_keeps_stdout_for_the_protocol(tmp_path):
    index = tmp_path / "new.sqlite"
    assert "Kestrel Point" in talk(SERVER, {**os.environ, "FEARLESS_INDEX": str(index)}, "list_teams") and index.exists()


def test_a_fresh_clone_knows_real_teams(tmp_path):
    """Only what git has, and no data folder: somebody clones the repository and asks their IDE's agent about LYON."""
    shutil.copytree(config.PACKAGE, tmp_path / "src" / "fearless", ignore=shutil.ignore_patterns("__pycache__"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("FEARLESS_")} | {"PYTHONPATH": str(tmp_path / "src")}
    text = talk([sys.executable, "-m", "fearless.cli", "mcp"], env, "list_teams", league="lcs")
    assert "- LYON (LCS, " in text and "- Cloud9 (LCS, " in text and mcp_server.PUBLIC in text
    assert (tmp_path / "data" / "public.sqlite").exists()
