# Methodology

How Fearless gets its answers, how we checked them, what we tried and dropped, and where it can be wrong. Anyone with
the data can redo the checks in section 5: `uv run fearless setup` rebuilds the index and runs them in one to two
minutes. What the opponent's picks do to a player, and whether the plans would have held up, has its own command:
`uv run fearless-evidence`, which takes a few minutes more.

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
| Whether either team banned it earlier in this series, and if that was in the last game | The same |

That is 14 weights for picks and 15 for bans, all readable in [`weights.json`](src/fearless/weights.json).
`train.py` learned them on March to December 2025 (9,838 picks and 9,852 bans). For every match day, the facts are
rebuilt from earlier days only.

**Percentages.** Left alone, the model is too sure of itself: champions it gave 39% were taken 28% of the time. One
factor for picks and one for bans softens the percentages the app shows. It never changes the ranking.

## 3. Playing out a series

`simulate.py` lets the draft model choose for both teams, game after game. Each choice is drawn from the model's
probabilities, picked champions are locked, and the next game starts from what's left. First pick in the next game is
given to each team half of the time unless the coach has set it, and alternates after that.

`planner.py` drafts the series as usual first. Then it plays it again for every opposing player we could go after, with a
plan that people can follow:

- **One pick per game.** In each game we take one champion from the target's comfort pool that one of our players is
  comfortable on too. The list starts with those the target would fall back on most in the late games. If one is gone, we
  take the next. Champions that ours have hardly played come last, and those that none of ours plays are left to the bans.
- **Bans once the pool is thin.** From game 3 on (game 2 in a best of three) we ban one of their champions per game if we
  **lean in**, and three if we **go all in**.
- Everything else is drafted the way the model says we would.

The simulation does exactly that, so what the page tells a coach to do is what was measured. Every plan is played out 2,000
times with the same luck, so the differences between plans are clearer than each number alone. For every game the app shows
how often each player ends up off comfort, how many comfort champions they have left and what they most likely play, for
both teams. If a plan costs our own players something, it says so. For a best of five that's 22,000 simulated series, or
about two million picks and bans, and it takes less than a second.

**What the plan does, and what in it does it.** We took 48 players in 23 random pairs of teams and played a best of five
with each of these plans. The differences between them have an error of 0.4 to 1.8 points.

| What we do | The target is off comfort in games 3 to 5 |
|---|---|
| Draft as usual | 42% |
| Only the bans, one per late game | 50% |
| Only the picks, one per game | 59% |
| Both: we **lean in** | **66%** |
| Both, but with the list in random order | 56% |
| Both, but from the other end of the list | 51% |
| The picks and three bans per late game: we **go all in** | **78%** |

So it matters which champion goes first. The plans cost our own side nothing: our players are off comfort about 2 points
less often, because the list has champions they know well. In a best of three, leaning in takes the target from 37% to 55%
in games 2 and 3, and going all in to 67%.

A champion the coach puts in the plan is taken at the first chance about 95% of the time, as long as it's free and fits
an open role.

**What to practice.** The same file turns the plan around. Each of our own players becomes the opponent's target in turn.
Then the player gets one more champion, as if a coach had marked it ready, and the series is played again with the same
luck. Trying every champion like that would take far too long, so everyone first gets everything they could learn at once,
and we try the three they then play most late in the series. For the eight LCS teams that found champions just as good as
trying all of them one by one.

**New line-ups.** The match data ends before the 2027 transfers. `rosters_2027.json` has the LCS line-ups from public
reports, each with its source. For ten players who changed leagues or roles, or who are new to these leagues, it also has
the champions they played in 2025 and 2026, counted on a public statistics site. If the match data knows some of those
games too, the larger count of the two is used. A player nobody knows anything about has no pool until someone enters one,
and the app says so instead of guessing.

**Pasted ratings** become three levels. "Main" counts as 12 stage games, "ready" as 4, and "won't play" takes the champion
out. The dialog shows how each rating was read before anything changes, and the coach can correct it.

**Following a series.** `follow.py` reads GRID's events one line at a time, makes a guess before every pick and ban, and
plans the next game after each draft. The model knows what happened before the day of the series and the lines read so
far, nothing else. Over 728 recorded series (1,697 games, 33,916 picks and bans) it gives the same drafts, sides, winners
and scores as the index. Four series differ in the first pick or the order of steps: two feeds start after the first two
bans, and two have bans recorded out of order. The median break between two games is 13 minutes, and the next plan takes
about a second. We had no access to a live feed, so it has only been tested on recorded ones.

