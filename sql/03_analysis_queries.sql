-- Analysis queries for Bundesliga Match Intelligence.
-- Each query stands alone and reads only from fact_match and dim_team.
-- Answered here: tasks 1, 2 and 14. The other tasks are listed as not done in the report.

-- TASK 1: champion of every season, rebuilt from the match results.
-- bl2 2010/11 has no final scores, so it has no row.
WITH team_games AS (
    SELECT league_shortcut, season_start_year, home_team_id AS team_id,
           home_goals_ft AS scored, away_goals_ft AS conceded
    FROM fact_match
    WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
    UNION ALL
    SELECT league_shortcut, season_start_year, away_team_id,
           away_goals_ft, home_goals_ft
    FROM fact_match
    WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
),
season_table AS (
    SELECT league_shortcut, season_start_year, team_id,
           SUM(CASE WHEN scored > conceded THEN 3
                    WHEN scored = conceded THEN 1 ELSE 0 END) AS points,
           SUM(scored - conceded) AS goal_difference,
           SUM(scored) AS goals_scored
    FROM team_games
    GROUP BY league_shortcut, season_start_year, team_id
),
ranked AS (
    SELECT *, RANK() OVER (
                  PARTITION BY league_shortcut, season_start_year
                  ORDER BY points DESC, goal_difference DESC, goals_scored DESC) AS place
    FROM season_table
)
SELECT r.league_shortcut, r.season_start_year, t.team_name AS champion, r.points
FROM ranked r
JOIN dim_team t ON t.team_id = r.team_id
WHERE r.place = 1
ORDER BY r.league_shortcut, r.season_start_year;

-- TASK 2: home, draw and away win percentage per season.
SELECT league_shortcut, season_start_year,
       ROUND(100.0 * AVG(CASE WHEN home_goals_ft > away_goals_ft THEN 1.0 ELSE 0 END), 1) AS home_win_pct,
       ROUND(100.0 * AVG(CASE WHEN home_goals_ft = away_goals_ft THEN 1.0 ELSE 0 END), 1) AS draw_pct,
       ROUND(100.0 * AVG(CASE WHEN home_goals_ft < away_goals_ft THEN 1.0 ELSE 0 END), 1) AS away_win_pct
FROM fact_match
WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY league_shortcut, season_start_year
ORDER BY league_shortcut, season_start_year;

-- TASK 14: points in each match of one club, with the total over its last 5 matches
-- (rolling form). Change 40 to another team_id to look at a different club.
-- TASK 14 START
WITH team_games AS (
    SELECT home_team_id AS team_id, match_id, kickoff_utc,
           CASE WHEN home_goals_ft > away_goals_ft THEN 3
                WHEN home_goals_ft = away_goals_ft THEN 1 ELSE 0 END AS points
    FROM fact_match
    WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
    UNION ALL
    SELECT away_team_id, match_id, kickoff_utc,
           CASE WHEN away_goals_ft > home_goals_ft THEN 3
                WHEN away_goals_ft = home_goals_ft THEN 1 ELSE 0 END
    FROM fact_match
    WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
)
SELECT team_id, kickoff_utc, match_id, points,
       SUM(points) OVER (
           PARTITION BY team_id
           ORDER BY kickoff_utc, match_id
           ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS points_last_5
FROM team_games
WHERE team_id = 40
ORDER BY kickoff_utc;
-- TASK 14 END