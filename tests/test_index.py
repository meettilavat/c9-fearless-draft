"""Tests use synthetic feeds only: the licensed GRID data never enters the repo."""
import json
from compression import zstd

from fearless.index import extract_series
from fearless.roles import PlayerGame, infer_roles


def _event(etype, game_id, seq, team, champ, full=False):
    da = {"id": f"draft-action-{seq}", "sequenceNumber": seq, "type": "pick" if "picked" in etype else "ban",
          "drafter": {"id": team, "type": "team"}, "draftable": {"id": champ, "type": "character", "name": champ}}
    return {"type": etype, "includesFullState": full,
            "seriesStateDelta": {"games": [{"id": game_id, "draftActions": [da]}]}}


def test_extract_series_applies_undo(tmp_path):
    path = tmp_path / "events_123_grid.jsonl.zst"
    lines = [
        {"events": [{"type": "grid-started-feed", "includesFullState": True,
                     "seriesState": {"format": "best-of-3", "games": []}}]},
        {"events": [_event("team-banned-character", "g1", 1, "A", "Vi")]},
        {"events": [_event("team-picked-character", "g1", 7, "A", "Azir")]},
        {"events": [_event("team-!picked-character", "g1", 7, "A", "Azir")]},
        {"events": [_event("team-picked-character", "g1", 7, "A", "Ahri")]},
    ]
    with zstd.open(path, "wt", encoding="utf-8") as f:
        f.writelines(json.dumps(line) + "\n" for line in lines)
    res = extract_series(str(path))
    sid, fmt, actions = res["series_id"], res["format"], res["drafts"]
    assert (sid, fmt) == ("123", "best-of-3")
    assert sorted(actions) == [("g1", 1, "ban", "A", "Vi", "Vi"), ("g1", 7, "pick", "A", "Ahri", "Ahri")]


def _team(game, quests, champs=("Gnar", "Vi", "Azir", "Jinx", "Rell")):
    # stats: jungler farms camps, support farms almost no lane minions
    farm = [(5, 250), (200, 20), (10, 300), (8, 320), (0, 30)]
    return [PlayerGame(game, "T", f"p{i}", champs[i], n, m, quests[i]) for i, (n, m) in enumerate(farm)]


def test_infer_roles_uses_quests_and_stats():
    labelled = _team("g1", ["top", "jungle", "mid", None, "support"])
    unlabelled = _team("g2", [None] * 5)
    roles = infer_roles(labelled + unlabelled)
    expected = ["top", "jungle", "mid", "bot", "support"]
    assert [roles[("g1", f"p{i}")] for i in range(5)] == expected
    assert [roles[("g2", f"p{i}")] for i in range(5)] == expected
