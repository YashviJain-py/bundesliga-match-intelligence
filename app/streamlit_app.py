"""Bundesliga Match Intelligence: a Streamlit app that reads only from PostgreSQL.

The app never calls the OpenLigaDB API. Every number comes from SQL.

Run with:  streamlit run app\\streamlit_app.py
"""
import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

LEAGUE_NAMES = {"bl1": "1. Bundesliga", "bl2": "2. Bundesliga"}
CLOSED_DOORS_SEASON = 2020  # 2020/21


@st.cache_resource
def get_engine():
    """One database connection setup, shared by every page."""
    return create_engine(os.environ["DATABASE_URL"])


@st.cache_data
def query(sql, params=None):
    """Run one read-only SQL query and return a DataFrame. Results are cached."""
    with get_engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params)


def season_label(start_year):
    """2024 becomes '2024/25'."""
    start = int(start_year)
    return f"{start}/{(start + 1) % 100:02d}"


@st.cache_data
def club_names():
    """Map team_id to club name."""
    teams = query("SELECT team_id, team_name FROM dim_team")
    return teams.set_index("team_id")["team_name"].to_dict()


def league_table(matches, up_to_matchday, names):
    """Build the league table from finished matches played up to one matchday."""
    played = matches[matches["matchday"] <= up_to_matchday]
    home = pd.DataFrame({
        "team": played["home_team_id"],
        "scored": played["home_goals_ft"],
        "conceded": played["away_goals_ft"],
    })
    away = pd.DataFrame({
        "team": played["away_team_id"],
        "scored": played["away_goals_ft"],
        "conceded": played["home_goals_ft"],
    })
    both = pd.concat([home, away], ignore_index=True)
    both["won"] = (both["scored"] > both["conceded"]).astype(int)
    both["drawn"] = (both["scored"] == both["conceded"]).astype(int)
    both["lost"] = (both["scored"] < both["conceded"]).astype(int)

    table = both.groupby("team").agg(
        played=("scored", "size"),
        won=("won", "sum"),
        drawn=("drawn", "sum"),
        lost=("lost", "sum"),
        scored=("scored", "sum"),
        conceded=("conceded", "sum"),
    ).reset_index()
    table["goal_diff"] = table["scored"] - table["conceded"]
    table["points"] = table["won"] * 3 + table["drawn"]
    table = table.sort_values(["points", "goal_diff", "scored"], ascending=False)
    table = table.reset_index(drop=True)
    table.insert(0, "pos", table.index + 1)
    table.insert(1, "club", table["team"].map(names))
    return table.drop(columns="team")


def time_machine_page():
    st.header("Time machine table")
    league = st.sidebar.selectbox("League", list(LEAGUE_NAMES), format_func=LEAGUE_NAMES.get)
    seasons = query(
        "SELECT DISTINCT season_start_year FROM fact_match "
        "WHERE league_shortcut = :league ORDER BY 1",
        {"league": league},
    )["season_start_year"].tolist()
    season = st.sidebar.selectbox("Season", seasons, index=len(seasons) - 1,
                                  format_func=season_label)

    matches = query("""
        SELECT matchday, home_team_id, away_team_id, home_goals_ft, away_goals_ft
        FROM fact_match
        WHERE league_shortcut = :league AND season_start_year = :season
          AND is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
    """, {"league": league, "season": int(season)})

    if matches.empty:
        st.warning(f"{season_label(season)} has no final scores in OpenLigaDB "
                   "(the known bl2 2010/11 gap).")
        return
    last_matchday = int(matches["matchday"].max())
    matchday = st.slider("Matchday", 1, last_matchday, last_matchday)
    st.caption(f"League table after matchday {matchday} of {last_matchday}.")
    st.dataframe(league_table(matches, matchday, club_names()), hide_index=True)


