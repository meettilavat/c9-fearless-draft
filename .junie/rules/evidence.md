# Numbers and claims

Coaches decide things with these numbers, so each one says what it is and has been checked.

## What we say

- **Off comfort** means on a champion the player has played fewer than three times on stage, or that hardly anybody
  plays in their role (see `comfort` in `draft.py`). Say "off comfort". Don't say "beaten", "weak" or "bad".
- Say where a number comes from: plans are simulated, drafts are predicted, scouting reports are counted from matches.
- We may say that players end up off comfort more often once their usual champions are gone, and that the other team's
  picks and bans do that. We measured both in real series.
- We may not say that it costs them gold or wins us games. We looked, and what we found is too weak to promise that. So
  there is no win probability anywhere, and there shouldn't be one.
- A player we know nothing about has an unknown pool. Say so and don't guess.

## When you change the model

This covers `index.py`, `roles.py`, `draft.py`, `train.py`, `simulate.py`, `planner.py` and `scouting.py`.

- Only learn from the past. The weights come from 2025, and every check in 2026 uses earlier days only. The factors for
  the percentages stop before Worlds, so that Worlds stays a test.
- Run `uv run fearless-backtest` and `uv run fearless-evidence` before and after, and compare `results.json` and
  `evidence.json`, or the files that end in `_public`. Without the licensed data they run on the public record.
- If a result moves, the README, METHODOLOGY.md and the Proof page have to say the same thing again.
- Split an average before you trust it: by league, side, pick order and game number. An average once hid that red
  picks first in more than half of the 2026 games.
- Section 6 of METHODOLOGY.md lists what we tried and dropped. Read it before you try something again, and add to it
  when an idea fails.
