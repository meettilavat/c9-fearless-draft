# Methodology

How Fearless gets its answers, how we checked them, what we tried and dropped, and where it can be wrong.

Anyone can redo the checks in section 5 on the public record that comes with the app: `uv run fearless-backtest` takes
about two minutes, `uv run fearless-evidence` about six. Whoever has the licensed data runs `uv run fearless setup`
first.

## The question

In hard Fearless, a picked champion is gone for both teams for the rest of the series. A ban only lasts one game. So
the way to take champions away from a player for good is to pick them. That gives a coach a question no single-game
draft tool answers: over the whole series, whose champion pool can we run dry, and what does it cost us?

We call a champion **comfortable** for a player once they have played it at least three times on stage, and at least 15%
of its games, by anybody, are in the role they play now. A player on anything else is **off comfort**. This misses a
rare pocket pick, such as Blaber's Ambessa in the jungle, until a coach adds it: what a coach marks as ready always
counts.

## 1. The data

The app was made from the official match data. Then we found a public record that may be shared, and built the same
index from that. Each has its own index, its own weights and its own results, and no number here comes from both.

| | GRID | The public record |
|---|---|---|
| What it is | The hackathon's official data | [Leaguepedia](https://lol.fandom.com), where volunteers write down every pro match |
| Who gets it | Entrants, for this hackathon only | It ships with the app, under CC BY-SA 3.0 |
| Games | 1,697 | 5,796 |
| Dates | January 2025 to October 13, 2026 | January 2025 to November 14, 2026 |
| Leagues | LCK, LEC and LTA in 2025, LCS and LEC in 2026 | All first divisions, Worlds, MSI and other events |
| Only there | Gold, positions, times, and feeds to follow | Pools from every region |

**GRID.** `index.py` streams 745 series and 1,741 games and keeps the lines that matter: draft actions and their
reversals, objectives, kills and the regular full-state snapshots. We use the 1,697 games GRID marks as valid that have
a winner. All 20 draft actions are there for 1,718 games. The rest have missed bans or gaps in the feed. Against the
state at the end of each game, our counts of dragons, Barons, heralds and grubs match for every team. Kills match for
98%, and the rest are off by one or two.

**The public record.** `leaguepedia.py` makes the same tables from one row per game. All 1,697 GRID games are in it,
with the same sides, the same winners and the same role for all 16,970 players. Of the 1,680 drafts that are complete in
both, 1,678 agree on who picked first and 1,666 on all 20 steps. It also has 2,655 games from the second divisions of
North America and Korea. Those only say what a newcomer can play: they don't make a champion popular, and no model
learns from them. `fearless update` adds the games played since.

**Hard Fearless.** No champion is picked twice within a series, with one exception: when a series in the Demacia Cup
went to its last possible game, all champions came back. Those 12 series aren't used for training or checks.

**Who played which role.** GRID leaves roles empty, and the order of the roster isn't the order of the roles. `roles.py`
tries all 120 ways to assign five players to five roles and scores each on farm (junglers take camps, supports take few
minions), on where the champion is usually played and on where the player usually plays. In 2026 most players carry a
role quest item, which gives us 3,590 known answers. Without them the method gets all of these right too, though it
knows from them where champions are usually played. Leaguepedia, which writes roles down, agrees on every one of the
16,970.

**Who picks first.** Since 2026, teams choose side and pick order separately, so red can pick first. It did in 237 of
the 439 complete GRID games of 2026, in 1,816 of 2,964 on the public record, and never in 2025. We read who went first
from the draft itself.

## 2. The draft model

At each step, how likely is every champion that's still available? `draft.py` gives each champion a score, which is a
weighted sum of a few facts, and turns the scores into probabilities (a conditional logit model). Champions already
picked in the series can't be chosen, by either team.

