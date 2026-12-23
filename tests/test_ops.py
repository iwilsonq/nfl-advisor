"""Offline checks for the shared weekly commands."""

import json
from pathlib import Path

import pytest

from nfl_advisor.alerts import compare_late
from nfl_advisor.board import build_board, lean_decision
from nfl_advisor.errors import OpsError
from nfl_advisor.games import load_completed_games
from nfl_advisor.factors_io import merge_week_factors
from nfl_advisor.grade import grade_log
from nfl_advisor.page_update import update_page
from nfl_advisor.situational import Situational
from nfl_advisor.synccheck import CURRENT_SHADE_MARKER, parse_current_shade
from nfl_advisor.cli import main
from nfl_advisor.logging_ops import parse_manual_adjust, parse_weather_adj, promote_draft, save_draft
from nfl_advisor.model import qb_table, rerate, starters_from_ratings
from nfl_advisor.synccheck import MODEL_RECORD_MARKER, check_sync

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


def _wind_board():
    return {
        "week": 14,
        "lines_seen_at": "Sun Dec 13, 2026",
        "games": [{
            "id": "401873111",
            "game": "CHI at MIA",
            "home": "MIA",
            "away": "CHI",
            "week": 14,
            "kickoff": "2026-12-13T18:00:00Z",
            "market": "CHI -15.5",
            "market_total": 44.5,
            "implied_home_margin": -10.0,
            "implied_total_shaded": 47.5,
            "spread_gap": 0.4,
            "spread_gap_at_1_5": 0.4,
            "total_gap": 3.0,
            "decision": {"spread": "pass", "total": "over"},
        }, {
            "id": "401873123",
            "game": "PIT at JAX",
            "home": "JAX",
            "away": "PIT",
            "week": 14,
            "kickoff": "2026-12-15T01:15:00Z",
            "market": "JAX -7",
            "market_total": 38.2,
            "implied_home_margin": 2.0,
            "implied_total_shaded": 41.2,
            "spread_gap": 0.2,
            "spread_gap_at_1_5": 0.2,
            "total_gap": 3.0,
            "decision": {"spread": "pass", "total": "over"},
        }],
    }


def test_manual_adjust_and_weather_adj_recompute_and_record_the_source():
    board = _wind_board()
    wind = parse_weather_adj("401873111:-1:16 mph wind, gusts to 27")
    rain = parse_weather_adj("401873123:-1.5:NWS rain")
    draft = save_draft(board, adjustments=[wind, rain])
    again = save_draft(board, adjustments=[wind, rain])
    assert draft["adjustments"] == again["adjustments"]
    assert [game["decision"] for game in draft["games"]] == [game["decision"] for game in again["games"]]
    assert board["games"][0]["decision"]["total"] == "over"
    assert board["games"][0]["implied_total_shaded"] == 47.5
    by_id = {row["id"]: row for row in draft["adjustments"]}
    chi = by_id["401873111"]
    assert chi["game"] == "CHI at MIA"
    assert chi["amount"] == -1.0
    assert chi["reason"] == "16 mph wind, gusts to 27"
    assert chi["source"] == "draft --weather-adj"
    assert chi["target"] == "total"
    chi_game = draft["games"][0]
    assert chi_game["implied_total_shaded"] == 46.5
    assert chi_game["total_gap"] == 2.0
    assert chi_game["decision"]["total"] == "pass"
    pit = by_id["401873123"]
    assert pit["amount"] == -1.5 and pit["reason"] == "NWS rain" and pit["source"] == "draft --weather-adj"
    assert draft["games"][1]["implied_total_shaded"] == 39.7
    assert draft["games"][1]["total_gap"] == 1.5
    assert draft["games"][1]["decision"]["total"] == "pass"
    manual = save_draft(board, adjustments=[parse_manual_adjust(
        "401873111:total:-1:16 mph wind, gusts to 27"
    )])
    recorded = manual["adjustments"][0]
    assert recorded["amount"] == -1.0
    assert recorded["reason"] == "16 mph wind, gusts to 27"
    assert recorded["source"] == "draft --manual-adjust"
    assert manual["games"][0]["decision"]["total"] == "pass"


