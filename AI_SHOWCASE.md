# The backtest looked fine, and the app was wrong

*Entry for the bonus prize, Best AI-Powered Workflow Story.*

I entered alone, and an AI coding agent did most of the building. I set the goal, gave it the official rules and the
data, and decided when good wasn't good enough. Claude wrote nearly all of the code, ran the experiments and checked its
own work. This is what that was like, including the parts where the agent got it wrong.

| When | Where | What came out |
|---|---|---|
| December 3 | Claude Code in a terminal | The category and a rough plan |
| December 3 | JetBrains Air in PyCharm, with Claude as the agent | The data pipeline, role inference, the backtest, the first draft model and a first app |
| December 24 | Claude Code in the Claude desktop app | A hard review, a fixed model, the series planner and a new app |
| December 24 | Eight agents at once, started by Claude Code | A simulator many times faster, the Practice page, a check on real series, following a match, pasted pools and shared links, sourced pools for new players, a demo in the browser, and project files for PyCharm, Junie and Air |
| December 24 | PyCharm, WebStorm and JetBrains' HTTP Client, from the command line | Inspections of the finished code, the fixes, and a check of every endpoint |

## 1. Fifty minutes in JetBrains Air

I opened the project in PyCharm when it held little more than a test script, and ran Claude in an Air thread. These are
the moments that mattered, with the times from the thread's own log:

| Time | What happened |
|---|---|
| 11:04 | I attached the hackathon's pages to the thread. The agent read the official rules and checked our plan against them |
| 11:07 | It downloaded the match data to a folder outside the repository and made git ignore any copy |
| 11:10 | I asked for an index of every draft. The feeds leave player roles empty, so the agent worked them out from farm, champions and players. Quest items gave it known answers to score itself on: 96% right, then 99.5%, then all 3,590 |
| 11:17 | The index was done. I gave the agent a goal instead of a task list: build the whole project, and keep going until it could win |
| 11:23 | The first draft model had weights set by hand. On bans it lost to a plain list of popular champions, 25% against 28% |
| 11:25 | The agent wrote a training script and learned the weights from 2025 instead |
| 11:31 | The trained model beat the list on picks and on bans |
| 11:41 | A web app with five pages. The agent took screenshots, looked at them and fixed what was wrong |
| 11:54 | Tests, documents and a one-command setup, run from start to finish |

After 11:17 it didn't need me once. What made that work was the backtest. The agent wrote it right after the model, saw
its own model lose, and started on a better one within two minutes, without me asking.

## 2. A good-looking number hid a wrong rule

The first version had tests, a backtest on 439 unseen games and a result it could be proud of: the real pick was in the
model's top five 39.9% of the time, against 32.4% for a list of popular champions.

Three weeks later I asked what it would take to win. The agent didn't start with new features. It checked the app
against the rules of the 2026 season and found that teams now choose side and pick order separately. The app assumed
blue always picks first. In 237 of those 439 games, red did. In more than half of the backtest, the model had been
predicting for the wrong team, and nobody had noticed because the average still beat the baseline.

The agent had even checked the order on December 3. Its query showed the most common team for each step, which was blue
first, and so it hid every game that went the other way.

Splitting the result by who picked first showed it at once: 49.7% when blue did, 31.6% when red did. Reading the order
from the feed brought the total to 49.8% without retraining anything.

**What I took from it:** ask the agent to attack the work, not to extend it. Count the exceptions, and split every
average before trusting it.

## 3. Experiments were cheap enough to kill our own ideas

Tempting features got a quick test on real matches before they got a screen:

- **A win probability.** Drafting tools love them. Adding the draft to a plain team rating moved the share of winners
  called right from 63.8% to 64.2%. We left it out and say why in the app.
- **"Pick this side" advice.** The agent first suggested it, based on Cloud9's record of 17-6 with one setup and 15-15
  with another. Then it tested the idea on every game, found nothing reliable, and took its own advice back.
- **Banning a target's champions from game 1.** In the simulations it did no more than starting in game 3.

One idea survived, and it became the product. In 136 real series, the more of a player's usual pool was gone, the more
often they ended up on something they'd barely played: 29% of the time with the pool almost untouched, 58% once most
of it was gone.

## 4. It tested its own screens, and that's where most bugs were

The agent drove the finished app in a real browser, went through all 44 opponents on the three main pages, played full
drafts with the keyboard, and looked at the pictures. Unit tests would have missed all of these:

