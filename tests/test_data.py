"""Tests for the parsers, and for one SQL query checked against a hand calculation.

Run with:  python -m pytest tests -v
"""
from sqlalchemy import create_engine, text

from src.quality.validate_points import COMPUTED_POINTS_SQL
from src.transform.parse import (
    get_attendance,
    get_score,
    transform_goals,
    transform_match,
)


def sample_match():
    """A made-up match shaped like an OpenLigaDB match object."""
    return {
        "matchID": 1001,
        "team1": {"teamId": 40, "teamName": "Team Home",
                  "shortName": "Home", "teamIconUrl": "https://example.com/home.svg"},
        "team2": {"teamId": 7, "teamName": "Team Away",
                  "shortName": "Away", "teamIconUrl": None},
        "group": {"groupOrderID": 5},
        "matchDateTimeUTC": "2024-09-14T13:30:00Z",
        "matchIsFinished": True,
        "numberOfViewers": None,
        "location": {"locationID": 77, "locationCity": "Testcity",
                     "locationStadium": "Test Stadium"},
        "lastUpdateDateTime": "2024-09-14T15:00:00Z",
        "matchResults": [
            {"resultTypeID": 1, "pointsTeam1": 2, "pointsTeam2": 0},
            {"resultTypeID": 2, "pointsTeam1": 3, "pointsTeam2": 0},
        ],
        "goals": [
            {"goalID": 1, "matchMinute": 12, "goalGetterID": 9, "goalGetterName": "Player A",
             "scoreTeam1": 1, "scoreTeam2": 0,
             "isPenalty": False, "isOwnGoal": False, "isOvertime": False},
            {"goalID": 2, "matchMinute": 40, "goalGetterID": 8, "goalGetterName": "Player B",
             "scoreTeam1": None, "scoreTeam2": None,
             "isPenalty": False, "isOwnGoal": False, "isOvertime": False},
        ],
    }


def test_get_score_finds_each_result_type():
    match = sample_match()
    assert get_score(match, 1) == (2, 0)  # halftime
    assert get_score(match, 2) == (3, 0)  # full time


def test_get_score_returns_none_when_result_type_missing():
    assert get_score(sample_match(), 99) == (None, None)


def test_attendance_accepts_number_object_or_null():
    assert get_attendance({"numberOfViewers": 25000}) == 25000
    assert get_attendance({"numberOfViewers": {"numberOfViewers": 30000}}) == 30000
    assert get_attendance({"numberOfViewers": None}) is None
    assert get_attendance({}) is None


def test_transform_match_flattens_fields():
    match_row, teams, venue = transform_match(sample_match(), "bl1", 2024)
    assert match_row["match_id"] == 1001
    assert match_row["matchday"] == 5
    assert match_row["home_team_id"] == 40
    assert match_row["away_team_id"] == 7
    assert match_row["home_goals_ht"] == 2
    assert match_row["home_goals_ft"] == 3
    assert match_row["away_goals_ft"] == 0
    assert match_row["attendance"] is None
    assert match_row["venue_id"] == 77
    assert len(teams) == 2
    assert venue["stadium"] == "Test Stadium"


def test_transform_goals_skips_goal_without_score():
    rows = transform_goals(sample_match())
    assert len(rows) == 1
    assert rows[0]["goal_id"] == 1
    assert rows[0]["score_home_after"] == 1
    assert rows[0]["is_penalty"] is False


def test_match_without_scores_is_kept_not_dropped():
    match = sample_match()
    match["matchResults"] = []
    match["goals"] = []
    match_row, _, _ = transform_match(match, "bl2", 2010)
    assert match_row["match_id"] == 1001
    assert match_row["home_goals_ft"] is None
    assert match_row["is_finished"] is True


def build_test_database():
    """A small in-memory database with five matches. Only three should count."""
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE fact_match (
                match_id INTEGER PRIMARY KEY,
                league_shortcut TEXT,
                season_start_year INTEGER,
                home_team_id INTEGER,
                away_team_id INTEGER,
                home_goals_ft INTEGER,
                away_goals_ft INTEGER,
                is_finished INTEGER
            )
        """))
        conn.execute(text("""
            INSERT INTO fact_match VALUES
            (1, 'bl1', 2024, 1, 2, 2, 0, 1),
            (2, 'bl1', 2024, 3, 1, 1, 1, 1),
            (3, 'bl1', 2024, 2, 1, 0, 3, 1),
            (4, 'bl1', 2024, 1, 2, 5, 0, 0),
            (5, 'bl1', 2024, 2, 3, NULL, NULL, 1)
        """))
    return engine


def test_points_sql_matches_hand_calculation():
    """Hand calculation for the three counted matches:
    Team 1: win 2-0 (3), draw 1-1 (1), win 3-0 away (3) = 7 points.
    Team 2: lost 0-2 (0), lost 0-3 (0) = 0 points.
    Team 3: draw 1-1 (1) = 1 point.
    Match 4 (not finished) and match 5 (no score) must be ignored."""
    engine = build_test_database()
    with engine.connect() as conn:
        rows = conn.execute(text(COMPUTED_POINTS_SQL)).mappings().all()
    points = {r["team_id"]: r["computed_points"] for r in rows}
    assert points == {1: 7, 2: 0, 3: 1}