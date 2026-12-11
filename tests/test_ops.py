"""Offline checks for the shared weekly commands."""

import json
from pathlib import Path

import pytest

from nfl_advisor.alerts import compare_late
from nfl_advisor.board import build_board, lean_decision
from nfl_advisor.errors import OpsError
from nfl_advisor.games import load_completed_games
from nfl_advisor.grade import grade_log
from nfl_advisor.logging_ops import promote_draft, save_draft
from nfl_advisor.model import qb_table, rerate, starters_from_ratings
from nfl_advisor.synccheck import check_sync

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "data" / "fixtures"
PUB = ROOT / "data" / "published"


def load(path):
    return json.loads(Path(path).read_text())


def published_inputs():
    games = load(FIX / "completed_games.json")
    box = load(FIX / "box_pass.json")
    factors = load(FIX / "factors_by_game.json")
    qvals = qb_table(load(FIX / "qvals.json"))
    teams = load(ROOT / "teams.json")
    ratings = load(PUB / "ratings.json")
    return games, box, factors, qvals, teams, starters_from_ratings(ratings), ratings


def test_loader_includes_monday_dal_at_sea():
    games = load_completed_games(
        FIX / "games_missing_monday.json",
        FIX / "completed_schedule.json",
        FIX / "summaries",
    )
    monday = next(game for game in games if game["id"] == "401873108")
    assert monday["home"] == "SEA" and monday["hs"] == 36
    assert monday["away"] == "DAL" and monday["as_"] == 10
    assert len(games) == 193


def test_loader_fails_when_monday_is_missing():
    with pytest.raises(OpsError) as caught:
        load_completed_games(FIX / "games_missing_monday.json", FIX / "completed_schedule.json")
    assert "401873108" in str(caught.value)
    assert "192" in str(caught.value)
    assert "193" in str(caught.value)


def test_rerate_matches_published_overalls():
    games, box, factors, qvals, teams, starters, ratings = published_inputs()
    fitted = rerate(games, box, factors, qvals, teams, starters)
    assert fitted["n_games"] == 193
    assert "401873108" in fitted["game_ids"]
    assert fitted["base_home"] == 0.575
    assert fitted["totals_shade"]["pts"] == -0.37
    assert fitted["totals_shade"]["n"] == 161
    assert fitted["situational_cap"] == 3.0
    published = {team["abbr"]: team["overall"] for team in ratings["teams"]}
    assert set(published) == {row["abbr"] for row in fitted["teams"]}
    for row in fitted["teams"]:
        assert abs(row["overall"] - published[row["abbr"]]) <= 0.1


def test_skipping_home_prior_misses_published_base():
    games, box, factors, qvals, teams, starters, _ratings = published_inputs()
    fitted = rerate(games, box, factors, qvals, teams, starters, home_prior_n=0)
    assert abs(fitted["base_home_unrounded"] - 0.575) > 0.1


def test_den_spread_clears_only_one_home_edge():
    decision = lean_decision(-3.05, -2.13, 2.64)
    assert decision == {"spread": "pass", "total": "pass"}
    den = load(ROOT / "data" / "examples" / "den_at_nyj_week14.json")
    assert den["row"]["market"] == "DEN -3"
    assert den["row"]["new"]["spread_gap"] == -3.05
    assert den["row"]["new"]["hm_with_15"] == -2.13


def test_board_uses_the_lines_it_is_given_and_passes_den():
    ratings = load(PUB / "ratings.json")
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
    board = build_board(ratings, lines)
    row = board["games"][0]
    assert row["market"] == "DEN -3"
    assert row["lines_seen_at"] == lines["seen_at"]
    assert row["decision"]["spread"] == "pass"
    assert abs(row["spread_gap"]) >= 2.5
    assert abs(row["spread_gap_at_1_5"]) < 2.5

    def scoreboard(details):
        return {"events": [{
            "id": "401873120",
            "date": "2026-12-14T01:15:00Z",
            "competitions": [{
                "neutralSite": False,
                "competitors": [
                    {"homeAway": "home", "team": {"abbreviation": "CHI"}},
                    {"homeAway": "away", "team": {"abbreviation": "MIN"}},
                ],
                "odds": [{"details": details, "overUnder": 39.5}],
            }],
        }]}

    with pytest.raises(OpsError):
        build_board(ratings, scoreboard("MIN -6"))
    stamped = build_board(ratings, scoreboard("MIN -5.5"), seen_at="Dec 8, 2026 9:00 AM PT")
    assert stamped["games"][0]["market"] == "MIN -5.5"
    later = build_board(ratings, scoreboard("MIN -6"), seen_at="Dec 4, 2026")
    assert later["games"][0]["market"] == "MIN -6"
    assert later["lines_seen_at"] != stamped["lines_seen_at"]