**In the browser.** The demo without installation runs the same Python code on the visitor's own device, through Pyodide.
We asked it and the server the same 38 questions and followed two series on both. Both series and 33 of the answers were
the same letter for letter. In five plans, seven values differed, the numbers among them by at most 0.1. Processors round
`exp` and `log` differently in the last digit, and that can tip one of 2,000 simulated series.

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
| its first guess | **15.9%** | 9.7% | **18.0%** | 14.1% |
| in its top 3 | **36.5%** | 23.0% | **41.8%** | 31.7% |
| in its top 5 | **50.0%** | 32.4% | **55.5%** | 43.9% |
| in its top 10 | **70.8%** | 50.5% | **74.4%** | 60.8% |

It's ahead in both leagues (top 5 for picks: LCS 47.8% against 30.1%, LEC 52.0% against 34.5%), and equally good when
blue picks first (50.2%) and when red does (49.8%). Teams often repeat a ban, so bans are easiest to see coming in the
second game of a series: 59.6% are in the top 5, against 52.4% in the first.

The softening factor for percentages was fitted on the first half of the season and checked on the second. Champions it
gives 38% are now taken 31% of the time, and everything below that is within about one point. The app uses factors fitted
on the whole season.

### Do the series forecasts hold up?

We simulated 136 real series before their first game, with the line-ups that played, and compared 3,516 player-games.

| Forecast chance of being off comfort | 7% | 16% | 25% | 35% | 44% | 55% | 73% |
|---|---|---|---|---|---|---|---|
| How often it happened | 4% | 14% | 21% | 35% | 48% | 45% | 74% |

- By game, forecast and real rates are 32% and 29%, 35% and 34%, 38% and 39%, 39% and 35%, 47% and 45%.
- Of the third of players it called safest, 14% ended up off comfort. Of the most exposed third, 57%.
- The mean squared error is 0.184, against 0.222 for always saying the average of that game number.
- The number of comfort champions a player has left is off by 0.6 on average.

### Does draining a pool work?

In the same series we looked at how much of each player's usual pool was already gone when a game started. Players with
small pools are off comfort more often anyway, so each of the 99 players is compared with their own average.

| Share of their usual pool gone | Under 15% | 15 to 30% | 30 to 45% | 45 to 60% | Over 60% |
|---|---|---|---|---|---|
| Off comfort | 29% | 32% | 39% | 47% | 58% |

Every ten points of pool gone goes with 3.8 points more games off comfort (z = 10.9).

### Is it the opponent's picks that do it?

That table counts every champion that's gone, whoever used it. Players drain their own pools too, and a plan can only
rely on the other half: the champions we take. `evidence.py` looks at those alone, in the 475 series since March 2025,
for 209 players with a pool of at least three.

Each player is compared with their own average again, with the game number, the size of their pool and how much of it
their own team had used held constant. Next to it is what the app says for the same game, knowing only which champions
were gone.

| Their champions the opponent had taken | None | One | Two | Three or more |
|---|---|---|---|---|
| Off comfort | 32% | 39% | 52% | 55% |
| The app said | 34% | 43% | 50% | 57% |

- Every ten points of the pool the opponent takes go with 4.7 points more games off comfort (error 0.5, z = 10.2). In the
  app's own forecasts it's 4.7 as well. In 2026, which the model never learned from, it's 5.4 (error 1.0) against 4.8.
- Bans aimed at a player do about as much in that game: 5.9 points for every ten of the pool, against 6.2 in simulated
  series. So both halves of leaning in on a player have about the right size.
- If lost champions are the cause, other champions shouldn't matter. One of theirs, taken by the direct opponent, made 7.0
  points (error 0.9). One they don't play made none (-1.7, error 1.0), and neither did champions of theirs that the
  opponent had picked in its last series against somebody else (-0.9, error 0.6).
- Champions of theirs that the opponent only took in later games can't have caused anything yet, but at first sight they
  do matter (+5.3). They also do in simulated series, where nothing hidden can be going on (+4.3): a player who leaves
  their own champions alone leaves more to be taken later. As a share of what was still open after that game, the link
  is gone (+0.4, error 0.3, and -0.1 in simulated series).

**Nobody does it on purpose yet.** In 588 cases of a team in a series, the player hit hardest lost 2.65 champions to the
opponent's picks. Simulated drafts that aim at nobody give 2.64 (error 0.02). That leaves the idea open for whoever uses
it first, and it's also why nobody can measure yet how much more a team gets by leaning in on one player.

### Do the plan's calls hold up?

A plan singles out one player, and picking one of five forecasts can flatter the one that's picked. So `evidence.py` also
makes the plan before every best of three and five since March 2025, for both teams: 954 plans, each from the games before
that day and the line-ups that played.

