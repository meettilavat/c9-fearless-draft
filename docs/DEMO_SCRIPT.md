# Demo video script

The film runs 2:51 and has to stay under 3:00. Its captions are also what the voice says, so it works with the sound
off. No music, no logos of Cloud9 or Riot. The figures are the ones the app showed on the public record, best of five,
on December 25, 2026. Check them again if the line-ups or the model change, or if `uv run fearless update` finds new
matches.

| Time | On screen | Caption and voice |
|---|---|---|
| 0:00 | All 173 champions | In pro League of Legends, every player picks a champion before each game. |
| 0:04 | The picks of four games disappear, 40 of them | In a Fearless series, a champion that gets picked is gone for the rest of it. For both teams. |
| 0:10 | The 13 champions Blaber knew, and what four games leave of them | At Worlds, Cloud9's Blaber came with 13 jungle champions they'd really played. After four games, six were left. |
| 0:18 | Game 5 begins: four bans, one pick | Karmine Corp banned four of those, and picked the fifth. |
| 0:22 | The one that was left, then Lillia | That left one. Blaber ended up on Lillia, with two stage games. |
| 0:27 | Plan, the whole page | A ban lasts one game, a pick the whole series. Fearless plans those picks. |
| 0:33 | The two teams, then the chart of LYON's players | Say we coach Cloud9, and LYON is next. It plays the series 2,000 times for each way we could draft. |
| 0:40 | Naak Nako's row, then one champion for each game | Naak Nako is the easiest to run out, so we take one of their champions in every game, and from game three we ban one too. |
| 0:47 | The number above them | Then Naak Nako is off the champions they know in 62% of late games. If we draft normally, it's 39%. |
| 0:55 | The paragraph on what happens if they see it coming | And if LYON sees it coming? It drops to 21%, less than without a plan. So then we go after Inspired. |
| 1:01 | The sheet, game by game | It all fits on one sheet, to change, print or share. |
| 1:05 | Practice, the whole page | Then it turns the plan around. Who can LYON run out on our side? |
| 1:10 | The answer, up close | Frog, the most. With Ornn ready, it drops from 50% to 40%. |
| 1:16 | "Why Ornn" | Everybody wants Camille, so it's often gone by then. Ornn usually isn't. |
| 1:21 | Scout: who runs out first on every team in the LCS | And it goes through every other team in the league the same way. |
| 1:24 | Draft, at our first pick of game 1 | In the draft, it plays out the rest of the series for up to three of their champions. |
| 1:30 | Jayce's number, then the one for "None of theirs" | Take Jayce, and it's still 62%. Take none of theirs, and it's 51%. |
| 1:36 | The series from the opening, after game 4: Cloud9's players, then the plan | It can follow a recorded series by itself. Here's Worlds after game four: what's left for everyone, and a plan for game five. |
| 1:43 | The app's five guesses for the first ban of game 5 | Before every pick and ban, it says what it expects. Here, it's Nocturne. |
| 1:48 | The ban lands | And Nocturne it is. |
| 1:50 | Proof, the whole page | Is it right? We measured 475 series, and then checked 1,160 others. |
| 1:57 | "Where we checked it" | Like for like: with none of their champions taken, players were off the ones they know 19% of the time. With two, 28%. |
| 2:05 | The chart of the players it named | When it named a player to go after, it said 36% of late games. It was 36%. |
| 2:11 | The Worlds row in that chart, then "What it can't do" | At Worlds, it expected too much. And it can't tell you who wins. The page says both. |
| 2:18 | The morning in Air, with the times from its log | In JetBrains Air, Claude built the first version in 50 minutes. Its first model guessed bans worse than a list of popular champions. |
| 2:25 | The next line of it | Eight minutes later, its next model beat the list. |
| 2:29 | The run configurations of this project, and the checks in `requests/api.http` | In PyCharm, the app and its checks are one click away. The HTTP Client sends 20 requests to the app, and checks the answers. |
| 2:37 | One question to the MCP server, and its real answer | And an MCP server lets Junie, or any other agent, ask what a coach would ask. |
| 2:45 | The name and the address | Fearless. Try it yourself, with real teams. The link is below. |

The series in the opening is Karmine Corp against Cloud9 at Worlds, October 15, 2026, which Karmine Corp won 3-2. Every
pick and ban in it is real, and anyone can watch it in the app: Draft, Watch a series. If somebody asks: the film shows
what happened to one player's champions. It doesn't say that this decided the series. Ambessa, a top-lane champion
Blaber also took to the jungle four times, isn't among the 13.

A screen recording of PyCharm makes 2:18 to 2:45 stronger: the list of run configurations, `requests/api.http` with its
green checks, a query from `sql/scouting.sql` with its result, and Junie answering a question through the MCP server.

## Questions people ask

- **Can I try it without the GRID data?** Yes. `uv run fearless demo` starts it on real matches from Leaguepedia, and
  the browser version needs no installation.
- **Why two sources?** GRID's licence doesn't allow hosting its data. Leaguepedia's does, with credit. GRID also has
  gold, times and the recorded feeds. The two never mix, and the second one is where we checked what we saw in the
  first.
- **What if the other team does the same, or sees it coming?** If they do the same to us, it still works, but one of
  ours is just as exposed. If they see it coming, most answers leave part of it. Only spending their first pick on it in
  every late game takes it below what drafting as usual would give, and the page says so. Against LYON it drops from 62%
  to 21% if they spend their first pick on it from game 3 on. A team that saves one player leaves the other four alone,
  so the page names who comes next.
- **How do you know the model isn't just listing popular champions?** It's measured against exactly that. A list of the
  most popular champions for the open roles has the real pick among its first five 44% of the time in GRID's games and
  45% in the public record. The app has it 53% and 56% of the time.
- **Why was it wrong at Worlds?** It expected players to be off comfort more often than they were: 38 times in 389 late
  games instead of 61. At Worlds they stuck to what they knew more than the app thought. We left that in, on the page
  and in the film.
- **Does being off comfort lose games?** We can't show that it does. Weaker teams have more players off comfort and lose
  more, but from one game to the next in the same series it made no clear difference to who won.
- **Has a team used it?** Not yet. What lost champions do to a player is measured on real series. How many more a team
  can take by following the plan is a simulation.
