"""Spread key numbers 3, 6, 7, 10, and 14 change how much a gap counts."""

import json
from pathlib import Path

from nfl_advisor.board import (
    KEY_CROSS_BOOST,
    adjust_spread_gap,
    build_board,
    key_number_note,
    keys_strictly_between,
    lean_decision,
)

ROOT = Path(__file__).resolve().parents[1]
PUB = ROOT / "data" / "published"


def test_dog_getting_plus_3_5_vs_our_number_inside_3_benefits():
    # Home favorite -3.5, dog +3.5. Our number is home -2.0, inside 3.
    market, implied = 3.5, 2.0
    raw = implied - market
    note = key_number_note(market, implied, raw)
    adjusted, _note = adjust_spread_gap(raw, market, implied)
    assert note["crossed"] == [3]
    assert note["lean_side"] == "away"
    assert note["getting_key"] is False
    assert abs(adjusted) == abs(raw) + KEY_CROSS_BOOST[3]
    assert abs(adjusted) > abs(raw)


def test_dog_getting_plus_2_5_that_loses_on_a_3_point_win_does_not_benefit():
    # Home favorite -2.5, dog +2.5. A 3-point favorite win loses. 3 is not crossed.
    market, implied = 2.5, 1.0
    raw = implied - market
    note = key_number_note(market, implied, raw)
    adjusted, _note = adjust_spread_gap(raw, market, implied)
    assert 3 not in note["crossed"]
    assert note["crossed"] == []
    assert adjusted == raw


def test_favorite_laying_exactly_3_is_worth_less():
    # Home lays 3. Our number is home -5.6, so the lean is the favorite laying 3.
    market, implied = 3.0, 5.6
    raw = implied - market
    note = key_number_note(market, implied, raw)
    adjusted, _note = adjust_spread_gap(raw, market, implied)
    assert note["market_on_key"] == 3
    assert note["lean_side"] == "home"
    assert note["laying_key"] is True
    assert note["getting_key"] is False
    assert abs(adjusted) < abs(raw)
    # Getting +3 is the other side of the same market, and it is worth more.
    dog_raw = -2.6
    dog_note = key_number_note(3.0, 0.4, dog_raw)
    dog_adjusted, _dog = adjust_spread_gap(dog_raw, 3.0, 0.4)
    assert dog_note["getting_key"] is True
    assert abs(dog_adjusted) > abs(dog_raw)


def test_market_on_7_records_getting_and_laying():
    laying_note = key_number_note(7.0, 9.2, 2.2)
    assert laying_note["market_on_key"] == 7
    assert laying_note["laying_key"] is True
    getting_note = key_number_note(7.0, 4.8, -2.2)
    assert getting_note["market_on_key"] == 7
    assert getting_note["getting_key"] is True
    assert getting_note["lean_side"] == "away"
    laying_adj, _ = adjust_spread_gap(2.2, 7.0, 9.2)
    getting_adj, _ = adjust_spread_gap(-2.2, 7.0, 4.8)
    assert abs(laying_adj) < 2.2
    assert abs(getting_adj) > 2.2


def test_favorite_flip_across_zero_counts_keys_on_both_sides():
    # Market home -1.5, our implied away favored by 4. Signed keys between -4 and +1.5.
    crossed = keys_strictly_between(1.5, -4.0)
    assert crossed == [-3.0]
    note = key_number_note(1.5, -4.0, -5.5)
    assert note["crossed"] == [3]
    assert note["crossed_signed"] == [-3.0]
    # A wider flip crosses 3 on both sides of zero.
    both = keys_strictly_between(4.2, -4.2)
    assert both == [-3.0, 3.0]
    both_note = key_number_note(4.2, -4.2, -8.4)
    assert both_note["crossed"] == [3]
    adjusted, _ = adjust_spread_gap(-8.4, 4.2, -4.2)
    assert abs(adjusted) == 8.4 + KEY_CROSS_BOOST[3] + KEY_CROSS_BOOST[3]


def test_crossing_10_or_14_gets_a_smaller_boost_than_crossing_3():
    raw = -2.2
    cross_3, _ = adjust_spread_gap(raw, 3.5, 1.3)
    cross_10, _ = adjust_spread_gap(raw, 10.5, 8.3)
    cross_14, _ = adjust_spread_gap(raw, 14.5, 12.3)
    boost_3 = abs(cross_3) - abs(raw)
    boost_10 = abs(cross_10) - abs(raw)
    boost_14 = abs(cross_14) - abs(raw)
    assert abs(boost_3 - KEY_CROSS_BOOST[3]) < 1e-9
    assert abs(boost_10 - KEY_CROSS_BOOST[10]) < 1e-9
    assert abs(boost_14 - KEY_CROSS_BOOST[14]) < 1e-9
    assert boost_10 < boost_3
    assert boost_14 < boost_3
    assert KEY_CROSS_BOOST[6] > KEY_CROSS_BOOST[10]
    assert KEY_CROSS_BOOST[7] > KEY_CROSS_BOOST[14]


def test_key_number_nudge_does_not_create_a_lean_from_a_tiny_gap():
    raw = -1.0
    adjusted, _ = adjust_spread_gap(raw, 3.5, 2.5)
    assert abs(adjusted) < 2.5
    decision = lean_decision(adjusted, adjusted, 0.0)
    assert decision["spread"] == "pass"


def test_adjusted_gap_still_needs_2_5_on_the_1_5_home_edge():
    fitted, _ = adjust_spread_gap(-2.6, 3.5, 0.9)
    alt, _ = adjust_spread_gap(-2.0, 3.5, 1.5)
    assert abs(fitted) >= 2.5
    assert abs(alt) < 2.5
    assert lean_decision(fitted, alt, 0.0)["spread"] == "pass"


def test_board_keeps_the_raw_gap_beside_the_adjusted_gap():
    ratings = json.loads((PUB / "ratings.json").read_text())
    lines = {
        "seen_at": "Mon Dec 7, 2026 11:05 PM PT",
        "source": "DraftKings via ESPN",
        "games": [{
            "id": "401873112",
            "home": "NYJ",
            "away": "DEN",
            "kickoff": "2026-12-13T18:00:00Z",
            "neutral": False,
            "market": "DEN -3",
            "total": 42.5,
            "sit_home_pts": 1.2,
        }],
    }
    row = build_board(ratings, lines)["games"][0]
    assert row["spread_gap"] is not None
    assert row["spread_gap_adjusted"] is not None
    assert row["key_numbers"]["market_on_key"] == 3
    assert row["decision"]["spread"] == "pass"
    assert abs(row["spread_gap_at_1_5"]) < 2.5
