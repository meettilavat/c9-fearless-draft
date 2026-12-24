# Methodology

How Fearless gets its answers, how we checked them, what we tried and dropped, and where it can be wrong. Anyone with
the data can redo the checks in section 5: `uv run fearless setup` rebuilds the index and runs them in one to two
minutes.

## The question

In hard Fearless, a picked champion is gone for both teams for the rest of the series. A ban only lasts one game. So
the way to take champions away from a player for good is to pick them. That gives a coach a question no single-game
draft tool answers: over the whole series, whose champion pool can we run dry, and what does it cost us?

We call a champion **comfortable** for a player once they have played it at least three times on stage, in the role they
play now. A player on anything else is **off comfort**.

## 1. The data

- 745 series and 1,741 games from the official GRID feeds, January 2025 to October 2026: LCK, LEC and LTA in 2025, LCS
  and LEC in 2026. We use the 1,697 games GRID marks as valid that have a winner.
- `index.py` streams the feeds and keeps the lines that matter: draft actions and their reversals, objectives, kills
  and the regular full-state snapshots. The result is a local SQLite file that never leaves the machine.
- All 20 draft actions are there for 1,718 games. The rest have missed bans or gaps in the feed.
- Against the state at the end of each game, our counts of dragons, Barons, heralds and grubs match for every team.
  Kills match for 98%, and the rest are off by one or two.
- No champion is picked twice within any series, so the whole data set was played under hard Fearless.

**Who played which role.** The feeds leave roles empty, and the order of the roster isn't the order of the roles.
`roles.py` tries all 120 ways to assign five players to five roles and scores each on farm (junglers take camps,
supports take few minions), on where the champion is usually played and on where the player usually plays. In 2026 most
players carry a role quest item, which gives us 3,590 known answers. Without looking at those items the method gets all
of them right. The champions' usual roles were learned from the same games, so expect slightly less elsewhere.

**Who picks first.** Since 2026, teams choose side and pick order separately, so red can pick first. It did in 237 of
the 439 complete games of 2026, and never in 2025. We read who went first from the feed. With that, 1,678 of 1,680
complete drafts follow the official order.

## 2. The draft model

At each step, how likely is every champion that's still available? `draft.py` gives each champion a score, which is a
weighted sum of a few facts, and turns the scores into probabilities (a conditional logit model). Champions already
picked in the series can't be chosen, by either team.

| Facts for a pick | Facts for a ban |
|---|---|
| How often it's picked or banned, over the last weeks and the last months | The same |
| How often it's picked lately | How often it's banned lately |
| Presence on this patch, and whether it's new on it | Presence on this patch |
| How often this team picks it, and picks it first | How often this team bans it |
| How much the players in the roles still open play it, as a share of their pool and in games | The same for the opponent's open roles, with extra room for the second ban phase |
| How well it fits the open roles | How well it fits the opponent's open roles |
| How much the opponent plays it | How often the opponent picks it, how often others ban it against them, and how much our own players play it |
| Whether it's usually drafted early or late | The same |

That is 12 weights for picks and 13 for bans, all readable in [`weights.json`](src/fearless/weights.json).
`train.py` learned them on March to December 2025 (9,838 picks and 9,852 bans). For every match day, the facts are
rebuilt from earlier days only.

**Percentages.** Left alone, the model is too sure of itself: champions it gave 37% were taken 27% of the time. One
factor for picks and one for bans softens the percentages the app shows. It never changes the ranking.

## 3. Playing out a series

`simulate.py` lets the draft model choose for both teams, game after game. Each choice is drawn from the model's
probabilities, picked champions are locked, and the next game starts from what's left. First pick in the next game is
given to each team half of the time unless the coach has set it, and alternates after that.

`planner.py` then compares ways for us to draft:

- **Normally**, as the model says we would.
- **Lean in** on one player: champions from their comfort pool become about 2.7 times as likely for us.
- **Go all in**: about 7.4 times as likely.

The extra weight goes on our picks in every game, and on our bans only from game 3 (game 2 in a best of three). It runs
600 series for each choice and 1,500 for drafting normally. For every game it reports how often each player ends up off
comfort, how many comfort champions they have left, and what they most likely play, for both teams. The cost to our own
players is on the same page.

A champion the coach puts in the plan is taken at the first chance about 95% of the time, as long as it's free and fits
an open role.

**New line-ups.** The match data ends before the 2027 transfers. `rosters_2027.json` has the LCS line-ups from public
reports, each with its source. A player who is new to the data has no pool until someone enters one, and the app says so
instead of guessing. The same goes for a player who changed roles.

## 4. The scouting report

`scouting.py` compares a team with its league over the same dates. "What stands out" only lists differences of at least
two standard errors, the strongest of each kind first. A team with nothing unusual gets a short list.

## 5. Checks

`backtest.py` replays the 439 complete LCS and LEC games of 2026, from January 17 to October 13. For each match day the
model only knows earlier games. `winners.py` covers the last part.

