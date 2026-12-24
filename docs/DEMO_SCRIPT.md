# Demo video script

The film runs 2:51 and has to stay under 3:00. Its captions are also what the voice says, so it works with the sound
off. No music, no logos of Cloud9 or Riot. The figures are the ones the app showed for Cloud9 against LYON, best of
five, on December 24, 2026. Check them again if the line-ups or the model change.

| Time | On screen | Caption and voice |
|---|---|---|
| 0:00 | All 173 champions | In pro League of Legends, every player picks a champion before each game. |
| 0:04 | The picks of the October playoffs disappear, game by game | In a Fearless series, a champion that gets picked is gone for the rest of it. For both teams. |
| 0:10 | A counter runs to 40 | Cloud9 against LYON, October 2026: four games, 40 champions gone. |
| 0:16 | The 11 champions Naak Nako has played most | And a pro only has about a dozen they've really played on stage. |
| 0:20 | Six of them are struck out | That one series would have left Naak Nako with five. |
| 0:25 | Plan, the whole page | Fearless plans the whole series around that. Say we coach Cloud9, and LYON is next. |
| 0:30 | The chart of LYON's players | It plays the series 2,000 times for each way we could draft. |
| 0:35 | From Naak Nako down to Berserker | Naak Nako is the one we can hurt most. Berserker, hardly at all. |
| 0:39 | The call, up close | Keep taking Naak Nako's champions, and in 59% of late games they're off the ones they know. Normally, it's 46%. |
| 0:47 | "Take first". A click puts Gnar in the plan, and the numbers change | Which one first? Gnar does the most, and Gragas is hardly worth a pick. |
| 0:53 | The sheet, along Naak Nako's row | The sheet covers every game. By game five, Naak Nako has about five of eleven left. |
| 1:00 | "Paste pools", eight champions for Impact, the row fills | Impact is new to support, so the data knows nothing. A coach pastes what they've seen. |
| 1:08 | Practice, the whole page | Then it turns the plan around: who can LYON run out on our side? |
| 1:13 | The answer, up close | Loki, the most. With Annie ready, it drops from 45% to 38%. |
| 1:19 | "Why Annie" | Everybody wants Cassiopeia, so it'd be gone by then. Annie would still be there. |
| 1:24 | The list below | And there's one for every player. |
| 1:28 | The October series drafts itself | It can also read a match feed and follow the draft by itself. Here's that October series, as it was recorded. |
| 1:35 | The plan for game 2, up close | The last pick is in, and the plan for game 2 is ready: go after Dhokla. |
| 1:41 | Game 4, Cloud9 to pick | Before every pick, it says what it expects. Here, it's Vi. |
| 1:45 | The pick lands | And Vi it is. |
| 1:48 | LYON's line-up in game 4 | And Dhokla? With most of their champions gone, they ended up on Garen, with one stage game. |
| 1:55 | Proof, the whole page | How often is it right? We replayed 439 real games, and it only ever knew the past. |
| 2:02 | The first two charts | With their champions untouched, players were off comfort 29% of the time. With most of them gone, 58%. |
| 2:10 | "The forecasts hold up" | When it named a player to go after, it said 49% of late games. It was 48%. |
| 2:17 | "What it can't do" | It can't tell you who wins. The app says so, next to everything else it can't do. |
| 2:24 | The run configurations of this project | JetBrains Air built the first version. In PyCharm, the project opens with everything one click away. |
| 2:30 | The checks in `requests/api.http` | JetBrains' HTTP Client sends every request to the running app, and checks the answers. |
| 2:35 | The MCP server's tools, then one question and its real answer | And an MCP server lets Junie, or any other agent, ask it what a coach would ask. |
| 2:46 | The name and the address | Fearless. Try it yourself, on a made-up league. The link is below. |

The pool pasted for Impact is an example of what a coach might enter, not something we know. LYON won the October series
3-1. If somebody asks: the plan is about who runs out of champions, and nothing in the app says who wins.

A screen recording of PyCharm makes 2:24 to 2:46 stronger: the list of run configurations, `requests/api.http` with its
green checks, a query from `sql/scouting.sql` with its result, and Junie answering a question through the MCP server.

## Questions people ask

- **Can I try it without the GRID data?** Yes. `uv run fearless demo` starts it on a made-up league, and the browser
  version needs no installation.
- **Why is there no public version with real matches?** The data licence doesn't allow hosting it.
- **How do you know the model isn't just listing popular champions?** Half of the real picks are among its five best
  guesses. A list of popular champions gets a third.
- **Has a team used it?** Not yet. What lost champions do to a player is measured on real series. How many more a team
  can take by following the plan is a simulation.