| Facts for a pick | Facts for a ban |
|---|---|
| How often it goes when it's there, over the last days and the last months | The same |
| How often it's picked when it's there, over the last days | |
| How much more this team picks it than others would with the same chances, and how often it's their first pick | How much more this team bans it than others would |
| How much more the players in the roles still open play it than others in their role | The same for the opponent's open roles |
| How well it fits the open roles | How well it fits the opponent's open roles |
| | How much more than usual the opponent picks it and others ban it against them, and how much our own players play it |
| Whether it's usually drafted early or late | The same |
| Whether either team banned it earlier in this series, and if that was in the last game | The same |

**When it's there.** The champions everybody wants are gone after game 1, so a plain share of games sells them short. We
count on how many turns of a draft a champion could have been taken, and on how many of those it was. A game between two
teams of the team's own league counts eight times, because every region has its own taste, and one on the latest patch
twice. The newest games count most: for what is popular now, a game counts half after 7 days.

That is 10 weights for picks and 11 for bans, all readable in [`weights.json`](src/fearless/weights.json) for the GRID
matches and [`weights_public.json`](src/fearless/weights_public.json) for the public record. `train.py` learned each on
its own matches of July to December 2025: 4,360 picks and 4,367 bans from GRID, 11,817 and 11,824 from the public
record. For every match day, the facts are rebuilt from earlier days only.

**Percentages.** The first game of a series is easier to read than the later ones. So picks and bans each have three
factors, for game 1, game 2 and all later games, which bring the percentages the app shows close to what happens. They
never change the ranking. They're fitted on 2026 up to the day before Worlds, so Worlds stays a test on matches that
nothing was fitted to.

**Disabled and new champions.** A champion that Riot has taken out of pro play for a while can be named once, and then
neither team picks or bans it in any plan or draft the coach makes. One without stage games plays the role of whoever
the coach gives it to, with no popularity and no history. Simulated drafts then pick it in under 1% of series, and in
about 99% when it's planned.

## 3. Playing out a series

`simulate.py` lets the draft model choose for both teams, game after game. Each choice is drawn from the model's
probabilities, without the factors above, picked champions are locked, and the next game starts from what's left. First
pick in the next game is given to each team half of the time unless the coach has set it, and alternates after that.

`planner.py` drafts the series as usual first. Then it plays it again for every opposing player we could go after, with
a plan that people can follow:

- **One pick per game.** In each game we take one champion from the target's comfort pool that one of our players is
  comfortable on too. The list starts with those the target would fall back on most in the late games. If one is gone,
  we take the next. Champions that ours have hardly played come last, and those that none of ours plays are left to the
  bans.
- **Bans once the pool is thin.** From game 3 on (game 2 in a best of three) we ban one of their champions per game if
  we **lean in**, and three if we **go all in**.
- Everything else is drafted the way the model says we would.

The simulation does exactly that, so what the page tells a coach to do is what was measured. Every plan is played out
2,000 times with the same luck, so the differences between plans are clearer than each number alone. For every game the
app shows how often each player ends up off comfort, how many comfort champions they have left and what they most likely
play, for both teams. If one of our own players is off comfort 5 points more often because of a plan, it says who and
when. The average over all five would hide that, because the others usually gain more. For a best of five that's 22,000
simulated series, or about two million picks and bans, and it takes about a second.

A champion the coach puts in the plan is taken in 99% of the games in which it's still there and the other team leaves
it alone.

**What the plan does, and what in it does it.** `parts.py` takes the two best targets in each of 23 random pairs of
teams and plays a best of five with each of these plans. The differences from drafting as usual have an error of 0.3 to
2 points.

| How often the target is off comfort in games 3 to 5 | GRID | Public record |
|---|---|---|
| We draft as usual | 45% | 42% |
| Only the bans, one per late game | 53% | 50% |
| Only the picks, one per game | 65% | 60% |
| Both: we **lean in** | **74%** | **67%** |
| Both, but with the list in random order | 63% | 58% |
| Both, but from the other end of the list | 58% | 54% |
| The picks and three bans per late game: we **go all in** | **85%** | **79%** |

So it matters which champion goes first. The plans cost our side as a whole nothing: our players are off comfort 2 to 4
points less often, because the list has champions they know well. In a best of three on the public record, leaning in
takes the target from 38% to 60% in games 2 and 3, and going all in to 73%.