def test_sync_check_uses_the_record_marker_and_names_it_when_missing():
    page = (PUB / "page_after.tsx").read_text()
    assert f"{MODEL_RECORD_MARKER}: ATS 0-4-0 totals 1-1-0" in page
    assert "totals 1-1" in page
    ratings = load(PUB / "ratings.json")
    picks = load(PUB / "picks.json")
    teams = load(ROOT / "teams.json")
    marked = page.replace(
        f"{MODEL_RECORD_MARKER}: ATS 0-4-0 totals 1-1-0",
        f"{MODEL_RECORD_MARKER}: ATS 0-4-0 totals 2-1-0",
    )
    picks["record"]["totals"] = {"w": 2, "l": 1, "p": 0}
    assert "totals 1-1" in marked
    assert check_sync(marked, ratings, picks, teams)["model_record"]["totals"] == {"w": 2, "l": 1, "p": 0}
    missing = page.replace(f"// {MODEL_RECORD_MARKER}: ATS 0-4-0 totals 1-1-0\n", "")
    with pytest.raises(OpsError) as caught:
        check_sync(missing, ratings, picks, teams)
    assert MODEL_RECORD_MARKER in str(caught.value)
    assert "refusing to guess" in str(caught.value)


def test_sync_check_relative_page_is_file_not_found_from_the_process_cwd(tmp_path, monkeypatch, capsys):
    assert main(["sync-check", "--page", str(PUB / "page_after.tsx")]) == 0
    monkeypatch.chdir(tmp_path)
    assert main(["sync-check", "--page", "page_after.tsx"]) == 1
    err = capsys.readouterr().err
    assert "FileNotFoundError" in err
    assert "process working directory" in err
    assert str(tmp_path) in err


def test_jev_answers_match_the_questions_and_do_not_touch_ratings():
    questions = load(ROOT / "data" / "judgment" / "jev_questions.json")
    answers = load(ROOT / "data" / "judgment" / "jev_answers.json")
    ratings_text = (PUB / "ratings.json").read_text()
    assert answers["affects_published_ratings"] is False
    assert answers["affects_pick_confidence"] is False
    statement = answers["what_jev_is"]
    assert "text-sourced facts" in statement
    assert "never pick confidence" in statement
    assert "never rewrites published ratings" in statement
    by_id = {row["case_id"]: row for row in answers["answers"]}
    assert [row["case_id"] for row in questions["questions"]] == list(by_id)
    for question in questions["questions"]:
        chosen = by_id[question["case_id"]]
        assert chosen["answer"] in question["candidates"]
        assert chosen["fact_check_only"] is True
    assert "Andy Dalton" == by_id["atl-qb-who-starts"]["answer"]
    assert ratings_text == (PUB / "ratings.json").read_text()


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


def test_grade_keeps_ian_bets_whose_result_is_a_string():
    """Ian's Week 13 bets store result as "W", not a nested result dict."""
    picks = load(PUB / "picks.json")
    bets = picks["ian_own_bets"]
    assert [bet["result"] for bet in bets] == ["W", "W", "W"]
    assert all(isinstance(bet["result"], str) for bet in bets)
    graded = grade_log(
        {"picks": [], "ian_own_bets": bets},
        {"401873109": {"home": "NE", "away": "MIN", "hs": 9, "as": 10}},
        {},
    )
    assert graded["pending"] == []
    assert graded["ian_record"] == {"w": 3, "l": 0, "p": 0}
    assert [row["espn_event_id"] for row in graded["ian_own_bets"]] == [
        "401873095", "401873096", "401873107",
    ]
    assert all(row["kept_from_log"] and row["result"] == "W" for row in graded["ian_own_bets"])
    assert graded["ian_own_bets"][0]["final_score"] == bets[0]["final_score"]
    assert graded["ian_own_bets"][0]["close"] == bets[0]["closing_line"]


def test_grade_keeps_recorded_results_and_names_pending_picks():
    graded = grade_log(
        {
            "picks": [
                {
                    "espn_event_id": "401873103",
                    "game": "MIA at DEN",
                    "week": 13,
                    "type": "spread",
                    "side": "MIA +16.5",
                    "status": "graded",
                    "result": {"result": "L", "final_score": "DEN 41, MIA 10", "margin_vs_line": -14.5},
                },
                {
                    "espn_event_id": "401873109",
                    "game": "MIN at NE",
                    "week": 14,
                    "type": "total",
                    "side": "Under 39.5",
                },
                {
                    "espn_event_id": "401873123",
                    "game": "PIT at JAX",
                    "week": 14,
                    "type": "spread",
                    "side": "PIT +6.5",
                },
            ],
        },
        {"401873109": {"home": "NE", "away": "MIN", "hs": 9, "as": 10}},
        {},
    )
    assert graded["model_record"]["ats"]["l"] == 1
    assert graded["model_record"]["totals"] == {"w": 1, "l": 0, "p": 0}
    kept = next(row for row in graded["model_picks"] if row["espn_event_id"] == "401873103")
    assert kept["kept_from_log"] is True and kept["result"] == "L"
    fresh = next(row for row in graded["model_picks"] if row["espn_event_id"] == "401873109")
    assert fresh["result"] == "W"
    assert graded["pending"] == [{
        "espn_event_id": "401873123",
        "game": "PIT at JAX",
        "record": "model",
        "type": "spread",
        "side": "PIT +6.5",
        "note": "no final for 401873123; still pending",
    }]


