-- Questions a scout asks that go one step further than the Scout page.
--
-- Two data sources come with the project: "Real matches" (after `uv run fearless setup`) and "Made-up league" (after
-- `uv run fearless demo`). Put the caret in a query, press Ctrl+Enter and choose one. Every query asks about one team:
-- LYON in the real matches, Kestrel Point in the made-up ones. Type another name to scout somebody else.
--
-- Rows from the real matches are licensed. Don't save them in this repository.


-- 1. What can each of them play? Champions with three or more stage games, for the five who played last.
WITH played AS (
    SELECT p.*, g.started_at
    FROM picks p JOIN games g USING (game_id)
    WHERE g.valid AND g.winner_team_id <> ''
),
five AS (
    SELECT player_id, role
    FROM played
    WHERE team_id IN (SELECT team_id FROM teams WHERE name IN ('LYON', 'Kestrel Point'))
    ORDER BY started_at DESC LIMIT 5
)
SELECT p.player_name AS player, f.role, p.champion, count(*) AS games, sum(p.won) AS won,
       max(date(p.started_at)) AS last_played
FROM five f JOIN played p USING (player_id)
GROUP BY p.player_id, p.champion
HAVING count(*) >= 3
ORDER BY f.role, games DESC;


-- 2. Do they run out of champions? How many of their picks are off comfort (fewer than three stage games on that
--    champion until then), by game of the series, next to everybody in their league over the same months.
WITH played AS (
    SELECT g.game_number, date(g.started_at) AS day, substr(s.event, 1, instr(s.event, ' - ') - 1) AS league,
           p.team_id IN (SELECT team_id FROM teams WHERE name IN ('LYON', 'Kestrel Point')) AS theirs,
           count(*) OVER (PARTITION BY p.player_id, p.champion ORDER BY g.started_at) <= 3 AS off
    FROM picks p JOIN games g USING (game_id) JOIN series s USING (series_id)
    WHERE g.valid AND g.winner_team_id <> ''
),
season AS (
    SELECT league, min(day) AS since, max(day) AS until
    FROM played
    WHERE theirs AND day >= '2026-01-01'
    GROUP BY league
)
SELECT game_number AS game, sum(theirs) AS picks,
       round(100.0 * sum(off AND theirs) / sum(theirs)) AS off_comfort_percent,
       round(100.0 * avg(off)) AS league_percent
FROM played JOIN season ON played.league = season.league AND day BETWEEN since AND until
GROUP BY game_number
HAVING sum(theirs) > 0;


-- 3. What do they fall back on? Their off-comfort picks from game 3 on, latest first.
WITH played AS (
    SELECT p.*, g.game_number, g.started_at,
           count(*) OVER (PARTITION BY p.player_id, p.champion ORDER BY g.started_at) - 1 AS games_before
    FROM picks p JOIN games g USING (game_id)
    WHERE g.valid AND g.winner_team_id <> ''
)
SELECT date(started_at) AS day, game_number AS game, player_name AS player, role, champion, games_before, won
FROM played
WHERE team_id IN (SELECT team_id FROM teams WHERE name IN ('LYON', 'Kestrel Point'))
  AND game_number >= 3 AND games_before < 3
ORDER BY started_at DESC, player;


-- 4. Whom do opponents already ban out? Bans against them this season, next to the player who has played that champion
--    most for them (empty if nobody has).
WITH them AS (
    SELECT team_id FROM teams WHERE name IN ('LYON', 'Kestrel Point')
),
bans AS (
    SELECT d.champion, count(*) AS bans, sum(d.seq <= 6) AS first_phase
    FROM draft_actions d JOIN games g USING (game_id)
    WHERE d.action = 'ban' AND g.valid AND g.winner_team_id <> '' AND g.started_at >= '2026-01-01'
      AND (g.blue_team_id IN (SELECT team_id FROM them) OR g.red_team_id IN (SELECT team_id FROM them))
      AND d.team_id NOT IN (SELECT team_id FROM them)
    GROUP BY d.champion
),
users AS (
    SELECT champion, player_name, count(*) AS games,
           row_number() OVER (PARTITION BY champion ORDER BY count(*) DESC, player_name) AS place
    FROM picks JOIN games g USING (game_id)
    WHERE team_id IN (SELECT team_id FROM them) AND g.valid AND g.winner_team_id <> ''
    GROUP BY champion, player_name
)
SELECT b.champion, b.bans, b.first_phase, u.player_name AS player, u.games
FROM bans b LEFT JOIN users u ON u.champion = b.champion AND u.place = 1
ORDER BY b.bans DESC, b.champion
LIMIT 20;


-- 5. How do they do on each side, picking first or second? This season's complete drafts.
SELECT CASE WHEN g.blue_team_id = t.team_id THEN 'blue' ELSE 'red' END AS side,
       CASE WHEN d.team_id = t.team_id THEN 'first' ELSE 'second' END AS pick_order,
       count(*) AS games, sum(g.winner_team_id = t.team_id) AS won
FROM teams t
JOIN games g ON t.team_id IN (g.blue_team_id, g.red_team_id)
JOIN draft_actions d ON d.game_id = g.game_id AND d.seq = 1
WHERE t.name IN ('LYON', 'Kestrel Point') AND g.valid AND g.winner_team_id <> '' AND g.started_at >= '2026-01-01'
  AND (SELECT count(*) FROM draft_actions a WHERE a.game_id = g.game_id) = 20
GROUP BY side, pick_order;
