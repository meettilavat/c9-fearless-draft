# Fearless, for coding agents

Fearless plans League of Legends series under hard Fearless rules: a champion either team picks is gone for both teams
for the rest of the series. One question holds it together: **who can we run out of champions?** New work helps to
answer it, or makes the answer easier to believe or use. [README.md](README.md) says what the app does,
[METHODOLOGY.md](METHODOLOGY.md) how it works, how it was checked and which ideas didn't work out.

## Two sources of matches, and they never mix

- **The public record** ships with the app: `src/fearless/leaguepedia.tsv.gz`, from Leaguepedia under CC BY-SA 3.0. Keep
  `leaguepedia.txt` next to it, which names the source and what we changed. Players' real names stay out.
- **The GRID data** is licensed and lives outside this repository (`STL_DATA_DIR`, by default
  `../stl-hackathon-2026-grid-starter`). What the app builds from it goes to `data/`, which git ignores. Don't commit,
  upload or copy either one, and don't put rows of it in a file that git tracks.
- No table, model or result has games of both. Comparing their totals is fine, and so are charts and screenshots. Look
  at `git status` before you propose a commit.
- Tests and examples use the made-up league from `demo.py`, never a real player's numbers. Only the tests of the shipped
  file look at real matches.
- Leave `LICENSE` as it is.

## What each part does

| Part | What it does |
|---|---|
| `leaguepedia.py`, `index.py`, `roles.py` | Turn the public record or the GRID feeds into a local SQLite file, including who played which role |
| `data.py`, `config.py` | The matches in memory, and where they come from |
| `draft.py`, `train.py` | The draft model: how likely each available champion is to be picked or banned next, with 21 weights a person can read |
| `simulate.py`, `planner.py` | Play out the whole series for every way we could target them, and turn the best one into a plan |
| `counter.py`, `lookahead.py` | What is left of a plan if they see it coming, and what one pick or ban does to the rest of the series |
| `practice.py`, `league.py` | What each of our players should learn, and where every team in the league would break |
| `scouting.py` | The scouting report. It only calls something out if it's unlikely to be noise |
| `follow.py` | Reads a match event by event, guesses each pick and ban, and plans the next game after every draft |
| `rosters.py`, `rosters_2027.json` | This season's line-ups and new players' pools with sources, plus whatever the coach changes |
| `backtest.py`, `evidence.py`, `parts.py`, `meetings.py`, `winners.py`, `walk.py` | Every number on the Proof page, each day predicted from earlier ones |
| `demo.py` | The made-up league for the tests and examples |
| `api.py`, `cli.py`, `mcp_server.py` | The HTTP API, the `fearless` command and the MCP server |
| `web/src/pages/`, `web/src/parts/`, `web/src/lib/` | The React app: its pages, what they share, and everything without a screen |
| `web/src/demo/`, `web/scripts/` | The demo in the browser: the same Python in a web worker, through Pyodide |

## Commands

| To | Run |
|---|---|
| Start the app on the public record | `uv run fearless demo`, then open http://localhost:8000 |
| Get the matches played since | `uv run fearless update` |
| Start it on the licensed data | `uv run fearless setup` once, then `uv run fearless serve` |
| Test the engine, the API and the project files | `uv run pytest` |
| Check, test and build the web app | `npm ci`, `npm run lint`, `npm test` and `npm run build` in `web/` |
| Build the demo that runs in the browser | `npm run build:demo`, then `npm run preview:demo`, both in `web/` |
| See changes to the web app at once | `npm run dev` in `web/` with the app running, then open http://localhost:5173 |
| Try the API | the requests in `requests/` |
| Rerun every check on real matches | `uv run fearless-backtest`, then `uv run fearless-evidence` |

## Before you change something

- The app, its printed pages and the MCP server all get their numbers from the functions in `api.py`. Don't work out a
  number a second time.
- The server writes nothing about a coach to disk. Plans, line-up changes and notes on pools stay in the browser and
  come along with each request.
- `results.json`, `evidence.json` and `weights.json` are written by `fearless-backtest`, `fearless-evidence` and
  `fearless-train`, and so are the same files for the public record, which end in `_public`. Don't edit them by hand.
- `web/dist` is committed, so the app runs without Node. After a change in `web/`, build it and keep the result.
- The browser demo runs the same Python on the visitor's device, without a server and without threads. The only packages
  there are numpy and FastAPI, so `api.py` and what it imports can't need more. See `web/src/demo/bridge.py`.
- A new endpoint gets a request in `requests/api.http`, or in `requests/follow.http` if it streams. A test looks for it.
- Anything that shows a number or changes the model: read [.junie/rules/evidence.md](.junie/rules/evidence.md) first.
- Anything in `web/`: read [.junie/rules/web.md](.junie/rules/web.md) first.
- Ask before you add a dependency.

## Before you call it done

- `uv run pytest` passes. A fix comes with a test that failed without it.
- For the web app: lint, tests and build pass, and you looked at the page 1440, 1200 and 390 pixels wide.
- Say what you didn't check.

## Ask Fearless itself

`uv run fearless mcp` is an MCP server. It answers questions like "Who on LYON can we run out of champions, and what
do we take in game 1?" with the app's own numbers. Without the licensed data it answers from the public record and says
so. With it, the answers also reach whoever runs the agent's model, so a tool gives totals and short lists and never raw
rows.

- Junie finds it in `.junie/mcp/mcp.json`, also inside Air. Claude Code and Air's cloud tasks find it in `.mcp.json`.
- Other agents of Air inside an IDE get their servers from your own settings. Open Settings | AI | Air | MCP Servers,
  click Edit MCPs and add:

  ```json
  {
    "mcpServers": {
      "fearless": {
        "command": "uv",
        "args": ["--directory", "<path to this folder, with />", "run", "python", "-m", "fearless.cli", "mcp"]
      }
    }
  }
  ```

Keep `python -m fearless.cli` in these files. On Windows, a running `fearless.exe` stops uv from updating the project.
To add a tool, read the top of `src/fearless/mcp_server.py`.
