# Fearless

**Who can we run out of champions?** Fearless is a series planner for League of Legends coaches, built on the official
GRID match data. It is a Category 2 (LoL) entry for the Cloud9 x JetBrains *Sky's The Limit* 2026 hackathon.

In hard Fearless, every champion that gets picked is gone for the rest of the series, for both teams. What we pick in
game 1 decides what they have left in game 4. Keep picking from one player's pool and they end up on champions they
have barely played on stage.

It happened to both teams when Cloud9 met LYON in the October playoffs. By game 4, thirty champions were gone. Cloud9's
top laner, Thanatos, had lost seven of 14 they were comfortable on. LYON's Dhokla had lost five of nine, and ended up on
Garen with one stage game behind them.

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

### In the browser, with nothing to install

The same demo also works without a server. The real simulator runs on the visitor's own device. The first plan can be read
right away, everything else follows after about 14 MB, and nothing a visitor enters leaves the device. This builds it into
`web/dist-demo`, which any host for plain files can serve:

```bash
cd web && npm ci && npm run build:demo && npm run preview:demo
```

### With the real matches

Everyone in the hackathon can get the GRID data. It has to stay outside this repository.

```bash
# 1. Get the data, next to this folder
git clone --filter=blob:none --sparse https://github.com/cloud9esports/stl-hackathon-2026-grid-starter.git
cd stl-hackathon-2026-grid-starter
git sparse-checkout set lol meta
cd ../<this folder>

# 2. Read 745 series into a local index and run the backtest (one to two minutes)
uv run fearless setup

# 3. Start the app
uv run fearless serve
```

If the data is somewhere else, set `STL_DATA_DIR` to its path.

## What a coach does with it

**Plan** is the first page. It ranks the opposing players by how much our drafting can change their series, and says
which of their champions to take first. Below that is a sheet for each game: what we take, what we ban, and what every
player still has. Click a champion to put it in the plan and the whole series is simulated again. It prints on one page.

**Practice** turns the question around: what should our own players learn? Fearless lets the opponent go after each of
them, gives that player one new champion and plays the series again. The champion that helps most usually isn't the one
everybody wants, because that one gets banned or picked first.

![The Practice page for Cloud9 against LYON: how often each of our players would end up off comfort if LYON went after them, and what one new champion would change](docs/img/practice.png)

**Scout** is the opponent on two printed pages: three things that stand out, what each player can play, how they draft,
what changes as a series goes on, their side and pick order habits, and how they play the map next to the league average.

**Draft** follows the real thing, with either side picking first. Type three letters and press Enter. It says what they
are most likely to do next, what we should consider and why, and what each player has left. It remembers what both teams
banned earlier in the series, because teams often repeat a ban. Finish a game and the plan starts again from the champions
that remain.

![The Draft page in game 3 of a series: both teams' actions on a timeline, suggestions with the player and stage games behind each one, and every player's remaining pool](docs/img/draft.png)

**Watch a series** draft itself, from the Draft page. Before every pick and ban the app shows its five best guesses, then
the real one lands. After each draft it plans the next game: whom to go after, what to take, who on our side is running
low. It reads GRID's match events one at a time, the way they arrive during a match. That has been tested on 728 recorded
series, not yet on a live one.

