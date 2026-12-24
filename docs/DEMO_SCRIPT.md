# Demo video script

Aim for 2:40, and stay under 3:00. Record the real-data app at 1440 x 900 with the browser at 100% zoom and the cursor
visible. Use no music, or music you have the rights to. Don't show Cloud9 or Riot logos.

Before recording, open the app, choose Cloud9 against LYON, best of 5, and clear any old plan. Have the Proof page open
in a second tab. LYON beat Cloud9 3-1 in the October playoffs, so the matchup needs no introduction. The figures
below are the ones the app shows now. Check them again on the day.

| Time | On screen | Say |
|---|---|---|
| 0:00 | Plan page, top | "In Fearless, a champion that gets picked is gone for the rest of the series. So the real question before a best of five is: who can we run out of champions?" |
| 0:12 | Point along the chart, one player at a time | "Fearless plays the series out hundreds of times. LYON's new top laner, Naak Nako, is off their comfort champions in 47% of games three to five if we draft normally. If we lean on that pool, 60%. All in, 74. Berserker? Six to thirteen. Don't bother." |
| 0:35 | The call on the right, then the cost line | "And it tells us the price. Our own players stay on comfort champions just as often." |
| 0:45 | Scroll to the plan. Click a champion under Game 1 | "That becomes a plan for each game: what to take, what to ban, what they'll have left. Put a champion in the plan and the whole series is simulated again." |
| 1:05 | Click Impact, add three champions, close | "Impact moved from top to support, so the data knows nothing about that pool. It says so instead of guessing. A coach adds what they've seen, and everything updates." |
| 1:20 | Scout, top half | "Scouting an opponent is two printed pages. It only calls something out when it's unlikely to be noise." |
| 1:35 | Draft, first pick set to Them, type a few champions quickly | "On the day, draft along. Since 2026 red can pick first, so side and pick order are separate. We get suggestions with a reason, and we see what they'd take next." |
| 1:55 | Jump to a prepared game 3. Point at the crossed-out pools | "By game three, twenty champions are gone. You can see exactly who's running out." |
| 2:05 | Proof, first section | "Does it work? We replayed all 439 LCS and LEC games of 2026, always without seeing the future. With most of their pool gone, players were off comfort 57% of the time, instead of 29." |
| 2:20 | Forecast chart, then one replayed series | "Before 135 real series we made this forecast, then checked it. The dots stay close to the line. It doesn't predict winners, because we tested that and drafts barely do." |
| 2:33 | Back to the plan, click Print | "One page for the stage. Fearless: started in JetBrains Air, checked with PyCharm and WebStorm." |

## Things judges may ask

- **Can we try it without the GRID data?** Yes: `uv run fearless demo` starts it on a made-up league.
- **Why is there no public version with real matches?** The data licence doesn't allow hosting it.
- **How do you know the model isn't just listing popular champions?** Half of real picks are in its top five. A list of
  popular champions gets a third.
- **Has a team used it?** Say so if a coach has tried it by then. If not, say that the plan's effect is a simulation, and
  that the part measured in real series is what a drained pool does.