def test_shade_marker_ignores_a_pick_row_and_fails_when_missing():
    page = (PUB / "page_after.tsx").read_text()
    assert parse_current_shade(page) == (-0.37, 0.575)
    decoy = 'pick row shade −0.37\n{/* nfl-advisor-current-shade: −0.67 base-home: 0.788 */}\n'
    assert parse_current_shade(decoy) == (-0.67, 0.788)
    with pytest.raises(OpsError) as caught:
        parse_current_shade("the old line says shade −0.37 and base home 0.575")
    assert CURRENT_SHADE_MARKER in str(caught.value)
    assert "refusing to guess" in str(caught.value)


def test_week_factors_replace_only_this_week(tmp_path):
    ratings = load(PUB / "ratings.json")
    path = tmp_path / "factors_by_game.json"
    path.write_text(json.dumps({
        "401872656": {"id": "401872656", "home_pts": 123, "note": "past"},
        "401873109": {"id": "401873109", "home_pts": 0},
    }))
    engine = Situational(data_dir=str(ROOT), fetch_weather=False)
    expected = engine.game_factors(
        "401873109",
        use_weather=True,
        ratings={team["abbr"]: team["overall"] for team in ratings["teams"]},
        starters={team["abbr"]: team["starting_qb"] for team in ratings["teams"]},
    )
    from nfl_advisor.fetch import _write_json
    written, fresh, missing = merge_week_factors(ROOT, ["401873109", "999"], ratings, path)
    assert missing == ["999"]
    _write_json(path, written)
    saved = json.loads(path.read_text())
    assert saved["401872656"] == {"id": "401872656", "home_pts": 123, "note": "past"}
    assert saved["401873109"]["home_pts"] == expected["home_pts"]
    assert fresh["401873109"]["home_pts"] == expected["home_pts"]
    text = path.read_text()
    written_again, _, _ = merge_week_factors(ROOT, ["401873109"], ratings, path)
    _write_json(path, written_again)
    assert path.read_text() == text


def test_page_update_is_deterministic_and_refuses_protected_paths(tmp_path):
    ratings = {
        "base_home": 0.788,
        "totals_shade": {"pts": -0.67},
        "teams": [{
            "team": "Chicago Bears", "record": "10-3", "point_diff": -4,
            "overall": 6.9, "offense": -1.2, "defense": 8.1, "starting_qb": "Caleb Williams",
        }],
    }
    picks = {"record": {"ats": {"w": 0, "l": 0, "p": 0}, "totals": {"w": 0, "l": 0, "p": 0}}}
    grade = {
        "model_record": {"ats": {"w": 2, "l": 6, "p": 0}, "totals": {"w": 5, "l": 1, "p": 0}},
        "model_picks": [{
            "game": "MIN at NE",
            "side": "Under 39.5",
            "result": "W",
            "final_score": "total 19",
            "margin_vs_line": 20.5,
            "close": 39.5,
            "clv_pts": 0,
        }],
    }
    page = "\n".join([
        "const TEAMS: Team[] = [",
        '  { name: "Old", rec: "0-0", pd: 1, ovr: 0.0, off: 0.0, def: 0.0, qb: "Nobody" },',
        "];",
        "shade −0.37 on a logged pick",
        "{/* nfl-advisor-model-record: ATS 0-4-0 totals 1-1-0 */}",
        "{/* nfl-advisor-current-shade: -0.37 base-home: 0.575 */}",
        'const PICKS: string[][] = [',
        '  ["MIN at NE","Thu","Under 39.5","39.5","36.4","3.1","Pending","note"],',
        "];",
        "",
    ])
    updated = update_page(page, ratings, picks, grade)
    again = update_page(updated, ratings, picks, grade)
    assert again == updated
    assert 'name: "Chicago Bears"' in updated
    assert "pd: -4" in updated
    assert "off: -1.2" in updated
    assert "nfl-advisor-model-record: ATS 2-6-0 totals 5-1-0" in updated
    assert "nfl-advisor-current-shade: -0.67 base-home: 0.788" in updated
    assert "shade −0.37 on a logged pick" in updated
    assert '"Pending"' not in updated
    assert "Win · total 19" in updated
    from nfl_advisor.cli import _refuse_page_out
    page_path = tmp_path / "page.tsx"
    page_path.write_text(page)
    with pytest.raises(OpsError):
        _refuse_page_out(tmp_path / "ratings.json", page_path)
    with pytest.raises(OpsError):
        _refuse_page_out(tmp_path / "picks.json", page_path)
    with pytest.raises(OpsError):
        _refuse_page_out(page_path, page_path)


