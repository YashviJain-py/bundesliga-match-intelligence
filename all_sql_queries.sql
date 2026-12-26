-- Creates every table. Safe to run more than once.

CREATE TABLE IF NOT EXISTS dim_league (
    league_shortcut VARCHAR(10)  PRIMARY KEY,
    league_name     VARCHAR(100) NOT NULL,
    tier            SMALLINT     NOT NULL CHECK (tier IN (1, 2))
);

CREATE TABLE IF NOT EXISTS dim_team (
    team_id    INT          PRIMARY KEY,
    team_name  VARCHAR(100) NOT NULL,
    short_name VARCHAR(50),
    icon_url   VARCHAR(300)
);

CREATE TABLE IF NOT EXISTS dim_venue (
    venue_id INT          PRIMARY KEY,
    city     VARCHAR(100),
    stadium  VARCHAR(150)
);

CREATE TABLE IF NOT EXISTS fact_match (
    match_id          INT          PRIMARY KEY,
    league_shortcut   VARCHAR(10)  NOT NULL REFERENCES dim_league (league_shortcut),
    season_start_year SMALLINT     NOT NULL,
    matchday          SMALLINT     NOT NULL CHECK (matchday BETWEEN 1 AND 34),
    kickoff_utc       TIMESTAMPTZ  NOT NULL,
    home_team_id      INT          NOT NULL REFERENCES dim_team (team_id),
    away_team_id      INT          NOT NULL REFERENCES dim_team (team_id),
    home_goals_ht     SMALLINT     CHECK (home_goals_ht >= 0),
    away_goals_ht     SMALLINT     CHECK (away_goals_ht >= 0),
    home_goals_ft     SMALLINT     CHECK (home_goals_ft >= 0),
    away_goals_ft     SMALLINT     CHECK (away_goals_ft >= 0),
    is_finished       BOOLEAN      NOT NULL,
    attendance        INT          CHECK (attendance >= 0),
    venue_id          INT          REFERENCES dim_venue (venue_id),
    last_update_utc   TIMESTAMPTZ,
    CHECK (home_team_id <> away_team_id),
    UNIQUE (league_shortcut, season_start_year, home_team_id, away_team_id)
);

CREATE TABLE IF NOT EXISTS fact_goal (
    goal_id          INT          PRIMARY KEY,
    match_id         INT          NOT NULL REFERENCES fact_match (match_id),
    minute           SMALLINT,
    scorer_id        INT,
    scorer_name      VARCHAR(100),
    score_home_after SMALLINT     NOT NULL CHECK (score_home_after >= 0),
    score_away_after SMALLINT     NOT NULL CHECK (score_away_after >= 0),
    is_penalty       BOOLEAN      NOT NULL,
    is_own_goal      BOOLEAN      NOT NULL,
    is_overtime      BOOLEAN      NOT NULL
);

CREATE TABLE IF NOT EXISTS table_validation (
    league_shortcut   VARCHAR(10) NOT NULL,
    season_start_year SMALLINT    NOT NULL,
    team_id           INT         NOT NULL,
    official_points   INT         NOT NULL,
    computed_points   INT         NOT NULL,
    points_diff       INT         NOT NULL,
    PRIMARY KEY (league_shortcut, season_start_year, team_id)
);

CREATE TABLE IF NOT EXISTS elo_rating (
    team_id       INT           NOT NULL REFERENCES dim_team (team_id),
    match_id      INT           NOT NULL REFERENCES fact_match (match_id),
    rating_before NUMERIC(7, 2) NOT NULL,
    rating_after  NUMERIC(7, 2) NOT NULL,
    k_factor      SMALLINT      NOT NULL,
    PRIMARY KEY (team_id, match_id)
);

CREATE TABLE IF NOT EXISTS etl_run_log (
    run_id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pipeline_step  VARCHAR(100) NOT NULL,
    started_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    finished_at    TIMESTAMPTZ,
    status         VARCHAR(20)  NOT NULL CHECK (status IN ('RUNNING', 'SUCCESS', 'FAILED')),
    rows_extracted INT,
    rows_loaded    INT,
    watermark      TEXT,
    error_message  TEXT
);

