# Fearless

**Who can we run out of champions?** Fearless is a series planner for League of Legends coaches, built on the official
GRID match data. It is a Category 2 (LoL) entry for the Cloud9 x JetBrains *Sky's The Limit* 2026 hackathon.

In hard Fearless, every champion that gets picked is gone for the rest of the series, for both teams. What we pick in
game 1 decides what they have left in game 4. Keep picking from one player's pool and they end up on champions they
have barely played on stage.

Fearless plays the series out before it happens. For every opposing player it shows how often they'd be off their
comfort champions if we draft normally, if we lean on their pool, and if we go all in, and what that costs our own
players. The coach picks a target, and the choice becomes a plan for each game that they can change, print and draft from.

![The Plan page for Cloud9 against LYON: a chart of how often each LYON player ends up off comfort, the call to go after their top laner, and the start of the game-by-game plan](docs/img/plan.png)

## Try it

You need [uv](https://docs.astral.sh/uv/), which fetches Python 3.14 by itself. This starts the app on a made-up league
with ten invented teams, so it needs no match data:

```bash
uv run fearless demo
```

Then open http://localhost:8000.

### With the real matches

Everyone in the hackathon can get the GRID data. It has to stay outside this repository.

```bash
# 1. Get the data, next to this folder
git clone --filter=blob:none --sparse https://github.com/cloud9esports/stl-hackathon-2026-grid-starter.git
cd stl-hackathon-2026-grid-starter
git sparse-checkout set lol meta
cd ../<this folder>

# 2. Read 745 series into a local index and rerun every check (one to two minutes)
uv run fearless setup

# 3. Start the app
uv run fearless serve
```

If the data is somewhere else, set `STL_DATA_DIR` to its path.

## What a coach does with it

**Plan** is the first page. It ranks the opposing players by how much our drafting can change their series. Below that
is a sheet for each game: what we take, what we ban, and what every player still has. Click a champion to put it in the
plan and the whole series is simulated again. It prints on one page.

**Scout** is the opponent on two printed pages: three things that stand out, what each player can play, how they draft,
what changes as a series goes on, their side and pick order habits, and how they play the map next to the league average.

**Draft** follows the real thing, with either side picking first. Type three letters and press Enter. It says what they
are most likely to do next, what we should consider and why, and what each player has left. Finish a game and the plan
starts again from the champions that remain.

![The Draft page in game 3 of a series: both teams' actions on a timeline, suggestions with the player and stage games behind each one, and every player's remaining pool](docs/img/draft.png)

**Proof** shows how often all of this is right, and lets you replay any real series and compare each pick and ban with
what the app expected.

Match data ends in October 2026, so the LCS 2027 line-ups are typed in from public reports, each with its source. Click
any player to change a line-up or a champion pool, for example after scrims.

## Is it right?

We replayed all 439 complete LCS and LEC games of 2026, one match day at a time. For each day the app only knew what had
happened before it, and its weights were learned on 2025.

| Among the app's five best guesses | Fearless | Most popular champions |
|---|---|---|
| The champion they really picked | **49.9%** | 32.4% |
| The champion they really banned | **53.3%** | 43.9% |

- **Draining a pool works.** With under 15% of their usual pool gone, players were off comfort 29% of the time. With
  over 60% gone it was 57%. That compares 99 players with their own averages, so small pools don't create the effect.
- **The forecasts hold up.** Before each of 135 real series we simulated it, then checked who really ended up off
  comfort. Of the third of players it called safest, 14% did. Of the third it called most exposed, 58% did.

"Off comfort" means on a champion the player had played fewer than three times on stage.

![The Proof page: off-comfort rate by how much of the pool was gone, and forecasts against what happened](docs/img/proof.png)

**What it doesn't do.** It doesn't predict who wins. Knowing the draft barely improved on a plain team rating (64.2%
of winners right instead of 63.8%), so there is no win probability anywhere in the app. It also can't see scrims, solo
queue, or anything after October 13, 2026.

[METHODOLOGY.md](METHODOLOGY.md) has the full approach, every result, and the ideas we tested and dropped.

## How it's built

| Part | What it does |
|---|---|
| `index.py`, `roles.py` | Read the GRID feeds into a local SQLite file, including who played which role, which the feeds leave empty |
| `draft.py`, `train.py` | The draft model: how likely each available champion is to be picked or banned next. 25 weights a person can read |
| `simulate.py`, `planner.py` | Play out a whole series hundreds of times with Fearless locks, once for every way we could target them |
| `scouting.py` | The scouting report. It only calls something out if it's unlikely to be noise |
| `rosters.py`, `rosters_2027.json` | This season's line-ups with sources, plus whatever the coach changes |
| `backtest.py`, `winners.py` | Every number on the Proof page |
| `demo.py` | The made-up league for `fearless demo` and the tests |
| `api.py`, `web/` | FastAPI, and a React and TypeScript app without a component library |

The server keeps nothing about a coach's plan. Plans, line-up changes and notes on pools stay in the browser until the
coach saves them to a file.

```bash
uv run pytest                 # 38 tests need no match data, one more checks the real index
uv run fearless-backtest      # rerun the checks
uv run fearless-train         # learn the weights again
cd web && npm install && npm run dev    # work on the web app, with `fearless serve` running
```

`web/dist` is committed so the app runs without Node.

## JetBrains tools

- **JetBrains Air, in PyCharm.** The data pipeline, role inference and the first draft model and app were built on
  December 3 by Claude, running as an Air agent on the project open in PyCharm.
- **PyCharm 2026.3.** The repository is a PyCharm project. Open it and the shared run configurations are ready: the app,
  the demo, data setup, the backtest, training, the tests, the web build, the web dev server, and the app and web dev
  server together.
- **PyCharm and WebStorm inspections.** Run from the command line over the finished code. They found an unused
  variable, two parameters nothing read, a value that only existed if a loop ran, and seven places where several
  actions were squeezed into one expression. All of them are fixed.

The planner, the current model and the current web app were built on December 24 with Claude Code outside JetBrains
tools. [AI_SHOWCASE.md](AI_SHOWCASE.md) tells the whole story, including what the agent got wrong.

## Data and licences

The code is under the [MIT licence](LICENSE). The GRID match data isn't included and may only be used for this
hackathon. It's read from outside this repository, and the index built from it is ignored by git. What is committed is
code, screenshots, 25 model weights, and aggregate results in `results.json`. Because the data can't be hosted, a public
demo has to run on the made-up league.

2027 line-ups and one player's champion pool come from public reports, linked in `rosters_2027.json`.

Fearless isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially
involved in producing or managing Riot Games properties. Riot Games and all associated properties are trademarks or
registered trademarks of Riot Games, Inc. Champion portraits are loaded from Riot's Data Dragon.
