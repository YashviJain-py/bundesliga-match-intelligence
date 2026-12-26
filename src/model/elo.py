"""Elo rating model for Bundesliga matches.

Every team starts at 1500 rating points. After each finished match the two
teams trade points: the winner gains what the loser gives up. The size of the
move depends on how surprising the result was and on the goal margin.

Matches from both leagues are used, so a club promoted from bl2 keeps its rating.
"""
from sqlalchemy import text

from src.load.load_db import upsert

START_RATING = 1500.0


def goal_multiplier(goal_difference):
    """Bigger wins move ratings more. A draw or a one-goal win counts as 1."""
    margin = abs(goal_difference)
    if margin <= 1:
        return 1.0
    if margin == 2:
        return 1.5
    return (11 + margin) / 8


def expected_score(rating_home, rating_away, home_bonus):
    """Share of points the home side should earn, from 0 to 1.
    A win counts as 1, a draw as 0.5 and a defeat as 0.
    The home bonus is added to the home side's rating."""
    difference = (rating_home + home_bonus) - rating_away
    return 1.0 / (1.0 + 10 ** (-difference / 400.0))


def actual_score(home_goals, away_goals):
    """What really happened, in the same units as expected_score."""
    if home_goals > away_goals:
        return 1.0
    if home_goals == away_goals:
        return 0.5
    return 0.0


def update_ratings(rating_home, rating_away, home_goals, away_goals, k, home_bonus):
    """Return the two new ratings after one finished match.
    The points gained by one side are exactly the points lost by the other."""
    expected = expected_score(rating_home, rating_away, home_bonus)
    actual = actual_score(home_goals, away_goals)
    change = k * goal_multiplier(home_goals - away_goals) * (actual - expected)
    return rating_home + change, rating_away - change


def load_finished_matches(engine):
    """Return every finished match with both final scores, oldest first.
    Matches without a final score (the known bl2 2010/11 gap) are left out."""
    sql = text("""
        SELECT match_id, home_team_id, away_team_id, home_goals_ft, away_goals_ft
        FROM fact_match
        WHERE is_finished
          AND home_goals_ft IS NOT NULL
          AND away_goals_ft IS NOT NULL
        ORDER BY kickoff_utc, match_id
    """)
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(sql).mappings()]


def run_elo(matches, k, home_bonus):
    """Go through matches in kickoff order. For each match, record both teams'
    ratings before kickoff and after the result.

    The 'before' values are read before the match changes anything, so a
    prediction can only use matches that finished earlier. This is the
    no-leakage rule.
    """
    ratings = {}
    results = []
    for match in matches:
        home_id = match["home_team_id"]
        away_id = match["away_team_id"]
        home_before = ratings.get(home_id, START_RATING)
        away_before = ratings.get(away_id, START_RATING)
        home_after, away_after = update_ratings(
            home_before, away_before,
            match["home_goals_ft"], match["away_goals_ft"],
            k, home_bonus,
        )
        ratings[home_id] = home_after
        ratings[away_id] = away_after
        results.append({
            "match_id": match["match_id"],
            "home_team_id": home_id,
            "away_team_id": away_id,
            "home_before": home_before,
            "away_before": away_before,
            "home_after": home_after,
            "away_after": away_after,
        })
    return results


def save_elo_ratings(engine, results, k):
    """Write two elo_rating rows per match, one per team. Returns the row count."""
    rows = []
    for r in results:
        rows.append({
            "team_id": r["home_team_id"],
            "match_id": r["match_id"],
            "rating_before": round(r["home_before"], 2),
            "rating_after": round(r["home_after"], 2),
            "k_factor": int(k),
        })
        rows.append({
            "team_id": r["away_team_id"],
            "match_id": r["match_id"],
            "rating_before": round(r["away_before"], 2),
            "rating_after": round(r["away_after"], 2),
            "k_factor": int(k),
        })
    with engine.begin() as conn:
        upsert(conn, "elo_rating", rows, ["team_id", "match_id"])
    return len(rows)