CREATE TABLE IF NOT EXISTS dq_results (
    check_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id      BIGINT REFERENCES etl_run_log (run_id),
    rule_name   VARCHAR(150) NOT NULL,
    table_name  VARCHAR(100) NOT NULL,
    severity    VARCHAR(10)  NOT NULL CHECK (severity IN ('ERROR', 'WARN')),
    passed      BOOLEAN      NOT NULL,
    failed_rows INT          NOT NULL DEFAULT 0,
    checked_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
-- Indexes for the rolling-form query (task 14) and team lookups.
-- Safe to run more than once.

CREATE INDEX IF NOT EXISTS idx_fact_match_home_kickoff
    ON fact_match (home_team_id, kickoff_utc);

CREATE INDEX IF NOT EXISTS idx_fact_match_away_kickoff
    ON fact_match (away_team_id, kickoff_utc);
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
-- Remaining analysis queries (tasks 2 to 17).
-- Task 18 (EXPLAIN ANALYZE timings) is produced by scripts/time_query14.py.
-- Run after 01_schema.sql, 02_indexes.sql and 03_analysis_queries.sql.
-- Matches without a full-time score (the bl2 2010/11 gap) are skipped in every query.

-- HELPER VIEW: two rows per match, one for each club. Used by tasks 13, 15 and 16.
CREATE OR REPLACE VIEW fact_team_match AS
SELECT match_id, league_shortcut, season_start_year, matchday, kickoff_utc,
       home_team_id AS team_id, 'home' AS venue,
       home_goals_ft AS scored, away_goals_ft AS conceded
FROM fact_match
UNION ALL
SELECT match_id, league_shortcut, season_start_year, matchday, kickoff_utc,
       away_team_id, 'away',
       away_goals_ft, home_goals_ft
FROM fact_match;

-- TASK 2 (continued): which 1. Bundesliga season had the lowest home win rate?
SELECT season_start_year,
       ROUND(100.0 * AVG(CASE WHEN home_goals_ft > away_goals_ft THEN 1.0 ELSE 0 END), 1) AS home_win_pct
FROM fact_match
WHERE league_shortcut = 'bl1' AND is_finished
  AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY season_start_year
ORDER BY home_win_pct ASC
LIMIT 1;

-- TASK 3a: 2020/21 home win rate against the seasons before and after (1. Bundesliga).
SELECT CASE WHEN season_start_year < 2020 THEN 'Before: 2010/11 to 2019/20'
            WHEN season_start_year = 2020 THEN '2020/21'
            ELSE 'After: 2021/22 to 2025/26' END AS period,
       COUNT(*) AS matches,
       ROUND(100.0 * AVG(CASE WHEN home_goals_ft > away_goals_ft THEN 1.0 ELSE 0 END), 1) AS home_win_pct
FROM fact_match
WHERE league_shortcut = 'bl1' AND is_finished
  AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY 1
ORDER BY MIN(season_start_year);

-- TASK 3b (spec wording): matches with attendance 0 or blank, in the same three periods.
-- Most blanks are missing data, not closed doors, so read this with the README caveat.
SELECT CASE WHEN season_start_year < 2020 THEN 'Before: 2010/11 to 2019/20'
            WHEN season_start_year = 2020 THEN '2020/21'
            ELSE 'After: 2021/22 to 2025/26' END AS period,
       COUNT(*) AS matches,
       ROUND(100.0 * AVG(CASE WHEN home_goals_ft > away_goals_ft THEN 1.0 ELSE 0 END), 1) AS home_win_pct
FROM fact_match
WHERE league_shortcut = 'bl1' AND is_finished
  AND (attendance = 0 OR attendance IS NULL)
  AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY 1
ORDER BY MIN(season_start_year);

-- TASK 4a: goals per match in each season, both leagues.
SELECT league_shortcut, season_start_year,
       ROUND(AVG(home_goals_ft + away_goals_ft), 2) AS goals_per_match
FROM fact_match
WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY league_shortcut, season_start_year
ORDER BY league_shortcut, season_start_year;

-- TASK 4b: goals by 15-minute bucket. Bucket 45 covers minutes 45 to 59, and bucket 90 covers 90 and above.
SELECT (minute / 15) * 15 AS bucket_start_minute,
       COUNT(*) AS goals,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS share_pct
FROM fact_goal
WHERE minute IS NOT NULL
GROUP BY (minute / 15) * 15
ORDER BY bucket_start_minute;

-- TASK 5: matches that were not level at half-time. The leader is the team ahead at half-time.
-- leader_lost_pct is also the share of matches where the team behind at half-time won.
WITH halftime AS (
    SELECT home_goals_ht, away_goals_ht, home_goals_ft, away_goals_ft
    FROM fact_match
    WHERE is_finished
      AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
      AND home_goals_ht IS NOT NULL AND away_goals_ht IS NOT NULL
      AND home_goals_ht <> away_goals_ht
)
SELECT COUNT(*) AS matches_with_halftime_lead,
       ROUND(100.0 * AVG(CASE WHEN (home_goals_ht > away_goals_ht AND home_goals_ft > away_goals_ft)
                                OR (home_goals_ht < away_goals_ht AND home_goals_ft < away_goals_ft)
                              THEN 1.0 ELSE 0 END), 1) AS leader_won_pct,
       ROUND(100.0 * AVG(CASE WHEN home_goals_ft = away_goals_ft THEN 1.0 ELSE 0 END), 1) AS leader_drew_pct,
       ROUND(100.0 * AVG(CASE WHEN (home_goals_ht > away_goals_ht AND home_goals_ft < away_goals_ft)
                                OR (home_goals_ht < away_goals_ht AND home_goals_ft > away_goals_ft)
                              THEN 1.0 ELSE 0 END), 1) AS leader_lost_pct
FROM halftime;

-- TASK 6: biggest comebacks. A comeback is a win by a club that was 2 or more goals behind at some point.
-- Uses the score after each goal in fact_goal. A match with no goal rows is not counted.
WITH margins AS (
    SELECT match_id,
           MIN(score_home_after - score_away_after) AS worst_home_margin,
           MAX(score_home_after - score_away_after) AS best_home_margin
    FROM fact_goal
    GROUP BY match_id
),
comebacks AS (
    SELECT f.season_start_year, f.league_shortcut, f.matchday,
           th.team_name AS home_team, ta.team_name AS away_team,
           f.home_goals_ft, f.away_goals_ft,
           CASE WHEN f.home_goals_ft > f.away_goals_ft THEN th.team_name ELSE ta.team_name END AS winner,
           CASE WHEN f.home_goals_ft > f.away_goals_ft THEN -LEAST(0, m.worst_home_margin)
                ELSE GREATEST(0, m.best_home_margin) END AS deficit_overcome
    FROM fact_match f
    JOIN margins m ON m.match_id = f.match_id
    JOIN dim_team th ON th.team_id = f.home_team_id
    JOIN dim_team ta ON ta.team_id = f.away_team_id
    WHERE f.is_finished AND f.home_goals_ft <> f.away_goals_ft
)
SELECT * FROM comebacks
WHERE deficit_overcome >= 2
ORDER BY deficit_overcome DESC, season_start_year
LIMIT 10;

-- TASK 7: goals after minute 85 that changed the result. A goal changes the result when the
-- leader before it differs from the leader after it (a late winner or a late equaliser).
WITH goal_states AS (
    SELECT match_id, minute, goal_id, score_home_after, score_away_after,
           COALESCE(LAG(score_home_after) OVER w, 0) AS home_before,
           COALESCE(LAG(score_away_after) OVER w, 0) AS away_before
    FROM fact_goal
    WINDOW w AS (PARTITION BY match_id ORDER BY minute, goal_id)
)
SELECT f.league_shortcut, f.season_start_year,
       COUNT(*) AS late_result_changing_goals
FROM goal_states g
JOIN fact_match f ON f.match_id = g.match_id
WHERE g.minute > 85
  AND SIGN(g.home_before - g.away_before) <> SIGN(g.score_home_after - g.score_away_after)
GROUP BY f.league_shortcut, f.season_start_year
ORDER BY f.league_shortcut, f.season_start_year;

-- TASK 8a: top 10 goal scorers per season, 1. Bundesliga. Own goals are not counted for the scorer.
WITH scorer_totals AS (
    SELECT f.season_start_year, g.scorer_id,
           MAX(g.scorer_name) AS scorer_name,
           COUNT(*) AS goals,
           COUNT(*) FILTER (WHERE g.is_penalty) AS penalties
    FROM fact_goal g
    JOIN fact_match f ON f.match_id = g.match_id
    WHERE f.league_shortcut = 'bl1' AND NOT g.is_own_goal AND g.scorer_id IS NOT NULL
    GROUP BY f.season_start_year, g.scorer_id
),
ranked AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY season_start_year
                                 ORDER BY goals DESC, scorer_name) AS place
    FROM scorer_totals
)
SELECT season_start_year, place, scorer_name, goals, penalties
FROM ranked
WHERE place <= 10
ORDER BY season_start_year, place;

