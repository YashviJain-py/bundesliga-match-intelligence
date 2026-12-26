-- Indexes for the rolling-form query (task 14) and team lookups.
-- Safe to run more than once.

CREATE INDEX IF NOT EXISTS idx_fact_match_home_kickoff
    ON fact_match (home_team_id, kickoff_utc);

CREATE INDEX IF NOT EXISTS idx_fact_match_away_kickoff
    ON fact_match (away_team_id, kickoff_utc);