def test_grade_ian_totals_bet_without_side():
    """Ian's own totals store the wager in bet, with no side field."""
    graded = grade_log(
        {
            "picks": [{
                "espn_event_id": "401873109",
                "game": "MIN at NE",
                "week": 14,
                "type": "total",
                "side": "Under 39.5",
            }],
            "ian_own_bets": [
                {
                    "espn_event_id": "401873201",
                    "game": "HOU at WSH",
                    "week": 15,
                    "type": "total",
                    "bet": "Over 44.5",
                    "in_model_record": False,
                },
                {
                    "espn_event_id": "401873202",
                    "game": "LAC at LV",
                    "week": 15,
                    "type": "total",
                    "bet": "Under 43.5",
                    "in_model_record": False,
                },
            ],
        },
        {
            "401873109": {"home": "NE", "away": "MIN", "hs": 9, "as": 10},
            "401873201": {"home": "WSH", "away": "HOU", "hs": 20, "as": 27},
            "401873202": {"home": "LV", "away": "LAC", "hs": 17, "as": 24},
        },
        {
            "401873201": {"summary_total": 45.5},
            "401873202": {"summary_total": 43.5},
        },
    )
    assert graded["model_record"] == {
        "ats": {"w": 0, "l": 0, "p": 0},
        "totals": {"w": 1, "l": 0, "p": 0},
    }
    assert graded["model_picks"][0]["side"] == "Under 39.5"
    assert graded["model_picks"][0]["result"] == "W"
    assert graded["ian_record"] == {"w": 2, "l": 0, "p": 0}
    by_id = {row["espn_event_id"]: row for row in graded["ian_own_bets"]}
    assert by_id["401873201"]["side"] == "Over 44.5"
    assert by_id["401873201"]["result"] == "W"
    assert by_id["401873201"]["record"] == "ian"
    assert by_id["401873202"]["side"] == "Under 43.5"
    assert by_id["401873202"]["result"] == "W"
    assert by_id["401873202"]["record"] == "ian"
    assert all(row["espn_event_id"] != "401873201" for row in graded["model_picks"])


def test_page_update_fills_pending_logged_cells():
    ratings = {
        "base_home": 0.788,
        "totals_shade": {"pts": -0.67},
        "teams": [{
            "team": "Chicago Bears", "record": "10-3", "point_diff": -4,
            "overall": 6.9, "offense": -1.2, "defense": 8.1, "starting_qb": "Caleb Williams",
        }],
    }
    picks = {"record": {"ats": {"w": 0, "l": 0, "p": 0}, "totals": {"w": 0, "l": 0, "p": 0}}}
    grade = {
        "model_record": {"ats": {"w": 2, "l": 6, "p": 0}, "totals": {"w": 5, "l": 1, "p": 0}},
        "model_picks": [
            {
                "game": "MIN at NE",
                "side": "Under 39.5",
                "result": "W",
                "final_score": "total 19",
                "margin_vs_line": 20.5,
                "close": 39.5,
                "clv_pts": 0,
            },
            {
                "game": "PIT at JAX",
                "side": "PIT +6.5",
                "result": "L",
                "final_score": "JAX 27, PIT 20",
                "margin_vs_line": -0.5,
                "close": "JAX -6.5",
                "clv_pts": 0,
            },
        ],
    }
    other = '  ["DAL at SEA","Mon","DAL +7","7","4.0","3.0","Pending · logged Sun Dec 20","keep"],'
    page = "\n".join([
        "const TEAMS: Team[] = [",
        '  { name: "Old", rec: "0-0", pd: 1, ovr: 0.0, off: 0.0, def: 0.0, qb: "Nobody" },',
        "];",
        "{/* nfl-advisor-model-record: ATS 0-4-0 totals 1-1-0 */}",
        "{/* nfl-advisor-current-shade: -0.37 base-home: 0.575 */}",
        "const PICKS: string[][] = [",
        '  ["MIN at NE","Thu","Under 39.5","39.5","36.4","3.1","Pending · logged Sat Dec 19","note"],',
        '  ["PIT at JAX","Sun","PIT +6.5","6.5","3.2","3.3","Pending","other"],',
        other,
        "];",
        "",
    ])
    updated = update_page(page, ratings, picks, grade)
    again = update_page(updated, ratings, picks, grade)
    assert again == updated
    assert "Win · total 19" in updated
    assert "Loss · JAX 27, PIT 20" in updated
    assert '"Pending · logged Sat Dec 19"' not in updated
    assert '"Pending"' not in updated
    assert other in updated

