"""Tests for the Elo model.

Run with:  python -m pytest tests -v
"""
from src.model.elo import (
    START_RATING,
    expected_score,
    goal_multiplier,
    run_elo,
    update_ratings,
)


def make_matches():
    """Ten made-up matches in kickoff order, between four teams (10, 20, 30, 40)."""
    return [
        {"match_id": 1, "home_team_id": 10, "away_team_id": 20, "home_goals_ft": 2, "away_goals_ft": 0},
        {"match_id": 2, "home_team_id": 30, "away_team_id": 40, "home_goals_ft": 1, "away_goals_ft": 1},
        {"match_id": 3, "home_team_id": 10, "away_team_id": 30, "home_goals_ft": 0, "away_goals_ft": 3},
        {"match_id": 4, "home_team_id": 40, "away_team_id": 20, "home_goals_ft": 2, "away_goals_ft": 2},
        {"match_id": 5, "home_team_id": 20, "away_team_id": 10, "home_goals_ft": 1, "away_goals_ft": 0},
        {"match_id": 6, "home_team_id": 30, "away_team_id": 20, "home_goals_ft": 0, "away_goals_ft": 1},
        {"match_id": 7, "home_team_id": 40, "away_team_id": 10, "home_goals_ft": 3, "away_goals_ft": 1},
        {"match_id": 8, "home_team_id": 10, "away_team_id": 40, "home_goals_ft": 2, "away_goals_ft": 2},
        {"match_id": 9, "home_team_id": 20, "away_team_id": 30, "home_goals_ft": 4, "away_goals_ft": 0},
        {"match_id": 10, "home_team_id": 30, "away_team_id": 40, "home_goals_ft": 1, "away_goals_ft": 0},
    ]


def test_new_team_starts_at_1500():
    results = run_elo(make_matches()[:1], k=20, home_bonus=0)
    assert results[0]["home_before"] == START_RATING
    assert results[0]["away_before"] == START_RATING


def test_goal_multiplier_grows_with_margin():
    assert goal_multiplier(0) == 1.0
    assert goal_multiplier(1) == 1.0
    assert goal_multiplier(-1) == 1.0
    assert goal_multiplier(2) == 1.5
    assert goal_multiplier(3) == 1.75


def test_equal_teams_expect_half_a_point_without_home_bonus():
    assert expected_score(1500, 1500, 0) == 0.5


def test_home_bonus_raises_expected_score():
    assert expected_score(1500, 1500, 60) > 0.5


def test_points_are_zero_sum():
    new_home, new_away = update_ratings(1500, 1400, 2, 1, k=20, home_bonus=60)
    assert abs((new_home + new_away) - 2900) < 1e-9


def test_hand_calculated_rating_change():
    """Equal teams, no home bonus, home wins 1-0.
    Change = K x margin multiplier x (actual - expected) = 20 x 1 x (1 - 0.5) = 10."""
    new_home, new_away = update_ratings(1500, 1500, 1, 0, k=20, home_bonus=0)
    assert new_home == 1510
    assert new_away == 1490


def test_changing_a_late_match_does_not_change_earlier_ratings():
    """Change match 9's result. Every rating used before match 9 must stay the same.
    Ratings after match 9 must change, which proves the test can actually fail."""
    original = make_matches()
    changed = make_matches()
    changed[8]["home_goals_ft"] = 0
    changed[8]["away_goals_ft"] = 5

    before_original = run_elo(original, k=20, home_bonus=60)
    before_changed = run_elo(changed, k=20, home_bonus=60)

    # Matches 1 to 9 (indexes 0 to 8): the ratings used to predict each one are identical.
    for a, b in zip(before_original[:9], before_changed[:9]):
        assert a["home_before"] == b["home_before"]
        assert a["away_before"] == b["away_before"]

    # Match 10 comes after the changed result, so its ratings must differ.
    assert before_original[9]["home_before"] != before_changed[9]["home_before"]