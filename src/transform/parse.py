"""Flatten raw OpenLigaDB JSON into plain rows, one list per table.

No database or network code here, so every function can be unit-tested.
"""
import json
from pathlib import Path

RAW_DIR = Path("data/raw")

# From the Step 1 check: halftime is 1 and full time is 2.
HALFTIME_RESULT_TYPE_ID = 1
FINAL_RESULT_TYPE_ID = 2

LEAGUES = {
    "bl1": {"league_name": "1. Bundesliga", "tier": 1},
    "bl2": {"league_name": "2. Bundesliga", "tier": 2},
}


def get_score(match, result_type_id):
    """Return (home, away) goals for one result type, or (None, None) if missing."""
    for result in match.get("matchResults") or []:
        if result.get("resultTypeID") == result_type_id:
            return result.get("pointsTeam1"), result.get("pointsTeam2")
    return None, None


def get_attendance(match):
    """numberOfViewers may be a number, an object, or null. Return an int or None."""
    value = match.get("numberOfViewers")
    if isinstance(value, dict):
        value = value.get("numberOfViewers")
    return value if isinstance(value, int) else None


def transform_match(match, league, season):
    """Flatten one match into a fact_match row, team rows and a venue row."""
    team1, team2 = match["team1"], match["team2"]
    home_ht, away_ht = get_score(match, HALFTIME_RESULT_TYPE_ID)
    home_ft, away_ft = get_score(match, FINAL_RESULT_TYPE_ID)
    location = match.get("location") or {}

    match_row = {
        "match_id": match["matchID"],
        "league_shortcut": league,
        "season_start_year": season,
        "matchday": match["group"]["groupOrderID"],
        "kickoff_utc": match.get("matchDateTimeUTC") or match.get("matchDateTime"),
        "home_team_id": team1["teamId"],
        "away_team_id": team2["teamId"],
        "home_goals_ht": home_ht,
        "away_goals_ht": away_ht,
        "home_goals_ft": home_ft,
        "away_goals_ft": away_ft,
        "is_finished": bool(match.get("matchIsFinished")),
        "attendance": get_attendance(match),
        "venue_id": location.get("locationID"),
        "last_update_utc": match.get("lastUpdateDateTime"),
    }

    teams = [
        {
            "team_id": team["teamId"],
            "team_name": team["teamName"],
            "short_name": team.get("shortName"),
            "icon_url": team.get("teamIconUrl"),
        }
        for team in (team1, team2)
    ]

    venue = None
    if location.get("locationID") is not None:
        venue = {
            "venue_id": location["locationID"],
            "city": location.get("locationCity"),
            "stadium": location.get("locationStadium"),
        }
    return match_row, teams, venue


def transform_goals(match):
    """Flatten the goals of one match into fact_goal rows.
    Goals without a usable score are skipped, but the match itself is kept."""
    rows = []
    for goal in match.get("goals") or []:
        if goal.get("scoreTeam1") is None or goal.get("scoreTeam2") is None:
            continue
        rows.append({
            "goal_id": goal["goalID"],
            "match_id": match["matchID"],
            "minute": goal.get("matchMinute"),
            "scorer_id": goal.get("goalGetterID"),
            "scorer_name": goal.get("goalGetterName"),
            "score_home_after": goal["scoreTeam1"],
            "score_away_after": goal["scoreTeam2"],
            "is_penalty": bool(goal.get("isPenalty")),
            "is_own_goal": bool(goal.get("isOwnGoal")),
            "is_overtime": bool(goal.get("isOvertime")),
        })
    return rows


def transform_all(raw_dir=RAW_DIR):
    """Read every saved match file. Return rows grouped by table name."""
    tables = {
        "dim_league": [{"league_shortcut": code, **info} for code, info in LEAGUES.items()],
        "fact_match": [],
        "fact_goal": [],
    }
    teams, venues = {}, {}

    for path in sorted(Path(raw_dir).glob("*_matches.json")):
        league, season_text, _ = path.name.split("_")
        season = int(season_text)
        for match in json.loads(path.read_text(encoding="utf-8")):
            match_row, team_rows, venue_row = transform_match(match, league, season)
            tables["fact_match"].append(match_row)
            tables["fact_goal"].extend(transform_goals(match))
            for team in team_rows:
                teams[team["team_id"]] = team
            if venue_row:
                venues[venue_row["venue_id"]] = venue_row

    tables["dim_team"] = list(teams.values())
    tables["dim_venue"] = list(venues.values())
    return tables