-- TASK 8b: share of goals that were penalties, per season, 1. Bundesliga.
SELECT f.season_start_year,
       COUNT(*) AS goals,
       COUNT(*) FILTER (WHERE g.is_penalty) AS penalties,
       ROUND(100.0 * COUNT(*) FILTER (WHERE g.is_penalty) / COUNT(*), 1) AS penalty_pct
FROM fact_goal g
JOIN fact_match f ON f.match_id = g.match_id
WHERE f.league_shortcut = 'bl1'
GROUP BY f.season_start_year
ORDER BY f.season_start_year;

-- TASK 9a: average attendance per stadium. Only matches with a figure above 0 are used,
-- and stadiums with fewer than 10 such matches are left out.
SELECT v.stadium, v.city,
       COUNT(*) AS matches_with_attendance,
       ROUND(AVG(f.attendance)) AS average_attendance
FROM fact_match f
JOIN dim_venue v ON v.venue_id = f.venue_id
WHERE f.attendance > 0
GROUP BY v.stadium, v.city
HAVING COUNT(*) >= 10
ORDER BY average_attendance DESC;

-- TASK 9b: correlation between attendance and the home side's points (3 win, 1 draw, 0 loss).
-- Correlation is not causation: big clubs draw big crowds and also win more.
SELECT COUNT(*) AS matches,
       ROUND(CORR(f.attendance, CASE WHEN f.home_goals_ft > f.away_goals_ft THEN 3
                                     WHEN f.home_goals_ft = f.away_goals_ft THEN 1
                                     ELSE 0 END)::numeric, 3) AS correlation