**What if they see it coming?** The plan expects the other team to draft the way it always has. So we told them whom we
are after, let them try everything we could think of, and played a best of five for all 56 pairings of the eight LCS
teams (`uv run python -m fearless.counter`). This is how often the player we went after was off comfort in games 3 to 5:

| What they do | GRID: we lean in | We go all in | Public record: we lean in | We go all in |
|---|---|---|---|---|
| Draft as usual | 74% | 85% | 64% | 79% |
| Ban the champion we are about to take | 73% | 87% | 63% | 81% |
| Ban the first five on our list before game 3 | 61% | 81% | 52% | 74% |
| Keep off that player's champions before game 3 | 63% | 76% | 50% | 66% |
| Take the champion we are about to take, from game 3 on | 59% | 58% | 52% | 54% |
| **Use their first pick on one of that player's champions, from game 3 on** | **20%** | **32%** | **9%** | **15%** |

If we draft as usual it's 44% on GRID and 39% on the public record, and the differences from that have an error of 1 to
4 points. In a best of three the last answer hits harder: leaning in falls from 70% to 5%, and from 53% to 1% on the
public record.

Banning those champions themselves doesn't save them, because a ban lasts one game and we take the next on the list.
What works is our own recipe turned round, and they only have to know whom we are after, not what we take when. It costs
their other four players 2 to 3 points, and their first pick in every late game, whatever else is open. What that pick
would have been worth elsewhere the simulation can't say. With five bans a game instead of three we get no further than
by going all in, because only three bans come before their first pick.

Then it's our turn. A team that opens with one player's champions leaves the other four alone, so from the next game on
we go after somebody else. In games 4 and 5 the second target is then off comfort 66% of the time if we lean in and 83%
if we go all in, where drafting as usual gives 43% (48%, 66% and 30% on the public record). `counter.py` works out both
for every plan, and the Plan page says so under it.

Few teams do this yet. In games 2 to 5 since March 2025 we looked at players who had lost three or more comfort
champions to the opponent. Their team's first pick was one of the champions they had left in 17% of those 351 cases,
where the draft model, which doesn't know about saving a player, expects 12% (error 1.7 points). On the public record
it's 18% of 2,219 cases, where it expects 15% (error 0.6).

**Series that end early.** The figures for games 3 to 5 count each of them alike, as if all were played. Of the finished
best of fives on GRID, 58% had a fourth game and 23% a fifth (61% and 25% on the public record). If each game counts as
often as it's played, drafting as usual gives 42% instead of 44%, leaning in 71% instead of 74%, and going all in 82%
instead of 85%. So the gain stays about the same, and the page says "if it goes to game 5".

**The Practice page.** `practice.py` turns the plan around. Each of our own players becomes the opponent's target in
turn. Then the player gets one more champion, as if a coach had marked it ready, and the series is played again with the
same luck. Trying every champion like that would take too long, so everyone first gets everything they could learn at
once, and we try the three they then play most late in the series. For 36 of 39 LCS players that finds the same champion
as trying all of them one by one. Over all 39 it gives up 0.2 points of the 9 that a new champion saves on average.

**The whole league.** `league.py` makes the plan against every other team in the league and shows the player who runs
out first. For our own row it lets each of the others go after our players and takes the average.

**In the draft room.** For each champion we could take now, `lookahead.py` keeps the draft as it stands, takes that
champion and plays the rest of the series as planned, 1,200 times. Next to it stands the same with none of the target's
champions from here on in this game. So a coach sees what this pick does to games 3 to 5, not only to this one. The
other team can also draft by itself, the way the model says it would, to rehearse against.

**New line-ups.** The matches end before the 2027 transfers. `rosters_2027.json` has the LCS line-ups from public
reports, each with its source. A reported line-up counts until the team has played again. For ten players who changed
leagues or roles, or who are new to these leagues, it also has the champions they played in 2025 and 2026 (and for one
player in late 2024), counted on a public statistics site. If the match data knows some of those games too, the larger
count of the two is used. On the public record, which has the second divisions, only three of the ten still need that. A
player nobody knows anything about has no pool until someone enters one, and the app says so instead of guessing.