![Watching the October playoffs: the draft so far, the app's five best guesses for the next pick, and what every player has left](docs/img/watch.png)

**Proof** shows how often all of this is right. You can replay any real series and compare each pick and ban with what the
app expected, or choose two teams and see what the plan would have said before each of their series.

**Pools come from where coaches keep them.** Paste them straight from Google Sheets, Excel or a chat. Fearless shows what
it read and what would change before anything does, and one click takes it back. A plan travels as a link. It sits in the
part of the address that browsers don't send to a server, and opening one never overwrites your own work without telling
you. Anyone with the link can see the pools in it.

Match data ends in October 2026, so the LCS 2027 line-ups are typed in from public reports, and so are the pools of ten
players who are new to these leagues or changed roles. Each one has its source. Click any player to change a line-up or a
champion pool, for example after scrims.

## Is it right?

We replayed all 439 complete LCS and LEC games of 2026, one match day at a time. For each day the app only knew what had
happened before it, and its weights were learned on 2025.

| Among the app's five best guesses | Fearless | Most popular champions |
|---|---|---|
| The champion they really picked | **50.0%** | 32.4% |
| The champion they really banned | **55.5%** | 43.9% |

- **Taking a player's champions works.** In 475 real series, players were off comfort 32% of the time when the other team
  had taken none of their champions, and 52% after it had taken two. That compares 209 players with their own averages, so
  small pools don't create the effect. Taking champions they don't play made no difference.
- **The forecasts hold up.** Before each of 136 real series we simulated it, then checked who really ended up off
  comfort. Of the third of players it called safest, 14% did. Of the third it called most exposed, 57% did.
- **So do the plan's calls.** We made the plan before every best of three and five since March 2025. It said the player it
  singled out would be off comfort in 49% of late games. It was 48%.

"Off comfort" means on a champion the player had played fewer than three times on stage.

![The Proof page: off-comfort rate by how much of the pool was gone, and forecasts against what happened](docs/img/proof.png)

**What it doesn't do.** It doesn't predict who wins. Knowing the draft barely improved on a plain team rating (64.2%
of winners right instead of 63.8%), so there is no win probability anywhere in the app. It also can't see scrims, solo
queue, or anything after October 13, 2026. And no team has used a plan in a real match yet. What lost champions do to a
player is measured. How many more a team takes by following the plan is a simulation.

[METHODOLOGY.md](METHODOLOGY.md) has the full approach, every result, and the ideas we tested and dropped.

## How it's built

| Part | What it does |
|---|---|
| `index.py`, `roles.py` | Read the GRID feeds into a local SQLite file, including who played which role, which the feeds leave empty |
| `draft.py`, `train.py` | The draft model: how likely each available champion is to be picked or banned next. 29 weights a person can read |
| `simulate.py`, `planner.py` | Play out the whole series 2,000 times for every way we could target them, with Fearless locks. A plan is about two million simulated picks and bans, in under a second |
| `practice.py` | What one pick is worth, and what each of our players should learn |
| `scouting.py` | The scouting report. It only calls something out if it's unlikely to be noise |
| `follow.py` | Reads a match event by event, guesses each pick and ban, and plans the next game after every draft |
| `rosters.py`, `rosters_2027.json` | This season's line-ups and new players' pools with sources, plus whatever the coach changes |
| `backtest.py`, `evidence.py`, `meetings.py`, `winners.py` | Every number on the Proof page |
| `demo.py` | The made-up league for `fearless demo` and the tests |
| `api.py`, `web/` | FastAPI, and a React and TypeScript app without a component library |
| `web/src/demo/`, `web/scripts/` | The demo in the browser: the same Python in a web worker, through Pyodide |
| `mcp_server.py` | The same engine as an MCP server, for Junie, Air and other AI tools |

The server keeps nothing about a coach's plan. Plans, line-up changes and notes on pools stay in the browser until the
coach saves them to a file.

```bash
uv run pytest                 # 138 tests need no match data, two more check the real index
uv run fearless-backtest      # play 2026 back again
uv run fearless-evidence      # measure again what the other team's picks do to a player
uv run fearless-train         # learn the weights again
cd web && npm ci && npm test  # 83 tests for the web app
npm run dev                   # work on the web app, with `fearless serve` running
```

`web/dist` is committed so the app runs without Node.

## JetBrains tools

- **JetBrains Air, in PyCharm.** The data pipeline, role inference and the first draft model and app were built on
  December 3 by Claude, running as an Air agent on the project open in PyCharm.
- **PyCharm 2026.3.** The repository is a PyCharm project. Open it and 15 run configurations are ready: the app, the
  demo, data setup, the backtest, training, every group of tests, the web builds and the dev servers. Two data sources
  come with it, the match index and the made-up league. [sql/scouting.sql](sql/scouting.sql) has questions to ask them.
- **HTTP Client.** `requests/` has a request for every endpoint. The 14 in [requests/api.http](requests/api.http) also
  check the answers. JetBrains' command-line client runs them on GitHub after every push, and all 15 checks pass. They
  pass on real matches too.
- **PyCharm and WebStorm inspections.** Run from the command line over the finished code, twice. They found four values
  that might not exist by the time something reads them, two parameters nothing read, an unused variable and an unused
  import, and seven places where several actions were squeezed into one expression. All of them are fixed.
- **Qodana.** Repeats PyCharm's part on GitHub after every push, set up in `qodana.yaml`. The first run, on December 24,
  went through 115 checks and found no errors or warnings, only 27 remarks on style.
- **Junie and Air.** [AGENTS.md](AGENTS.md) and `.junie/` tell an agent how this project works and what the data licence
  forbids. The app is an MCP server too (`uv run fearless mcp`), so an agent can ask "Who on LYON can we run out of
  champions?" and gets the Plan page's answer. It's set up for Junie and for Air's cloud tasks.

The planner, the current model and the current web app were built on December 24 with Claude Code outside JetBrains
tools. [AI_SHOWCASE.md](AI_SHOWCASE.md) tells the whole story, including what the agent got wrong.

## Data and licences

The code is under the [MIT licence](LICENSE). The GRID match data isn't included and may only be used for this
hackathon. It's read from outside this repository, and the index built from it is ignored by git. What is committed is
code, screenshots, 29 model weights, and aggregate results in `results.json` and `evidence.json`. Because the data can't
be hosted, a public demo has to run on the made-up league.

The 2027 line-ups come from public reports and ten players' champion pools from gol.gg, all linked in
`rosters_2027.json`.

Fearless isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially
involved in producing or managing Riot Games properties. Riot Games and all associated properties are trademarks or
registered trademarks of Riot Games, Inc. Champion portraits are loaded from Riot's Data Dragon.
