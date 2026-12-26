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
| December 25 | Ten agents at once, two of them only to find mistakes | Real teams without the licensed data, a second check on 1,160 other series, a better model, the whole league on one page, a draft room that looks ahead, and what is left of a plan when the other team sees it coming |
| December 24 and 25 | PyCharm, WebStorm and JetBrains' HTTP Client, from the command line | Inspections of the finished code, the fixes, and a check of every endpoint but the one that streams |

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

One file from that morning hasn't been touched since: `roles.py`, which works out who played which role. With the
licensed data, everything the app says about a player rests on it. Three weeks later we found a public record where
people had written the roles down. It has every one of our 1,697 games, and all 16,970 roles agree.

## 2. What each JetBrains tool did

- **JetBrains Air** did the first build: the data pipeline, role inference, the backtest, the first model and the first
  app, in one thread and under an hour.
- **PyCharm** is where the project opens. 15 shared run configurations start the app, the data setup, the backtest, the
  training, the tests, the builds and the dev servers, so nobody has to remember a command. Two data sources, one for
  each set of matches, and a file of scouting queries let a coach's analyst ask something the app doesn't answer.
- **PyCharm's and WebStorm's inspections** checked the code three times, run from the command line by the agent: when
  the new app was finished, and after each round of agents had been merged. PyCharm found four values that might not
  exist by the time something reads them, a variable and an import nobody used and two parameters nothing read. WebStorm
  found seven places where several actions were squeezed into one expression. Tests had passed over all of them, and all
  of them are fixed. The third run found nothing new.
- **Qodana** repeats PyCharm's checks on GitHub after every push. The first run went through 115 checks and found no
  errors or warnings, only 27 remarks on style. On December 25, after the third local run, it failed on four warnings:
  three about variables that might not be set and one about a number format. The agent looked at each and found four
  false alarms. It wrote those lines more plainly instead of silencing the check, and the next run passed.
- **JetBrains' HTTP Client** sends the running app the questions the web app asks it, 20 requests with 21 checks on the
  answers. All of them pass, on the public record and on the licensed matches. GitHub repeats them on Linux after every
  push.
- **Junie and Air** get a head start: the repository tells an agent how the project works, what the data licence forbids
  and how to check its own work. It also comes with an MCP server, set up for Junie and for Air's cloud tasks. An agent
  that is asked whom we can run out of champions gets the same answer as a coach on the Plan page. Claude wrote these
  files in its own app.

## 3. A good-looking number hid a wrong rule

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

## 4. Experiments were cheap enough to kill our own ideas

Tempting features got a quick test on real matches before they got a screen:

- **A win probability.** Drafting tools love them. Adding the draft to a plain team rating moved the share of winners
  called right from 63.8% to 64.2%. We left it out and say why in the app.
- **"Pick this side" advice.** The agent first suggested it, based on Cloud9's record of 18-6 with one setup and 16-15
  with another. Then it tested the idea on every game, found nothing reliable, and took its own advice back.
- **Banning a target's champions from game 1.** In the simulations it did no more than starting in game 3.

One idea survived, and it became the product. In 136 real series, the more of a player's usual pool was gone, the more
often they ended up on something they'd barely played: 29% of the time with the pool almost untouched, 58% once most
of it was gone.

## 5. Eight agents at once, and what only the merge found

With the new app finished, I gave one more instruction: "look at this project and think on what we could improve
further and make it even more impressive, identify each track/lever and then fanout." The agent named eight tracks and
started an agent for each. Seven got their own copy of the repository, the eighth looked up line-ups and champion pools.
They worked side by side for about two hours, wrote their own tests, and each handed in a report that had to say what
was doubtful.

Every track passed its own tests. What was still wrong only showed when the parts met:

- **Two answers to one question.** Asked what to take in game 1, the new MCP server named the champions we'd most often
  end up with, and the page the ones that hurt the most. The Draft page remembered earlier bans, and the page that
  follows a match didn't.
- **A check that checked nothing.** A first round of screenshots found every page in order. All of them showed the same
  page, because the shell had rewritten the addresses. The script now fails if the wrong page is showing.