**Pasted ratings** become three levels. "Main" counts as 12 stage games, "ready" as 4, and "won't play" takes the
champion out. The dialog shows how each rating was read before anything changes, and the coach can correct it.

**Following a series.** `follow.py` reads GRID's events one line at a time, makes a guess before every pick and ban, and
plans the next game after each draft. The model knows what happened before the day of the series and the lines read so
far, nothing else. Over 728 recorded series (1,697 games, 33,916 picks and bans) it gives the same drafts, sides,
winners and scores as the index. Four series differ in the first pick or the order of steps: two feeds start after the
first two bans, and two have bans recorded out of order. The median break between two games is 13 minutes, and the next
plan takes about a second. We had no access to a live feed, so it has only been tested on recorded ones. On the public
record the app plays a series back from its picks and bans, at its own pace.

**In the browser.** The demo that needs no installation runs the same Python code on the visitor's own device, through
Pyodide. We asked it and the server the same 45 questions and followed two series on both. Both series and 44 of the
answers were the same letter for letter. In one plan, one number differed by 0.1. Processors round `exp` and `log`
differently in the last digit, and that can tip one of 2,000 simulated series.

## 4. The scouting report

`scouting.py` compares a team with other teams at the same events, so what gets banned at Worlds isn't held against a
team that only played at home. "What stands out" lists a habit only if it's at least three standard errors away from
theirs. We put teams together from random series to see how often that happens by luck: about 1 in 30 of them gets a
line, and half of the real teams do. A team with nothing unusual gets told so.

## 5. Checks

`backtest.py` replays 2026. For each match day the model only knows earlier games. On GRID that's the 439 complete LCS
and LEC games from January 17 to October 13, on the public record 2,964 games from 12 leagues and events up to November
14.

### Does it see picks and bans coming?

"Popular" is the list of champions seen most in recent weeks that are still available. "Popular, role open" leaves out
those whose usual role is already filled, which is what a person with a list would do.

| GRID: the real choice was | Picks: Fearless | Popular | Popular, role open | Bans: Fearless | Popular | Popular, role open |
|---|---|---|---|---|---|---|
| its first guess | **18.9%** | 9.7% | 13.4% | **20.6%** | 14.1% | 16.1% |
| in its top 3 | **39.5%** | 23.0% | 32.0% | **44.8%** | 31.7% | 36.4% |
| in its top 5 | **53.2%** | 32.4% | 44.4% | **58.8%** | 43.9% | 50.5% |
| in its top 10 | **72.3%** | 50.5% | 65.8% | **77.9%** | 60.8% | 69.2% |

| Public record: the real choice was | Picks: Fearless | Popular | Popular, role open | Bans: Fearless | Popular | Popular, role open |
|---|---|---|---|---|---|---|
| its first guess | **20.2%** | 8.9% | 13.1% | **22.2%** | 14.6% | 17.0% |
| in its top 3 | **42.6%** | 21.2% | 31.7% | **48.0%** | 33.4% | 38.7% |
| in its top 5 | **56.5%** | 30.6% | 45.0% | **62.8%** | 45.2% | 52.4% |
| in its top 10 | **76.0%** | 49.0% | 66.6% | **81.8%** | 63.4% | 72.7% |

That's 8,780 picks and bans on GRID and 59,280 on the public record. It's ahead in every league and event, and about
equally good whether blue or red picks first (picks 53.0% and 53.4% on GRID, 55.2% and 57.2% on the public record).
Teams often repeat a ban, so bans are easiest to see coming in the second game of a series: 62.9% are in the top 5,
against 55.9% in the first (66.1% and 59.8% on the public record).

**On matches we hadn't looked at.** We chose the facts and how fast old games fade on games up to the end of August
2026, out of about 220 versions, so the numbers above flatter it a little. Then we fixed everything and looked once at
what came after. "Before" is the model of December 24 with weights from the same matches. The errors allow for picks and
bans of one game having things in common.

