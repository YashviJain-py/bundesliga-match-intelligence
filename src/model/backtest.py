"""Backtest the Elo model: choose settings on the training seasons, then test once.

Training seasons 2010 to 2018 (2010 means 2010/11) decide K, the home bonus and
the draw rate, and give the baseline rates. Test seasons 2019 to 2025 are scored
once, with those settings. Nothing from the test seasons is used to make a choice.

Run with:  python -m src.model.backtest
"""
from sqlalchemy import text

from src.load.load_db import get_engine
from src.model.elo import expected_score, run_elo, save_elo_ratings

TRAIN_FIRST, TRAIN_LAST = 2010, 2018
TEST_FIRST, TEST_LAST = 2019, 2025

K_GRID = [10, 20, 30, 40]
HOME_BONUS_GRID = [0, 50, 100]

MATCH_SQL = text("""
    SELECT match_id, season_start_year, home_team_id, away_team_id,
           home_goals_ft, away_goals_ft
    FROM fact_match
    WHERE is_finished
      AND home_goals_ft IS NOT NULL
      AND away_goals_ft IS NOT NULL
    ORDER BY kickoff_utc, match_id
""")


def load_matches(engine):
    """Every finished match with both final scores, oldest first."""
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(MATCH_SQL).mappings()]


def in_seasons(match, first, last):
    """True if the match is in a season from first to last, inclusive."""
    return first <= match["season_start_year"] <= last


def pairs_in_seasons(matches, probabilities, first, last):
    """Pair each match with its predicted probabilities, keeping only the chosen seasons."""
    return [(m, p) for m, p in zip(matches, probabilities) if in_seasons(m, first, last)]


def outcome_of(match):
    """0 = home win, 1 = draw, 2 = away win."""
    home, away = match["home_goals_ft"], match["away_goals_ft"]
    if home > away:
        return 0
    if home == away:
        return 1
    return 2


def base_rates(matches):
    """Share of home wins, draws and away wins across these matches."""
    counts = [0, 0, 0]
    for match in matches:
        counts[outcome_of(match)] += 1
    return [count / len(matches) for count in counts]


def outcome_probabilities(expected, draw_rate):
    """Turn Elo's expected score into [home win, draw, away win] probabilities.

    Elo's expected score equals P(win) + 0.5 x P(draw). The draw share is fixed at
    the training draw rate, so the home win share is solved from the expected score.
    It is kept between 0 and its maximum, so the three always add up to 1.
    """
    home_win = min(max(expected - 0.5 * draw_rate, 0.0), 1.0 - draw_rate)
    away_win = 1.0 - draw_rate - home_win
    return [home_win, draw_rate, away_win]


def match_probabilities(results, home_bonus, draw_rate):
    """Probabilities for every match, from the ratings each team had before kickoff."""
    return [
        outcome_probabilities(
            expected_score(r["home_before"], r["away_before"], home_bonus), draw_rate)
        for r in results
    ]


def brier_score(probabilities, outcome):
    """Squared error across the three outcomes. 0 is perfect, 2 is the worst possible."""
    total = 0.0
    for index, probability in enumerate(probabilities):
        actual = 1.0 if index == outcome else 0.0
        total += (probability - actual) ** 2
    return total


def mean_brier(pairs):
    """Average Brier score over (match, probabilities) pairs. Lower is better."""
    total = sum(brier_score(probs, outcome_of(match)) for match, probs in pairs)
    return total / len(pairs)


def calibration_rows(pairs, buckets=10):
    """Group every predicted probability into buckets. Compare the average prediction
    in each bucket with how often that outcome happened. Each match gives three
    predictions (home win, draw, away win), so all three are counted."""
    counts = [0] * buckets
    predicted_total = [0.0] * buckets
    happened = [0] * buckets
    for match, probs in pairs:
        outcome = outcome_of(match)
        for index, probability in enumerate(probs):
            bucket = min(int(probability * buckets), buckets - 1)
            counts[bucket] += 1
            predicted_total[bucket] += probability
            if index == outcome:
                happened[bucket] += 1
    rows = []
    for bucket in range(buckets):
        if counts[bucket]:
            label = f"{bucket / buckets:.1f}-{(bucket + 1) / buckets:.1f}"
            rows.append((label, counts[bucket],
                         predicted_total[bucket] / counts[bucket],
                         happened[bucket] / counts[bucket]))
    return rows


def main():
    engine = get_engine()
    matches = load_matches(engine)
    train = [m for m in matches if in_seasons(m, TRAIN_FIRST, TRAIN_LAST)]
    home_rate, draw_rate, away_rate = base_rates(train)
    print(f"Training matches: {len(train)}")
    print(f"Training rates: home win {home_rate:.3f}, draw {draw_rate:.3f}, away win {away_rate:.3f}")

    # Step 1: choose K and the home bonus. Only the training seasons are scored.
    print("\nTraining grid (mean Brier score, lower is better):")
    best_score, best_k, best_bonus = None, None, None
    for k in K_GRID:
        for home_bonus in HOME_BONUS_GRID:
            results = run_elo(matches, k=k, home_bonus=home_bonus)
            probs = match_probabilities(results, home_bonus, draw_rate)
            score = mean_brier(pairs_in_seasons(matches, probs, TRAIN_FIRST, TRAIN_LAST))
            print(f"  K={k:<3} home bonus={home_bonus:<4} Brier={score:.4f}")
            if best_score is None or score < best_score:
                best_score, best_k, best_bonus = score, k, home_bonus
    print(f"\nChosen on training seasons: K={best_k}, home bonus={best_bonus}")

    # Step 2: test once with the chosen settings.
    results = run_elo(matches, k=best_k, home_bonus=best_bonus)
    elo_probs = match_probabilities(results, best_bonus, draw_rate)
    baseline_probs = [[home_rate, draw_rate, away_rate]] * len(matches)

    test_elo = pairs_in_seasons(matches, elo_probs, TEST_FIRST, TEST_LAST)
    test_base = pairs_in_seasons(matches, baseline_probs, TEST_FIRST, TEST_LAST)
    print(f"\nTest seasons {TEST_FIRST} to {TEST_LAST}: {len(test_elo)} matches")
    print(f"  Elo Brier score:      {mean_brier(test_elo):.4f}")
    print(f"  Baseline Brier score: {mean_brier(test_base):.4f}")

    print("\nBy season (Brier, lower is better):")
    print("  Season     Matches   Elo      Baseline")
    for year in range(TEST_FIRST, TEST_LAST + 1):
        season_elo = pairs_in_seasons(matches, elo_probs, year, year)
        season_base = pairs_in_seasons(matches, baseline_probs, year, year)
        label = f"{year}/{(year + 1) % 100:02d}"
        print(f"  {label}     {len(season_elo):<9} {mean_brier(season_elo):.4f}   "
              f"{mean_brier(season_base):.4f}")

    print("\nCalibration on test seasons (all three outcomes pooled):")
    print("  Predicted    Predictions   Avg predicted   Actually happened")
    for label, count, avg, actual in calibration_rows(test_elo):
        print(f"  {label}     {count:<13} {avg:.3f}           {actual:.3f}")

    saved = save_elo_ratings(engine, results, best_k)
    print(f"\nSaved {saved} rows to elo_rating.")


if __name__ == "__main__":
    main()