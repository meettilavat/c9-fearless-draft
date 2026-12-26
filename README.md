# Fearless

**Who can we run out of champions?** Fearless is a series planner for League of Legends coaches. It plays your next best
of five out before it starts, shows which opponent you can run out of champions, and says what to take in each game.

[Try it in your browser](https://meettilavat.github.io/c9-fearless-draft/), with real teams and nothing to install.

![The Plan page for Cloud9 against LYON: a chart of how often each LYON player ends up off comfort, the call to go after their top laner Naak Nako, what is left of it if LYON sees it coming, and the start of the game-by-game plan](docs/img/plan.png)

In hard Fearless, every champion that gets picked is gone for the rest of the series, for both teams. At Worlds in
October 2026, Cloud9 went to game 5 against Karmine Corp. Blaber had come with 13 jungle champions they'd played three
or more times on stage since January 2025. After four games, six of them were left. Karmine Corp banned four of those
and picked the fifth, and Blaber ended up on Lillia, with two stage games.

We call that **off comfort**: on a champion with fewer than three stage games, or on one that hardly anybody plays in
their role. Bans push a player there for one game. Picks do it for the rest of the series, and we see no sign that
anybody aims those yet. In real series, the player who is hit hardest loses no more champions than in drafts that aim at
nobody.

Fearless does aim. For every opposing player it shows how often they'd be off comfort late in the series if we draft as
usual, if we take one of their champions in every game and ban another from game 3 on, and if we go all in, and what
that costs our own players. The coach picks a target, and the choice becomes a plan for each game that they can change,
print and draft from.

This is an entry for Category 2 (LoL) of the Cloud9 x JetBrains *Sky's The Limit* 2026 hackathon.

## Try it

**In the browser.** [The demo](https://meettilavat.github.io/c9-fearless-draft/) runs the real simulator on your own
device. The first plan can be read right away, everything else follows after about 16 MB, and what you enter stays on
the device.

**On your computer.** You need [uv](https://docs.astral.sh/uv/), which fetches the right Python by itself:

```bash
uv run fearless demo
```

Then open http://localhost:8000. The app comes with 5,796 real pro games, from January 2025 to November 2026, and
`uv run fearless update` adds the ones played since.

**With the official match data.** Everyone in the hackathon can get the GRID data, which also has gold, times and
recorded match feeds. It has to stay outside this repository.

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

**Plan** ranks the other team's players by how much our drafting can change their series. Against LYON, Naak Nako comes
first: off comfort in 39% of games 3 to 5 if we draft as usual, in 62% if we lean in, in 82% if we go all in. Below that
is a sheet for each game with what we take, what we ban and what every player still has. Click a champion to put it in
the plan, and the whole series is simulated again.

And if they see it coming? If LYON uses its first pick on Naak Nako's champions from game 3 on, the 62% drops to 21%.
That's less than when nobody plans anything, and it's no exception: over all pairs of LCS teams it goes from 39% without
a plan to 64% with one, and to 9% if they answer like this. Of the five answers we tried, only this one does that. It
costs them their first pick in every late game, and it leaves their other four players alone. So the page says what's
left of the plan, and names the player to go after next.

**Draft** follows the real thing, with either side picking first. Type three letters and press Enter. For up to three of
the target's champions that we could take now it plays the rest of the series out, so a coach sees what this pick does
to games 3 to 5, next to what happens if we leave the target's champions alone. The app can also draft for the other
team, to rehearse a whole series against it.

![The Draft page at our first pick of game 1: the draft so far on two lines, the champions we could take with what each does to Naak Nako's late games, and what every player has left](docs/img/draft.png)

**Practice** turns the question around: what should our own players learn? Fearless lets the opponent go after each of
them, gives that player one new champion and plays the series again. For Cloud9 that's Ornn for Frog, and 40% off
comfort instead of 50%. Everybody wants Camille, and that's why learning it would help less: it's gone or banned too
often.

![The Practice page for Cloud9 against LYON: Ornn for Frog, why Ornn and not Camille, and what one new champion would change for each player](docs/img/practice.png)

**Scout** starts with the whole league: who runs out of champions first on every team, and what to take from them.
Behind each team is a report to print, with what stands out, what each player can play, how they draft and what changes
as a series goes on. If nothing about a team is unusual, it says so.

![The Scout page: the player who runs out first on each LCS team, how often if we go after them, and one champion to take per game](docs/img/league.png)

**Watch a series** draft itself, from the Draft page. Before every pick and ban the app shows its five best guesses,
then the real one lands. After each draft it plans the next game: whom to go after, what to take, who on our side is
running low. With the GRID data it reads the match events one at a time, the way they arrive during a match. That has
been tested on 728 recorded series, not yet on a live one.

![The Watch page after game 4 of that Worlds series: what every player has left for game 5, six champions for Blaber among them, and the plan to go after Yike](docs/img/watch.png)

**Proof** shows how often all of this is right. You can replay a team's latest series next to what the app expected, or
choose two teams and see what the plan would have said before each of their series.

**What only a coach knows** goes in by hand. Paste champion pools straight from Google Sheets, Excel or a chat: Fearless
shows what it read and what would change before anything does, and one click takes it back. Click any player to change a
line-up or a pool, for example after scrims. If Riot takes a champion out of pro play for a while, name it once on the
Plan page, and neither team picks or bans it in any plan or draft you make. A plan travels as a link. It sits in the
part of the address that browsers don't send to a server, and anyone with the link can see the pools in it.

The LCS line-ups for 2027 are typed in from public reports, and so are the pools of ten players who changed leagues or
roles or are new to these leagues. Each one has its source.

## Is it right?

We first saw the effect in the GRID data: 475 series from the Americas, Europe and Korea. Then we checked it on 1,160
other series from the public record, in leagues, seasons and at events that GRID's data doesn't have. What would count
was settled before we saw a result.

| | Where we saw it: GRID | Where we checked it: public record |
|---|---|---|
| Players were off comfort when the other team had taken none of their champions | 31% | 19% |
| and when it had taken two | **51%** | **28%** |
| The player our plan would have named was off comfort late in the series | **46%**, the app said 47% | **36%**, the app said 36% |
| The real pick was among the app's five best guesses, in 2026 | **53%** | **56%** |
| The most popular champions for the open roles got | 44% | 45% |
| The real ban was among the app's five best guesses | **59%** | **63%** |
| The most popular champions for the open roles got | 50% | 52% |

- **The first two rows compare like with like**: each player with their own average, with pool size and game number held
  equal. Counted over everybody it was 42% and 43% on GRID, and on the public record it even fell, from 32% to 24%.
  Players who know many champions lose more of them and cope better. Among those who knew nine or ten, plain counts rise
  from 21% to 40%, and from 24% to 33%.
- **It has to be their champions.** Taking ones that a player doesn't play didn't push them off comfort.
- **The app only knew the past.** For every day it saw what had happened before that day, and its weights were learned
  on 2025. In 2026 alone the result is the same.
- **At Worlds it expected too much.** That's the strictest test, because Worlds began after the last match the app was
  made from. The players it named were off comfort in 14 of 78 late games, where it had expected 19. Over all players it
  was 38 of 389 instead of 61. At Worlds, players stuck to what they knew more than the app thought.

![The Proof page: how often players were off comfort by how many of their champions the other team had taken, in the series where we saw it and in those where we checked it](docs/img/proof.png)

**What it doesn't do.** It can't show that off comfort loses games. Weaker teams have more players off comfort and lose
more, but from one game to the next in the same series it made no clear difference to who won. It didn't cost players
gold in lane either. What a coach gets is a say in what the other team has left to play. It doesn't predict who wins
either. Knowing the draft barely improved on a plain team rating (64.2% of winners right instead of 63.8%), so there is
no win probability anywhere in the app. It can't see scrims or solo queue. And no team has used a plan in a real match
yet. What lost champions do to a player is measured. How many more a team takes by following the plan is a simulation.

[METHODOLOGY.md](METHODOLOGY.md) has the full approach, every result, and the ideas we tested and dropped.

## How it works

1. **A draft model.** For every turn it says how likely each champion is: what's popular now, what the team and its
   players like, what fits the open roles, what was banned earlier in the series. It has 21 weights that a person can
   read.
2. **A simulator.** The model drafts for both teams, game after game, with every picked champion locked. That's 2,000
   series for each way we could go after them, about two million picks and bans, in about a second.
3. **A plan that is played out the way it's written.** One of the target's champions per game, going down a list, and
   from game 3 on one ban per game at them. So every number on the page belongs to exactly what the page says to do.

The engine is Python with numpy behind FastAPI. The app is React and TypeScript, without a component library. The
browser demo is the same Python in a web worker, through Pyodide. The server writes nothing about a coach to disk:
plans, line-up changes and notes on pools stay in the browser.

```bash
uv run pytest                 # 288 tests, most of them on a made-up league
uv run fearless-backtest      # play 2026 back again
uv run fearless-evidence      # measure again what the other team's picks do to a player
cd web && npm ci && npm test  # 119 tests for the web app
```

[AGENTS.md](AGENTS.md) says what each part does, for people as well as for coding agents.

## JetBrains tools

- **JetBrains Air, in PyCharm.** The data pipeline, role inference and the first draft model and app were built on
  December 3 by Claude, running as an Air agent on the project open in PyCharm.
- **PyCharm 2026.3.** The repository is a PyCharm project. Open it, choose this folder's `.venv` if
  PyCharm asks for an interpreter (`uv sync` makes it), and 15 run configurations are ready: the app, the
  data setup, the backtest, training, every group of tests, the web builds and the dev servers. Two data sources come
  with it, the public record and the licensed matches. [sql/scouting.sql](sql/scouting.sql) has questions to ask them.
- **HTTP Client.** `requests/` has a request for every endpoint. The 20 in [requests/api.http](requests/api.http) also
  check the answers. JetBrains' command-line client runs them on GitHub after every push. All 21 checks pass on the
  public record, and on the licensed matches too.
- **PyCharm and WebStorm inspections.** Run from the command line over the finished code, three times. They found four
  values that might not exist by the time something reads them, two parameters nothing read, an unused variable and an
  unused import, and seven places where several actions were squeezed into one expression. All of them are fixed, and
  the third run found nothing new.
- **Qodana.** Repeats PyCharm's part on GitHub after every push, set up in `qodana.yaml`. An error or a warning fails
  it. That happened once, on December 25, after the third local run: three warnings about variables that might not be
  set and one about a number format. All four were false alarms. The next commit wrote those lines more plainly, and
  Qodana passed again.
- **Junie and Air.** [AGENTS.md](AGENTS.md) and `.junie/` tell an agent how this project works and what the data licence
  forbids. The app is an MCP server too (`uv run fearless mcp`), so an agent can ask "Who on LYON can we run out of
  champions?" and gets the Plan page's answer. It's set up for Junie and for Air's cloud tasks.

The planner, the current model and the current web app were built on December 24 and 25 with Claude Code, outside
JetBrains tools. [AI_SHOWCASE.md](AI_SHOWCASE.md) tells the whole story, including what the agent got wrong.

## Data and licences

The code is under the [MIT licence](LICENSE). Two sets of matches feed the app, and they never mix: each has its own
index, and no number comes from both.

**The public record** ships with the app. It comes from [Leaguepedia](https://lol.fandom.com), where volunteers write
down every pro match, under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/), and that file stays under
that licence. [leaguepedia.txt](src/fearless/leaguepedia.txt) says what we changed. Players' real names are left out.

**The GRID data** isn't included and may only be used for this hackathon. The app reads it from outside this repository,
and git ignores the index it builds. What's committed from it is model weights and totals.

The 2027 line-ups come from public reports and ten players' champion pools from gol.gg, all linked in
`rosters_2027.json`.

Fearless isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially
involved in producing or managing Riot Games properties. Riot Games and all associated properties are trademarks or
registered trademarks of Riot Games, Inc. Champion portraits are loaded from Riot's Data Dragon.