| Top 5 | Picks: before | Now | Bans: before | Now |
|---|---|---|---|---|
| Public record, September 1 to November 14 (3,660 each) | 49.6% | **52.9%** (+3.4, error 0.7) | 57.6% | **60.8%** (+3.3, error 0.6) |
| Worlds alone (980 each) | 48.7% | **53.4%** (+4.7, error 1.4) | 57.2% | 58.6% (+1.3, error 1.1) |
| LCS alone (700 each) | 51.3% | 53.4% (+2.1, error 1.7) | 58.7% | **63.0%** (+4.3, error 1.4) |
| GRID, LCS, September 5 to October 13 (400 each) | 44.5% | 47.8% (+3.2, error 2.2) | 54.5% | **60.5%** (+6.0, error 1.7) |

Bold where the gain is clearly more than chance.

**The percentages.** To check the factors we fitted them on the first half of the season and looked at the second. Up to
25%, what the app says is within about 2 points of what happened, on both records. For picks it stays close above that
too: on the public record, picks it gives 34% happen 31% to 37% of the time, whichever game of the series it is. Clear
favourites to be banned are less certain than it says. Bans it gives 34% happen 26% to 31% of the time, and bans it
gives 48% about a third of the time.

### Do the series forecasts hold up?

We simulated every series of 2026 before its first game, with the line-ups that played: 136 on GRID (3,533 player-games)
and 1,020 on the public record (27,026).

| GRID: forecast chance of being off comfort | 7% | 16% | 25% | 35% | 45% | 55% | 74% |
|---|---|---|---|---|---|---|---|
| How often it happened | 4% | 13% | 22% | 34% | 47% | 49% | 74% |

| Public record: forecast | 7% | 15% | 25% | 35% | 45% | 55% | 76% |
|---|---|---|---|---|---|---|---|
| How often it happened | 4% | 13% | 23% | 34% | 42% | 51% | 76% |

- By game, forecast and real rates are 31% and 30%, 36% and 35%, 40% and 39%, 40% and 35%, 48% and 45% on GRID. On the
  public record it's 22% and 20%, 25% and 23%, 28% and 27%, 30% and 29%, 38% and 36%.
- Of the third of players it called safest, 14% ended up off comfort (7% on the public record). Of the most exposed
  third, 58% did (45%).
- The mean squared error is 0.183, against 0.222 for always saying the average of that game number (0.142 against
  0.178).
- The number of comfort champions a player has left is off by 0.6 on average (0.5).

### Does draining a pool work?

In the same series we looked at how much of each player's usual pool was already gone when a game started. Players with
small pools are off comfort more often anyway, so each player is compared with their own average.

| Share of their usual pool gone | Under 15% | 15 to 30% | 30 to 45% | 45 to 60% | Over 60% |
|---|---|---|---|---|---|
| Off comfort on GRID, 99 players | 29% | 32% | 39% | 46% | 58% |
| On the public record, 383 players | 20% | 22% | 27% | 34% | 48% |

Every ten points of pool gone go with 3.7 points more games off comfort (z = 11.0), and with 3.0 on the public record
(z = 23.6).

### Is it the opponent's picks that do it?

That table counts every champion that's gone, whoever used it. Players drain their own pools too, and a plan can only
rely on the other half: the champions we take. `evidence.py` looks at those alone, for players with a pool of at least
three. We first saw it in the 475 GRID series since March 2025. Then we asked the same of the public record, but only of
the 1,160 series that GRID's data doesn't have: China, the Pacific, international events, and newer seasons elsewhere.
What counts was settled before we saw a result.

Each player is compared with their own average again, with the game number, the size of their pool and how much of it
their own team had used held equal. Next to it is what the app says for the same game, knowing only which champions
were gone.