FROM fact_match f
WHERE f.is_finished AND f.attendance > 0
  AND f.home_goals_ft IS NOT NULL AND f.away_goals_ft IS NOT NULL;

-- TASK 10: matchdays with the most goals in history, both leagues.
-- A full matchday has 9 matches, so matches = 9 in the normal case.
SELECT league_shortcut, season_start_year, matchday,
       COUNT(*) AS matches,
       SUM(home_goals_ft + away_goals_ft) AS total_goals
FROM fact_match
WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY league_shortcut, season_start_year, matchday
ORDER BY total_goals DESC
LIMIT 10;

-- TASK 11: every club-season where our points differ from the official table.
-- Expected result: zero rows. The check found no differences in any of the 576 club-seasons.
SELECT v.league_shortcut, v.season_start_year, t.team_name,
       v.official_points, v.computed_points, v.points_diff
FROM table_validation v
JOIN dim_team t ON t.team_id = v.team_id
WHERE v.points_diff <> 0
ORDER BY v.league_shortcut, v.season_start_year, t.team_name;

-- TASK 12: do the goal rows add up to the final score? Checked on every finished match with a full-time score.
WITH goal_counts AS (
    SELECT match_id, COUNT(*) AS goal_rows
    FROM fact_goal
    GROUP BY match_id
),
checked AS (
    SELECT f.match_id,
           f.home_goals_ft + f.away_goals_ft AS final_goals,
           COALESCE(g.goal_rows, 0) AS goal_rows
    FROM fact_match f
    LEFT JOIN goal_counts g ON g.match_id = f.match_id
    WHERE f.is_finished AND f.home_goals_ft IS NOT NULL AND f.away_goals_ft IS NOT NULL
)
SELECT COUNT(*) AS matches_checked,
       COUNT(*) FILTER (WHERE goal_rows <> final_goals) AS mismatches,
       ROUND(100.0 * COUNT(*) FILTER (WHERE goal_rows <> final_goals) / COUNT(*), 1) AS mismatch_pct,
       COUNT(*) FILTER (WHERE goal_rows < final_goals) AS fewer_goal_rows_than_score,
       COUNT(*) FILTER (WHERE goal_rows > final_goals) AS more_goal_rows_than_score