def test_board_fills_situational_from_the_season_files_without_inventing_weather():
    ratings = load(PUB / "ratings.json")
    wk = load(ROOT / "wk14.json")
    event = wk["events"][0]
    comp = event["competitions"][0]
    market = comp["odds"][0]["details"]
    lines = {"events": [event]}
    board = build_board(ratings, lines, seen_at="Dec 4, 2026 snapshot", data_dir=str(ROOT))
    row = board["games"][0]
    assert row["market"] == market
    assert row["sit_home_pts"] is not None
    assert row["weather"] is None
    assert row["weather_missing"] is True


def test_grade_separates_ian_and_surfaces_den_mismatch():
    graded = grade_log(
        load(PUB / "picks.json"),
        load(FIX / "finals.json"),
        load(FIX / "week13_closes.json"),
    )
    assert graded["model_record"] == {"ats": {"w": 0, "l": 4, "p": 0}, "totals": {"w": 1, "l": 1, "p": 0}}
    assert graded["ian_record"] == {"w": 3, "l": 0, "p": 0}
    assert len(graded["ian_own_bets"]) == 3
    by_id = {row["espn_event_id"]: row for row in graded["model_picks"]}
    den = by_id["401873103"]
    assert den["result"] == "L"
    assert den["close_mismatch"]["summary_spread"] == "DEN -16.5"
    assert den["close_mismatch"]["odds_reads"][0]["spread"] == "DEN -17.5"
    assert den["clv_pts"] is None
    assert by_id["401873108"]["clv_pts"] == 0.5
    assert by_id["401873098"]["result"] == "W"
    assert by_id["401873098"]["clv_pts"] == 1.0
    assert by_id["401873099"]["result"] == "L"


def test_sync_check_fails_when_a_rating_is_altered():
    page = (PUB / "page_after.tsx").read_text()
    ratings = load(PUB / "ratings.json")
    picks = load(PUB / "picks.json")
    teams = load(ROOT / "teams.json")
    assert check_sync(page, ratings, picks, teams)["ok"] is True
    ratings["teams"][0]["overall"] = ratings["teams"][0]["overall"] + 0.5
    abbr = ratings["teams"][0]["abbr"]
    with pytest.raises(OpsError) as caught:
        check_sync(page, ratings, picks, teams)
    assert abbr in str(caught.value)


def test_draft_does_not_log_and_promote_respects_kickoff_and_the_monday_board():
    picks = load(PUB / "picks.json")
    assert len(picks["picks"]) == 6
    assert all(row["week"] == 13 for row in picks["picks"])
    notes = (ROOT / "data" / "examples" / "week14_early_notes.md").read_text()
    assert "NOT logged" in notes
    board = {
        "lines_seen_at": "Mon Dec 7, 2026 11:05 PM PT",
        "not_for_log": True,
        "reason": "Monday Dec 7 Week 14 early board was explicitly not logged.",
        "games": [{
            "id": "401873112",
            "game": "DEN at NYJ",
            "home": "NYJ",
            "away": "DEN",
            "week": 14,
            "kickoff": "2026-12-13T18:00:00Z",
            "market": "DEN -3",
            "market_total": 42.5,
            "decision": {"spread": "away", "total": "pass"},
            "implied_home_margin": -6.0,
            "spread_gap": -3.0,
        }],
    }
    draft = save_draft(board)
    assert "picks" not in draft
    with pytest.raises(OpsError):
        promote_draft(draft, picks, now="2026-12-08T12:00:00-08:00")
    open_draft = save_draft({**board, "not_for_log": False, "reason": None})
    with pytest.raises(OpsError):
        promote_draft(open_draft, picks, now="2026-12-14T18:00:00Z")
    updated, _marked, added = promote_draft(open_draft, picks, now="2026-12-08T12:00:00-08:00")
    assert len(added) == 1
    assert len(updated["picks"]) == 7
    assert len(picks["picks"]) == 6