| Their champions the opponent had taken | None | One | Two | Three or more |
|---|---|---|---|---|
| GRID, 209 players: off comfort | 31% | 39% | 51% | 55% |
| The app said | 32% | 42% | 49% | 55% |
| Public record, 364 players: off comfort | 19% | 25% | 28% | 30% |
| The app said | 20% | 26% | 30% | 34% |

- Every ten points of the pool the opponent takes go with 4.8 points more games off comfort (error 0.5, z = 10.3). In
  the app's own forecasts it's 5.0. On the public record it's 3.5 (error 0.3, z = 10.5), and the app says 4.1. The
  effect is weaker there. Players there have more to fall back on, 12 comfort champions on average instead of 8, which
  the app knows. But it still expects a little too much.
- In 2026 alone, which the weights never saw, it's 5.5 (error 1.0) against 5.2, and 3.7 (error 0.4) against 4.3. It's
  there in each region: the Americas, Europe and Korea on GRID, and China, Korea, the Pacific, the Americas, Europe and
  international events on the public record.
- **These are rates held equal, not counts.** Counted over everybody, players with none of their champions taken were
  off comfort 42% of the time on GRID, and with two taken 43%. On the public record it was 32% and 24%. Players with
  many champions lose more of them, and cope better. Among players who know about equally many, plain counts rise too:
  with nine or ten champions, from 21% with none taken to 40% with two, and from 24% to 33% on the public record.
- Bans aimed at a player do about as much in that game: 5.9 points for every ten of the pool, against 6.5 in simulated
  series (5.2 against 6.2 on the public record). So both halves of leaning in on a player have about the right size.
- If lost champions are the cause, other champions shouldn't matter. In every game the opponent takes a champion of the
  player's role. If it's one of theirs, that goes with 8.6 points more off comfort (error 0.9) than if it isn't. One
  they don't play doesn't push them off comfort (-0.8, error 1.2). On the public record it's 4.2 (error 0.5) and -2.3
  (error 0.7).
- Champions of theirs that the opponent had taken in its last series, against somebody else, don't push them off comfort
  either (-0.9, error 0.6, and -1.4, error 0.4). So it isn't about what that opponent likes to play.
- Champions of theirs that the opponent only took in later games can't have caused anything yet, but at first sight they
  do matter (+5.3). They also do in simulated series, where nothing hidden can be going on (+4.4): a player who leaves
  their own champions alone leaves more to be taken later. As a share of what was still open after that game, the link
  is gone (+0.4, error 0.3, and -0.2 in simulated series; -0.6, error 0.2, on the public record).

**We see no sign that anybody does it on purpose yet.** In 588 cases of a team in a series, the player hit hardest lost
2.65 champions to the opponent's picks. Simulated drafts that aim at nobody give 2.69 (error 0.02). On the public record
it's 3.02 and 3.07. That leaves the idea open for whoever uses it first, and it's also why nobody can measure yet how
much more a team gets by leaning in on one player.

### Do the plan's calls hold up?

A plan singles out one player, and picking one of five forecasts can flatter the one that's picked. So `evidence.py`
also makes the plan before every best of three and five since March 2025, for both teams, from the games before that day
and the line-ups that played.

| Off comfort in late games | Plans | Forecast | Real | Player-games |
|---|---|---|---|---|
| GRID: the player it would have named | 954 | 46.5% | 46.1% | 1,430 |
| The other four | | 46.2% | 45.3% | 5,331 |
| Public record: the player it would have named | 2,308 | 36.2% | 35.6% | 3,527 |
| The other four | | 28.1% | 26.4% | 13,591 |
| Worlds 2026 alone: the player it would have named | 52 | 24.2% | 17.9% | 78 |
| The other four | | 13.4% | 7.7% | 311 |

The first differences have errors of 1.2, 0.7 and 4.9 points. Forecasts are compared game by game, because the average
over games 3 to 5 that the plan shows would look too high next to series that ended in three. Nobody was following these
plans: teams took 1.4 champions per series from the named player on GRID, where drafting as usual gives 1.4 and leaning
in 2.6. On the public record it's 1.8, 1.8 and 2.8.