FROM checked;

-- TASK 13: longest unbeaten run (wins or draws) per club, across all seasons and both leagues.
-- Gaps and islands: within each club's matches in kickoff order, the island key is
-- the row number minus the row number among unbeaten matches. Consecutive unbeaten matches share a key.
WITH ordered AS (
    SELECT team_id, match_id, kickoff_utc, scored, conceded,
           ROW_NUMBER() OVER (PARTITION BY team_id ORDER BY kickoff_utc, match_id) AS rn,
           CASE WHEN scored >= conceded THEN 1 ELSE 0 END AS unbeaten
    FROM fact_team_match
    WHERE scored IS NOT NULL AND conceded IS NOT NULL
),
islands AS (
    SELECT team_id, kickoff_utc, unbeaten,
           rn - ROW_NUMBER() OVER (PARTITION BY team_id, unbeaten ORDER BY rn) AS island
    FROM ordered
),
streaks AS (
    SELECT team_id, island,
           COUNT(*) AS unbeaten_matches,
           MIN(kickoff_utc) AS first_match,
           MAX(kickoff_utc) AS last_match
    FROM islands
    WHERE unbeaten = 1
    GROUP BY team_id, island
),
best AS (
    SELECT DISTINCT ON (team_id) team_id, unbeaten_matches, first_match, last_match
    FROM streaks
    ORDER BY team_id, unbeaten_matches DESC, first_match
)
SELECT t.team_name, b.unbeaten_matches,
       b.first_match::date AS from_date,
       b.last_match::date AS to_date
FROM best b
JOIN dim_team t ON t.team_id = b.team_id
ORDER BY b.unbeaten_matches DESC
LIMIT 10;