def team_profile_page():
    st.header("Team profile")
    names = club_names()
    clubs = sorted(names.values())
    default = clubs.index("FC Bayern München") if "FC Bayern München" in clubs else 0
    club = st.sidebar.selectbox("Club", clubs, index=default)
    team_id = int(next(tid for tid, name in names.items() if name == club))

    elo = query("""
        SELECT f.kickoff_utc,
               CAST(e.rating_after AS DOUBLE PRECISION) AS rating
        FROM elo_rating e
        JOIN fact_match f ON f.match_id = e.match_id
        WHERE e.team_id = :team
        ORDER BY f.kickoff_utc
    """, {"team": team_id})
    if elo.empty:
        st.info("No Elo ratings for this club.")
        return
    st.metric("Elo rating after the latest match", f"{elo['rating'].iloc[-1]:.0f}")
    fig = px.line(elo, x="kickoff_utc", y="rating", title=f"{club}: Elo rating after each match")
    fig.update_layout(xaxis_title="", yaxis_title="Elo rating")
    st.plotly_chart(fig)

    recent = query("""
        SELECT kickoff_utc, home_team_id, away_team_id, home_goals_ft, away_goals_ft
        FROM fact_match
        WHERE (home_team_id = :team OR away_team_id = :team)
          AND is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
        ORDER BY kickoff_utc DESC
        LIMIT 10
    """, {"team": team_id})
    rows = []
    for _, m in recent.iterrows():
        at_home = m["home_team_id"] == team_id
        scored = m["home_goals_ft"] if at_home else m["away_goals_ft"]
        conceded = m["away_goals_ft"] if at_home else m["home_goals_ft"]
        opponent = m["away_team_id"] if at_home else m["home_team_id"]
        rows.append({
            "date": m["kickoff_utc"].strftime("%Y-%m-%d"),
            "venue": "Home" if at_home else "Away",
            "opponent": names[int(opponent)],
            "score": f"{int(scored)}-{int(conceded)}",
            "result": "W" if scored > conceded else ("D" if scored == conceded else "L"),
        })
    st.subheader("Last 10 results")
    st.dataframe(pd.DataFrame(rows), hide_index=True)


def home_advantage_page():
    st.header("Home advantage")
    league = st.sidebar.selectbox("League", list(LEAGUE_NAMES), format_func=LEAGUE_NAMES.get)

    by_season = query("""
        SELECT season_start_year,
               COUNT(*) AS matches,
               CAST(AVG(CASE WHEN home_goals_ft > away_goals_ft THEN 1 ELSE 0 END)
                    AS DOUBLE PRECISION) AS home_win_rate
        FROM fact_match
        WHERE league_shortcut = :league
          AND is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
        GROUP BY season_start_year
        ORDER BY season_start_year
    """, {"league": league})
    by_season["season"] = by_season["season_start_year"].map(season_label)
    by_season["highlight"] = by_season["season_start_year"].map(
        lambda y: "2020/21" if y == CLOSED_DOORS_SEASON else "Other seasons")
    fig = px.bar(
        by_season, x="season", y="home_win_rate", color="highlight",
        color_discrete_map={"2020/21": "#d62728", "Other seasons": "#1f77b4"},
        title="Home win rate per season",
    )
    fig.update_layout(yaxis_tickformat=".0%", xaxis_title="",
                      yaxis_title="Home win rate", legend_title_text="")
    st.plotly_chart(fig)
    st.caption("Most of 2020/21 was played behind closed doors (public record, not shown in this data). "
               "Its home win rate is within the range of the other seasons.")

    st.subheader("How complete is the attendance data?")
    coverage = query("""
        SELECT season_start_year,
               COUNT(*) AS matches,
               COUNT(attendance) AS attendance_recorded,
               COUNT(*) FILTER (WHERE attendance = 0) AS recorded_as_zero,
               COUNT(*) FILTER (WHERE attendance > 0) AS with_spectators
        FROM fact_match
        WHERE league_shortcut = :league AND is_finished
        GROUP BY season_start_year
        ORDER BY season_start_year
    """, {"league": league})
    coverage["season"] = coverage["season_start_year"].map(season_label)
    coverage["share_recorded"] = coverage["attendance_recorded"] / coverage["matches"]
    fig2 = px.bar(coverage, x="season", y="share_recorded",
                  title="Share of matches with an attendance figure")
    fig2.update_layout(yaxis_tickformat=".0%", xaxis_title="", yaxis_title="Share recorded")
    st.plotly_chart(fig2)
    st.dataframe(
        coverage[["season", "matches", "attendance_recorded", "recorded_as_zero", "with_spectators"]],
        hide_index=True,
    )
    st.caption("Attendance is missing for most matches, and some seasons have none at all. "
               "Zeros in 2010/11 cannot be closed-door matches, so this field cannot identify "
               "closed-door games. The closed-door comparison is not shown.")
               
               
st.set_page_config(page_title="Bundesliga Match Intelligence", layout="wide")
st.title("Bundesliga Match Intelligence")
pages = {
    "Time machine table": time_machine_page,
    "Team profile": team_profile_page,
    "Home advantage": home_advantage_page,
}
choice = st.sidebar.radio("Page", list(pages))
pages[choice]()