| Off comfort in late games | Forecast | Real | Player-games |
|---|---|---|---|
| The player it would have named | 48.8% | 48.1% | 1,431 |
| The other four | 46.0% | 44.8% | 5,320 |
| The player it would have named, 2026 only | 44.3% | 46.4% | 401 |

The first difference has an error of 1.2 points. Forecasts are compared game by game, because the average over games 3
to 5 that the plan shows would look too high next to series that ended in three. Teams took 1.5 champions per series from
the named player, where drafting as usual gives 1.4 and leaning in 1.9.

**One pair of teams.** The app shows the same look back for any two teams, series by series (`meetings.py`). It's worked
out on request from the local index, and nothing is stored. That makes the calls easy to judge for somebody who was there,
but it isn't a test. Take Cloud9 against LYON in 2026, seven series. The named player was off comfort in 6 of 11 late
games, about as many as expected, and the other four in 14 of 44. We looked for a missed chance there and found none:
Cloud9 took 2.6 of that player's champions per series, about what leaning in gives, and still lost four of the seven.

### Does a new champion help?

`practice.py` compares 153 players with themselves 45 to 150 days apart, counting only champions that became comfortable
in between and taking out the trend of each month. Each added champion went with 5.9 points fewer late games off comfort
(z = -5.8, errors per player). This is a link in real matches, not proof of cause, and it says nothing about winning.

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
- **A bigger number for the opponent's picks.** Our first version of that check said 7.3 points instead of 4.7. Pools grow
  as the data goes on, and in a small pool every lost champion is a big share while being off comfort is common anyway.
  At equal pool size a third of the effect was gone.
- **Off comfort costs gold in lane.** It doesn't show. With team strength, both players, both champions and the last pick
  accounted for, being off comfort made a difference of -2 gold at 15 minutes (error 14), where a typical gap between two
  opponents is 703. At 10 minutes it's +1 (error 8).
- **The team with more champions left wins.** Not clearly. With strength, pick order and the score in the series accounted
  for, it's in the right direction but well within chance (z = 0.8 over 606 games).
- **Early habits on the map for the scouting report.** Junglers differ by about 3 points in how much of minutes 3 to 10
  they spend on the top half of the map, and by 20 points from one of their own games to the next. Supports did have
  habits in 2025, but none we could find in 2026.
- **Advice on side or pick order as an edge.** The team picking first won 51% of games in 2026 and blue side won 54%.
  With team strength accounted for, neither is clearly different from chance in that season. The app lists which
  champions pick order changes for us and leaves the odds out of it.
- **Aiming early bans at the target.** A banned champion is back in the next game. In the simulations, bans at the target from
  game 1 on did one point less than from game 3 on, and three points less if we go all in. So early bans stay with that
  game's threats.
- **A vague lean.** At first the simulated team only liked the target's champions better, 2.7 or 7.4 times as much. That
  number meant nothing to a coach, and the page then named picks and bans that the simulation hadn't made. Now both follow
  the same list.
- **Several of their champions in one game.** It pushes the target further, but our own players paid for it with 9 points
  more games off comfort.
- **Practising what everybody plays.** It sounds safe and helps least. In the simulations the best champion to add is
  picked or banned in 20 to 40% of games. The most popular ones are gone or banned by the time they'd be needed.
- **Weights from newer games.** Training on late 2025 only, or adding early 2026, moved the top 5 for the rest of 2026
  by less than a point. We kept the simple split: learn on 2025, test on 2026.
- **Giving a new signing's habits to the team.** Swapping the departed player's share of a team's picks for the new
  player's changed nothing for picks and made bans slightly worse.

## 7. Where it can be wrong

- **Nobody has used the plan in a real match.** What the opponent's picks do to a player is measured in real series. How
  many more champions we get by leaning in on one player is a simulation, because no team does that yet, and it assumes
  the opponent drafts as they usually do.
- We compared several versions of the draft model on the same 439 games, so its accuracy is probably slightly
  flattering.
- The data ends on October 13, 2026, on patch 16.17. New champions and changed ones are unknown to it.
- It assumes 2027 keeps the draft rules of 2026. The LEC
  [has confirmed it](https://www.fragster.com/lec-2027-no-best-of-one-matches/). For the LCS we found no announcement
  either way as of December 24, 2026.
- It only sees stage games in these leagues. Scrims, solo queue and other regions are missing, so a real pool can be
  wider than the one shown. Coaches can correct pools by hand.
- LCK and LTA teams have no 2026 games in the data, so their reports describe 2025.
- Forecasts for games 4 and 5 rest on few games: 166 and 67 player-games.
- Following a series has never run on a live match. It also keeps the line-ups of game 1, and in 9 of the 556 series with
  more than one game, a team changed a player later on.