### Does it see picks and bans coming?

8,780 picks and bans. "Popular" is the list of champions seen most in recent weeks that are still available.

| The real choice was | Picks: Fearless | Picks: popular | Bans: Fearless | Bans: popular |
|---|---|---|---|---|
| its first guess | **15.1%** | 9.7% | **17.0%** | 14.1% |
| in its top 3 | **36.3%** | 23.0% | **39.1%** | 31.7% |
| in its top 5 | **49.9%** | 32.4% | **53.3%** | 43.9% |
| in its top 10 | **70.1%** | 50.5% | **72.7%** | 60.8% |

It's ahead in both leagues (top 5 for picks: LCS 47.6% against 30.1%, LEC 52.0% against 34.5%), and equally good when
blue picks first (49.6%) and when red does (50.1%).

The softening factor for percentages was fitted on the first half of the season and checked on the second. Champions it
gives 36% are now taken 31% of the time, and everything below that is within four points. The app uses factors fitted on
the whole season.

### Do the series forecasts hold up?

We simulated 135 real series before their first game, with the line-ups that played, and compared 3,456 player-games.

| Forecast chance of being off comfort | 7% | 15% | 25% | 35% | 44% | 55% | 74% |
|---|---|---|---|---|---|---|---|
| How often it happened | 4% | 14% | 22% | 34% | 48% | 48% | 73% |

- By game, forecast and real rates are 32% and 30%, 35% and 35%, 38% and 38%, 39% and 36%, 47% and 49%.
- Of the third of players it called safest, 14% ended up off comfort. Of the most exposed third, 58%.
- The mean squared error is 0.184, against 0.222 for always saying the average of that game number.
- The number of comfort champions a player has left is off by 0.6 on average.

### Does draining a pool work?

In the same series we looked at how much of each player's usual pool was already gone when a game started. Players with
small pools are off comfort more often anyway, so each of the 99 players is compared with their own average.

| Share of their usual pool gone | Under 15% | 15 to 30% | 30 to 45% | 45 to 60% | Over 60% |
|---|---|---|---|---|---|
| Off comfort | 29% | 32% | 39% | 46% | 57% |

Every ten points of pool gone goes with 3.6 points more games off comfort (z = 10.3).

### Does the draft decide who wins?

Hardly, as far as this data can tell. A rating based on earlier results alone calls 63.8% of winners. Adding side, pick
order, comfort and champion form makes it 64.2%, and the log loss moves from 0.6657 to 0.6646, where a coin flip gives
0.6931.

With team strength accounted for, having more players on comfort champions went with winning in 2026 (z = 2.7), and more
weakly over both seasons (z = 1.8). That is why the app promises "off comfort" and never "beaten", and why it shows no
win probability.

## 6. What we tried and dropped

- **Assuming blue picks first.** The first version did. Its backtest looked fine at 39.9% for picks, because it was only
  wrong in the games where red picked first (31.6%, against 49.7% when blue did). Reading the order from the feed took
  picks to 49.8% and bans from 45.2% to 53.3% without any retraining.
- **Weights set by hand.** The first model lost to the list of popular champions on bans (25% against 28% in the top 5).
- **Early map positions to find roles.** Lane swaps in 2025 put bot lanes in the top lane.
- **A win probability.** See above.
- **Advice on side or pick order as an edge.** The team picking first won 51% of games in 2026 and blue side won 54%.
  With team strength accounted for, neither is clearly different from chance in that season. The app lists which
  champions pick order changes for us and leaves the odds out of it.
- **Aiming early bans at the target.** It made no difference in the simulations compared with starting in game 3, so
  early bans stay with that game's threats.
- **Weights from newer games.** Training on late 2025 only, or adding early 2026, moved the top 5 for the rest of 2026
  by less than a point. We kept the simple split: learn on 2025, test on 2026.
- **Giving a new signing's habits to the team.** Swapping the departed player's share of a team's picks for the new
  player's changed nothing for picks and made bans slightly worse.

## 7. Where it can be wrong

- **Nobody has used the plan in a real match.** That a drained pool pushes players off comfort is measured in real
  series. How much leaning on one player adds is a simulation, and it assumes the opponent drafts as they usually do.
- We compared several versions of the draft model on the same 439 games, so its accuracy is probably slightly
  flattering.
- The data ends on October 13, 2026, on patch 16.17. New champions and changed ones are unknown to it.
- It assumes 2027 keeps the draft rules of 2026. The LEC
  [has confirmed it](https://www.fragster.com/lec-2027-no-best-of-one-matches/). For the LCS we found no announcement
  either way as of December 24, 2026.
- It only sees stage games in these leagues. Scrims, solo queue and other regions are missing, so a real pool can be
  wider than the one shown. Coaches can correct pools by hand.
- LCK and LTA teams have no 2026 games in the data, so their reports describe 2025.
- Forecasts for games 4 and 5 rest on few games: 156 and 57 player-games.