-- TASK 15: clubs promoted from 2. Bundesliga, with their first 1. Bundesliga season points and
-- Elo before promotion (rating after their last match before that 1. Bundesliga season started).
-- Promotions into 2011/12 show no Elo, because the 2010/11 2. Bundesliga has no scores.
WITH appearances AS (
    SELECT DISTINCT team_id, league_shortcut, season_start_year
    FROM fact_team_match
),
promoted AS (
    SELECT b1.team_id, b1.season_start_year AS first_bl1_season
    FROM appearances b1
    JOIN appearances b2
      ON b2.team_id = b1.team_id
     AND b2.league_shortcut = 'bl2'
     AND b2.season_start_year = b1.season_start_year - 1
    WHERE b1.league_shortcut = 'bl1'
      AND NOT EXISTS (
          SELECT 1 FROM appearances x
          WHERE x.team_id = b1.team_id
            AND x.league_shortcut = 'bl1'
            AND x.season_start_year = b1.season_start_year - 1)
),
season_points AS (
    SELECT league_shortcut, season_start_year, team_id,
           SUM(CASE WHEN scored > conceded THEN 3
                    WHEN scored = conceded THEN 1 ELSE 0 END) AS points
    FROM fact_team_match
    WHERE scored IS NOT NULL AND conceded IS NOT NULL
    GROUP BY league_shortcut, season_start_year, team_id
)
SELECT t.team_name, p.first_bl1_season,
       sp.points AS first_season_points,
       (SELECT ROUND(e.rating_after, 0)
        FROM elo_rating e
        JOIN fact_match f ON f.match_id = e.match_id
        WHERE e.team_id = p.team_id
          AND f.kickoff_utc < (SELECT MIN(kickoff_utc) FROM fact_match
                               WHERE league_shortcut = 'bl1'
                                 AND season_start_year = p.first_bl1_season)
        ORDER BY f.kickoff_utc DESC
        LIMIT 1) AS elo_before_promotion,
       EXISTS (SELECT 1 FROM appearances a
               WHERE a.team_id = p.team_id
                 AND a.league_shortcut = 'bl1'
                 AND a.season_start_year = p.first_bl1_season + 1) AS stayed_in_bl1_next_season
FROM promoted p
JOIN dim_team t ON t.team_id = p.team_id
LEFT JOIN season_points sp
  ON sp.team_id = p.team_id
 AND sp.league_shortcut = 'bl1'
 AND sp.season_start_year = p.first_bl1_season
ORDER BY p.first_bl1_season, t.team_name;

-- TASK 16: the highest Elo rating each club ever reached, top 10, with the date.
WITH peak AS (
    SELECT DISTINCT ON (e.team_id) e.team_id, e.rating_after, f.kickoff_utc
    FROM elo_rating e
    JOIN fact_match f ON f.match_id = e.match_id
    ORDER BY e.team_id, e.rating_after DESC, f.kickoff_utc
)
SELECT t.team_name, p.rating_after AS peak_elo, p.kickoff_utc::date AS reached_on
FROM peak p
JOIN dim_team t ON t.team_id = p.team_id
ORDER BY p.rating_after DESC
LIMIT 10;

-- TASK 17: test seasons 2019/20 to 2025/26, both leagues. The Elo favourite is the club with the
-- higher rating before kickoff, using the same 50-point home bonus as the backtest. Equal ratings are left out.
WITH test_matches AS (
    SELECT f.season_start_year, f.home_goals_ft, f.away_goals_ft,
           h.rating_before AS home_rating, a.rating_before AS away_rating
    FROM fact_match f
    JOIN elo_rating h ON h.match_id = f.match_id AND h.team_id = f.home_team_id
    JOIN elo_rating a ON a.match_id = f.match_id AND a.team_id = f.away_team_id
    WHERE f.is_finished AND f.home_goals_ft IS NOT NULL AND f.away_goals_ft IS NOT NULL
      AND f.season_start_year BETWEEN 2019 AND 2025
),
favourites AS (
    SELECT season_start_year, home_goals_ft, away_goals_ft,
           CASE WHEN home_rating + 50 > away_rating THEN 'home'
                WHEN home_rating + 50 < away_rating THEN 'away' END AS favourite
    FROM test_matches
)
SELECT season_start_year,
       COUNT(*) FILTER (WHERE favourite IS NOT NULL) AS matches_with_favourite,
       ROUND(100.0 * COUNT(*) FILTER (WHERE (favourite = 'home' AND home_goals_ft > away_goals_ft)
                                         OR (favourite = 'away' AND away_goals_ft > home_goals_ft))
             / NULLIF(COUNT(*) FILTER (WHERE favourite IS NOT NULL), 0), 1) AS favourite_won_pct
FROM favourites
GROUP BY ROLLUP (season_start_year)
ORDER BY season_start_year NULLS LAST;