def test_promote_spread_side_has_the_line_and_grades():
    """A bare team side ('DET') is not a line grade can read. Week comes from the board."""
    picks = {"picks": []}
    board = {
        "week": 14,
        "lines_seen_at": "Mon Dec 7, 2026 11:05 PM PT",
        "games": [
            {
                "id": "401873117",
                "game": "TEN at DET",
                "home": "DET",
                "away": "TEN",
                "kickoff": "2026-12-13T18:00:00Z",
                "market": "DET -8.5",
                "market_total": 55.5,
                "decision": {"spread": "home", "total": "pass"},
            },
            {
                "id": "401873116",
                "game": "TB at BAL",
                "home": "BAL",
                "away": "TB",
                "kickoff": "2026-12-13T18:00:00Z",
                "market": "BAL -2.5",
                "market_total": 43.5,
                "decision": {"spread": "away", "total": "under"},
            },
        ],
    }
    draft = save_draft(board)
    assert draft["week"] == 14
    assert "week" not in board["games"][0]
    updated, _marked, added = promote_draft(draft, picks, now="2026-12-08T12:00:00-08:00")
    spreads = {row["espn_event_id"]: row for row in added if row["type"] == "spread"}
    totals = [row for row in added if row["type"] == "total"]
    assert spreads["401873117"]["side"] == "DET -8.5"
    assert spreads["401873117"]["week"] == 14
    assert spreads["401873116"]["side"] == "TB +2.5"
    assert spreads["401873116"]["week"] == 14
    assert totals[0]["side"] == "Under 43.5"
    assert totals[0]["week"] == 14
    finals = {
        "401873117": {"home": "DET", "away": "TEN", "hs": 31, "as": 17},
        "401873116": {"home": "BAL", "away": "TB", "hs": 20, "as": 24},
    }
    graded = grade_log(updated, finals, {})
    results = {row["side"]: row["result"] for row in graded["model_picks"]}
    assert results["DET -8.5"] == "W"
    assert results["TB +2.5"] == "W"
    assert results["Under 43.5"] == "L"


def test_late_alert_is_silent_until_a_point_moves():
    qvals = qb_table(load(FIX / "qvals.json"))
    board = {"games": [{
        "id": "401873130",
        "game": "ATL at CLE",
        "home": "CLE",
        "away": "ATL",
        "implied_home_margin": 1.0,
        "implied_total_shaded": 44.0,
    }]}
    quiet = compare_late(board, {
        "qb": [{"team": "WSH", "from": "Jayden Daniels", "to": "Jayden Daniels", "confirmed": False, "player": "Jayden Daniels"}],
        "inactives": [{"team": "DET", "player": "Penei Sewell", "position": "LT", "value_pts": 1.0, "apply": False}],
    }, qvals)
    assert quiet["alerts"] == []
    assert quiet["message"] == "No number moved by a point."
    moved = compare_late(board, {
        "qb": [{"team": "ATL", "from": "Michael Penix Jr.", "to": "Andy Dalton", "confirmed": True}],
    }, qvals)
    assert len(moved["alerts"]) == 1
    assert moved["alerts"][0]["total_delta"] == -2.5
    assert moved["alerts"][0]["margin_delta"] == 2.5


def test_judgment_dataset_quotes_the_files_and_does_not_touch_ratings():
    cases = load(ROOT / "data" / "judgment" / "judgment_calls.json")
    questions = load(ROOT / "data" / "judgment" / "jev_questions.json")
    ids = [case["id"] for case in cases["cases"]]
    assert ids == [
        "atl-qb-who-starts",
        "atl-qb-swap-value",
        "questionable-qb1",
        "sewell-non-qb",
        "matchup-reasons",
        "den-home-edge",
    ]
    asked = [row["case_id"] for row in questions["questions"]]
    assert asked == ids
    for case, question in zip(cases["cases"], questions["questions"]):
        assert case["affects_published_ratings"] is False
        assert case["question"]["candidates"] == question["candidates"]
        assert case["unconfirmed"] or case["confirmed"]
        for item in case["evidence"]:
            text = (ROOT / item["path"]).read_text()
            assert item["contains"] in text
    assert any("scheme" in item.lower() for item in next(c for c in cases["cases"] if c["id"] == "matchup-reasons")["unconfirmed"])