**At Worlds it expected too much.** This is the strictest of these tests, because Worlds began after the last match the
app was made from. The players it named were off comfort in 14 of 78 late games, where it had expected 19. That could be
chance. Over all players it was 38 of 389 instead of 61, and that isn't. At Worlds, players stuck to what they knew more
than the model thought.

**One pair of teams.** The app shows the same look back for any two teams, series by series (`meetings.py`). It's worked
out on request from the local index, and nothing is stored. That makes the calls easy to judge for somebody who was
there, but it isn't a test. Take Cloud9 against LYON in 2026, seven series on the public record. The named player was
off comfort in 4 of 11 late games, about as many as expected, and the other four in 8 of 44. We looked for a missed
chance there and found none that anybody could have proved: Cloud9 took 2.1 of that player's champions per series, a
little less than drafting as usual gives.

### Does the draft decide who wins?

Hardly, as far as these matches can tell. A rating based on earlier results alone calls 63.8% of winners on GRID. Adding
side, pick order, comfort, champion form and how each player had done on the champion makes it 64.2%, and the log loss
moves from 0.6657 to 0.6646, where a coin flip gives 0.6931. On the public record it's 63.4% and 63.0%, with a log loss
of 0.6505 and 0.6457.

Teams with more players on comfort champions do win more often in 2026, also with team strength accounted for (z = 2.7,
and 4.4 on the public record). But that needn't be the champions: a team that is better than its rating says also knows
more of them. Comparing games of the same series takes that out, and then nothing is left. For each player off comfort,
the chance of winning moved by +0.4 points (error 1.2), and by -0.5 (error 0.8) on the public record. That is why the
app promises "off comfort" and never "beaten", and why it shows no win probability.

## 6. What we tried and dropped

About how drafts work:

- **Assuming blue picks first.** The first version did. Its backtest looked fine at 39.9% for picks, because it was only
  wrong in the games where red picked first (31.6%, against 49.7% when blue did). Reading the order from the feed took
  picks to 49.8% and bans from 45.2% to 53.3% without any retraining.
- **Weights set by hand.** The first model lost to the list of popular champions on bans (25% against 28% in the top 5).
- **Early map positions to find roles.** Lane swaps in 2025 put bot lanes in the top lane.
- **Weights from most of 2025.** Learning on March to December instead of July to December predicts picks and bans
  equally well. But the data starts in January 2025, and with a few weeks of history the habits of players look less
  telling than they are. The forecast of who ends up off comfort was worse for it (z = 6.4).
- **Knowing the next patch.** Telling the model which patch the coming game is on didn't help. Counting games on the
  latest patch twice does, a little.
- **Which other regions to believe.** Counting stronger teams, nearby regions or international events more added nothing
  to counting the own league eight times. The other regions matter most when a season starts: in the first two weeks
  they are worth 9 points in the top 5 for LCS picks (z = 4.9), and 4 points after that.
- **Champions both teams have left alone in this series.** By game 3 that sounds telling. It moved the top 5 by less
  than 0.1 points.
- **Giving a new signing's habits to the team.** Swapping the departed player's share of a team's picks for the new
  player's changed nothing for picks and made bans slightly worse.
- **A mark for champions that are strong now.** In the two weeks after a season's first patch, no champion jumped from
  under 10% to over 25% of games. Only a brand-new one would earn it.

About what it does to a player, and to the result:

- **A win probability.** See above.
- **A bigger number for the opponent's picks.** Our first version of that check said 7.3 points instead of 4.8. Pools
  grow as the data goes on, and in a small pool every lost champion is a big share while being off comfort is common
  anyway. At equal pool size a third of the effect was gone.
- **Proof that a new champion helps.** The app showed one for an evening: each champion a player added went with 5.9
  points fewer late games off comfort. But three games make a champion comfortable, so the counting alone produces that.
  With each player's series shuffled the effect is the same, and in our made-up league, where nobody learns anything,
  it's 7 points. Practice therefore rests on the simulation alone.