- **A crash on day one.** The agent asked two copies of the server the same questions, to see if the answers matched.
  One question crashed both: the first series in the data, with nothing before it to go by. Two teams that met on that
  day could bring down a page with ordinary clicks.

## 6. Ten more, and two of them only looked for mistakes

When that was done, I asked the agent to look again at what could be better. This time it named ten tracks. Seven agents
built things and one tried out a voice for the film. The last two weren't allowed to build. One worked out every claim
in our documents again, from the raw rows and with its own code. The other went through the app as a judge, as a coach
and as somebody who had never heard of it. They found what all the builders had missed:

- **A proof that was made of counting.** The Practice page said that in real matches, every champion a player adds goes
  with 5.9 points fewer late games off comfort. The checker shuffled each player's series and got the same number. Three
  games make a champion comfortable, so counting alone produces the effect. The claim had been in the app for an
  evening. Now it's in the list of ideas that didn't work out.
- **A plan nobody had played.** Every game on the sheet showed its own best picks. So a plan took Renekton in game 1,
  banned it in game 3 and took it again in game 4, against the one rule the app is about. 21 of 22 plans repeated a
  champion. Now the plan is a list, and the simulation plays exactly that list. Played that way, the order turned out
  to matter: the target is off comfort in 67% of late games with the app's order and in 58% with a random one, where
  drafting as usual gives 42%.
- **Replays that knew the future.** Nine series were scheduled for midnight and began a little earlier. For those the
  app had already learned from the games it was guessing. The real choice was among its first five guesses 79% of the
  time there, instead of 51%.
- **A pick nobody can play.** The Draft page once told our jungler to take Yuumi. It ranked what the other team wants
  together with what we want.

**The same question, asked of other matches.** Until then, every result came from the record the app was made with. With
the public record the agent could ask again, in 1,160 series from other leagues, seasons and events, and what would
count was written down before it looked. The effect was there, and weaker. The strictest part was Worlds, which began
after the last match the app was made from. There the app expected too much, and the Proof page says so. Then the agent
noticed that the factors behind the app's percentages had been set on months that included Worlds. It left Worlds out
and fitted them again. None of them moved, and the test had never used them, but now nothing in the app was set on those
matches.

**The width nobody had looked at.** Both rounds ended with pictures of every page, 1440 and 390 pixels wide, and all of
them were fine. Taking new ones for the README at 1200 pixels, the agent saw a page that was too wide for its window.
Between 1081 and 1264 pixels, a tablet on its side or a window that isn't maximised, every page scrolled sideways. The
agent fixed that, measured all pages at 22 widths, and added a third width to the rules for the next agent.

## 7. The data licence shaped the design

In the Air thread I asked whether a cloud GPU subscription would help. The agent said no: the model doesn't need it, and
the licence doesn't allow uploading the match data anywhere.

It can't be committed or hosted either, so at first there was no way for a judge to try the app on real teams. The agent
wrote a generator for a made-up league, which still runs the tests. Then it found a source that may be shared:
Leaguepedia, where volunteers write down every pro match. The two sets never mix. Each has its own index, its own model
weights and its own results, and a rule for agents says so.

Now `uv run fearless demo` opens on Cloud9 against LYON. So does the demo in the browser, where the same Python runs
on the visitor's own device. It needs no installation and no server, and what a visitor enters stays there.

## What I'd tell another team

- **Give the agent a way to measure itself before it writes features.** The backtest did more for this project than any
  prompt.
- **Then attack the measurement.** The worst mistake here sat behind a number that looked fine, and behind a check that
  only showed the most common answer.
- **Give one agent the job of proving you wrong.** Hand it the claims and the raw data, not your explanation, and don't
  let it build. No test we had could have found what it found.
- **Use the thing.** The tests passed while unpopular champions that a coach had put in the plan were picked in under 1%
  of simulated games.
- **Ask the same question in two places.** Parts that pass their own tests can still disagree. Comparing the app with
  the MCP server, and the browser with the server, found what no single test did.
- **Make the claims checkable.** Two commands work out almost every number on the Proof page again:
  `uv run fearless-backtest` and `uv run fearless-evidence`. On the public record anyone can run them. Nobody has to
  take the agent's word for it, or mine.
