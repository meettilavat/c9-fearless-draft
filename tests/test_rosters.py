"""Line-ups and pools typed in from public reports, laid over the made-up league."""
import json

from fearless import rosters
from fearless.data import get_store
from fearless.draft import get_model


def reported(tmp_path, model, team, lineup, pools):
    path = tmp_path / "rosters.json"
    path.write_text(json.dumps({
        "season": "Next year", "checked": "2027-01-01",
        "teams": {team: {"status": "announced", "source": "https://example.com", "lineup": lineup}},
        "pools": {p: {"source": "https://example.com", "about": "", "games": games} for p, games in pools.items()}}))
    return rosters.with_reported_rosters(model, path)


def test_a_sourced_pool_is_combined_with_the_games_in_the_data(tmp_path):
    model = get_model(get_store())
    team = next(iter(model.lineup))
    player = model.lineup[team]["top"]
    name = model.player_name[player]
    most, *_, least = model.pool(player)
    more = sum(e.games for e in model.pool(player)) + 5
    m, info = reported(tmp_path, model, model.team_name(team), {"top": name},
                       {name: {most.champion: more, least.champion: 0, "Not A Champion": 9}})
    pool = m.player_pool[player]
    assert pool[most.champion].games == more  # the public count is higher
    assert pool[least.champion].games == least.games  # the data has more
    assert set(pool) == set(model.player_pool[player])  # nothing lost, nothing unknown added
    assert info[team]["returning"] == 1


def test_a_new_player_gets_only_the_sourced_pool(tmp_path):
    model = get_model(get_store())
    team = next(iter(model.lineup))
    m, info = reported(tmp_path, model, model.team_name(team), {"mid": "Somebody New"}, {"Somebody New": {"Ahri": 7, "Azir": 2}})
    pid = m.lineup[team]["mid"]
    assert pid == "new:Somebody New" and {c: e.games for c, e in m.player_pool[pid].items()} == {"Ahri": 7, "Azir": 2}
    assert m.pools(team, set())[2]["champions"] == [{"champion": "Ahri", "games": 7, "wins": 0, "gone": False}]
    assert info[team]["returning"] == 0


def test_games_in_another_role_dont_count(tmp_path):
    model = get_model(get_store())
    team = next(iter(model.lineup))
    name = model.player_name[model.lineup[team]["top"]]
    m, _ = reported(tmp_path, model, model.team_name(team), {"support": name}, {name: {"Leona": 4}})
    assert set(m.player_pool[model.lineup[team]["top"]]) == {"Leona"}