- **Off comfort costs gold in lane.** It doesn't show. With team strength, both players, both champions and the last
  pick accounted for, being off comfort made a difference of -2 gold at 15 minutes (error 14), where a typical gap
  between two opponents is 703. At 10 minutes it's +1 (error 8).
- **The team with more champions left wins.** Not clearly. With strength, pick order and the score in the series
  accounted for, it's in the right direction but well within chance (z = 0.8 on both records, over 606 and 1,843 games).
- **Early habits on the map for the scouting report.** Junglers differ by about 3 points in how much of minutes 3 to 10
  they spend on the top half of the map, and by 20 points from one of their own games to the next. Supports did have
  habits in 2025, but none we could find in 2026.
- **Advice on pick order as an edge.** The team picking first won 49% of the 2,964 games of 2026 on the public record
  and 51% of those on GRID. Blue side did win more, 56% and 54%. On the public record that's more than chance with team
  strength accounted for (z = 4.3). The app gives both figures, and otherwise only lists which champions pick order
  changes for us.

About the plan:

- **Aiming early bans at the target.** A banned champion is back in the next game. In the simulations, bans at the
  target from game 1 on did one point less than from game 3 on, and two points less if we go all in. So early bans stay
  with that game's threats.
- **A vague lean.** At first the simulated team only liked the target's champions better, 2.7 or 7.4 times as much. That
  number meant nothing to a coach, and the page then named picks and bans that the simulation hadn't made. Now both
  follow the same list.
- **Several of their champions in one game.** It pushes the target further, but our own players paid for it with 9
  points more games off comfort.
- **Always going down the list from the top.** The champion the target needs most is often one that ours hardly play.
  Those now come last.
- **Hiding the target until game 3.** Drafting as usual in games 1 and 2, so that nobody sees it coming, gives up 4 to 8
  points and buys nothing: once they answer from game 4 on, a plan that started in game 1 still has more left (35%
  against 28%, and 23% against 18% on the public record).
- **Learning what everybody plays.** It sounds safe and helps least. In the simulations the best champion to add is
  rarely among the most wanted ones: those are gone or banned by the time they'd be needed.

## 7. Where it can be wrong

- **Nobody has used the plan in a real match.** What the opponent's picks do to a player is measured in real series. How
  many more champions we get by leaning in on one player is a simulation, because no team does that yet. The main figure
  assumes the opponent drafts as they usually do. What is left if they answer stands under each plan, for the best
  answer we found, and a real team may find a better one.
- **It may expect too much on the biggest stages.** See Worlds above. Over all international events, too, the players it
  named were off comfort less often than it said.
- **Old data costs more than any flaw in the model.** Without the last week of matches, 4 points fewer picks and bans
  are in the top 5. Without the last four weeks it's 13 to 15, and without the last ten 19 for picks and 26 for bans. So
  when a season starts, the first matches of any region are worth adding at once.
- **It underrates champions kept for late in a series.** Players who are comfortable on a champion that's in only 1 to
  5% of games took it 210 times in games 3 to 5 on the public record. The model had expected 140 (z = 4.6).
- The public record ends on November 14, 2026, mostly on patch 26.20, and GRID's data on October 13. New champions and
  changed ones are unknown to the app until `fearless update` brings matches with them.
- It assumes 2027 keeps the draft rules of 2026. The LEC
  [has confirmed it](https://www.fragster.com/lec-2027-no-best-of-one-matches/). For the LCS we found no announcement
  either way as of December 24, 2026.
- It only sees stage games. Scrims and solo queue are missing, so a real pool can be wider than the one shown. Coaches
  can correct pools by hand.
- The public record is written by volunteers. Two series in it lack a game that was played, and its totals have no gold.
- With the GRID data, LCK and LTA teams have no 2026 games, so their reports describe 2025.
- Forecasts for games 4 and 5 rest on fewer games: 166 and 67 player-games on GRID, 1,447 and 597 on the public record.
- Following a series has never run on a live match. It also keeps the line-ups of game 1, and in 9 of the 556 GRID
  series with more than one game, a team changed a player later on.