- A champion the coach put in the plan was picked in under 1% of simulated games if it was unpopular. The page looked
  right and the plan meant nothing. Now it's about 98% in game 1.
- One scouting report said a team "saves their last pick for bot" when bot got 17% of last picks, tied for the fewest.
- On made-up data, the Proof page's headline contradicted its own chart.

## 5. Eight agents at once, and what only the merge found

With the new app finished, I gave one more instruction: "look at this project and think on what we could improve
further and make it even more impressive, identify each track/lever and then fanout." The agent named eight tracks and
started an agent for each. Seven got their own copy of the repository, the eighth looked up line-ups and champion pools.
They worked side by side for about two hours, wrote their own tests, and each handed in a report that had to say what
was doubtful.

Every track passed its own tests. What was still wrong only showed when the parts met:

- **Two answers to one question.** Asked what to take in game 1, the new MCP server named the champions we'd most often
  end up with, and the page the ones that hurt the most. One said 62% where the other said 63%, because one rounded a
  half down. The Draft page remembered earlier bans, and the page that follows a match didn't.
- **A check that checked nothing.** A first round of screenshots found every page in order. All of them showed the same
  page, because the shell had rewritten the addresses. The script now fails if the wrong page is showing.
- **A crash on day one.** The agent asked two copies of the server the same questions, to see if the answers matched.
  One question crashed both: the first series in the data, with nothing before it to go by. Two teams that met on that
  day could bring down a page with ordinary clicks.

The number that changed most was the agent's own. Before the split it had measured that every ten points of a pool taken
by the other team go with 7.3 points more games off comfort. The agent on that track compared players with pools of the
same size, tried champions that shouldn't matter, and got 4.7. The app shows the smaller number.

## 6. The data licence shaped the design

In the Air thread I asked whether a cloud GPU subscription would help. The agent said no: the model doesn't need it, and
the licence doesn't allow uploading the match data anywhere.

It can't be committed or hosted either, so there was no obvious way for a judge to try the app without it. The agent
wrote a generator for a made-up league instead. `uv run fearless demo` starts the whole app without a single real
match, and the same league runs the tests. The Proof page always shows the real, aggregated results.

Later, one of the eight agents got the same Python code to run in a web page. So the demo needs no installation and no
server either, and what a visitor enters never leaves their device.

## 7. What each JetBrains tool did

- **JetBrains Air** did the first build: the data pipeline, role inference, the backtest, the first model and the first
  app, in one thread and under an hour.
- **PyCharm** is where the project opens. 15 shared run configurations start the app, the demo, the data setup, the
  backtest, the training, the tests, the builds and the web server, so nobody has to remember a command. Two data sources
  and a file of scouting queries let a coach's analyst ask the match index something the app doesn't answer.
- **PyCharm's and WebStorm's inspections** checked the code twice, run from the command line by the agent: once when the
  new app was finished, and again after the eight agents' work had been merged. PyCharm found four values that might not
  exist by the time something reads them, a variable and an import nobody used and two parameters nothing read. WebStorm
  found seven places where several actions were squeezed into one expression. Tests had passed over all of them, and all
  of them are fixed. PyCharm's check ran without numpy's type definitions. With them, a single file took it minutes.
- **Qodana** repeats PyCharm's checks on GitHub after every push. The first run went through 115 checks and found no
  errors or warnings, only 27 remarks on style.
- **JetBrains' HTTP Client** sends the running app the questions the web app asks it, 14 requests with 15 checks on the
  answers. All of them pass, on the made-up league and on real matches. GitHub repeats them on Linux after every push.
- **Junie and Air** get a head start: the repository tells an agent how the project works, what the data licence forbids
  and how to check its own work. It also comes with an MCP server, set up for Junie and for Air's cloud tasks. An agent
  that is asked whom we can run out of champions gets the same answer as a coach on the Plan page. Claude wrote these
  files in its own app.

## What I'd tell another team

- **Give the agent a way to measure itself before it writes features.** The backtest did more for this project than any
  prompt.
- **Then attack the measurement.** The worst mistake here sat behind a number that looked fine, and behind a check that
  only showed the most common answer.
- **Use the thing.** The tests passed while unpopular champions in the coach's plan were being ignored.
- **Ask the same question in two places.** Parts that pass their own tests can still disagree. Comparing the app with the
  MCP server, and the browser with the server, found more than any single test did.
- **Make the claims checkable.** With the match data, two commands work out every number on the Proof page again:
  `uv run fearless-backtest` and `uv run fearless-evidence`. Nobody has to take the agent's word for it, or mine.

