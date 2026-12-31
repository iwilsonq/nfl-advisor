"""Offline checks for QB caveats, --date filters, and verify-input."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from nfl_advisor.board import build_board, lean_decision
from nfl_advisor.cli import main
from nfl_advisor.errors import OpsError
from nfl_advisor.gameday import filter_games_by_date, local_game_date
from nfl_advisor.logging_ops import promote_draft, save_draft
from nfl_advisor.qb_caveat import team_qb_caveat
from nfl_advisor.verify import payload_from_sources
from nfl_advisor.verify_input import build_verify_input, run_verify_input

ROOT = Path(__file__).resolve().parents[1]
PUB = ROOT / "data" / "published"


def load(path):
    return json.loads(Path(path).read_text())


def _ratings():
    return load(PUB / "ratings.json")


def _line(game_id, away, home, kickoff, market, total, sit=0.0):
    return {
        "id": game_id,
        "home": home,
        "away": away,
        "kickoff": kickoff,
        "neutral": False,
        "market": market,
        "total": total,
        "sit_home_pts": sit,
    }


def test_snf_utc_rollover_is_sunday_in_new_york():
    assert str(local_game_date("2026-12-28T01:20Z")) == "2026-12-27"
    assert str(local_game_date("2026-12-28T01:20Z", "America/Los_Angeles")) == "2026-12-27"
    games = [
        {"id": "afternoon", "kickoff": "2026-12-27T18:00:00Z"},
        {"id": "snf", "kickoff": "2026-12-28T01:20Z"},
        {"id": "monday", "kickoff": "2026-12-29T01:15Z"},
    ]
    sunday = filter_games_by_date(games, "2026-12-27")
    assert [game["id"] for game in sunday] == ["afternoon", "snf"]
    monday = filter_games_by_date(games, "2026-12-28")
    assert [game["id"] for game in monday] == ["monday"]
    assert [game["id"] for game in filter_games_by_date(games, None)] == [
        "afternoon", "snf", "monday",
    ]


def test_board_qb_caveat_does_not_change_the_number_or_the_decision():
    ratings = _ratings()
    lines = {
        "seen_at": "Sat Dec 26, 2026",
        "source": "fixture",
        "games": [
            _line("401873144", "CAR", "PIT", "2026-12-27T18:00:00Z", "PIT -2.5", 42.5, 0.4),
            _line("401873151", "NE", "NYJ", "2026-12-27T18:00:00Z", "NE -1.5", 36.5, -0.2),
            _line("401873112", "DEN", "NYJ", "2026-12-13T18:00:00Z", "DEN -3", 42.5, 1.2),
        ],
    }
    board = build_board(ratings, lines, week=16)
    by_id = {row["id"]: row for row in board["games"]}

    pit = by_id["401873144"]
    assert pit["qb_experience_warning"] is True
    assert any(flag["team"] == "PIT" and "backup" in flag["kinds"] for flag in pit["qb_caveats"])
    ne = by_id["401873151"]
    assert ne["qb_experience_warning"] is True
    assert any(flag["team"] == "NE" and flag["starting_qb"] == "Tommy DeVito" for flag in ne["qb_caveats"])

    den = by_id["401873112"]
    assert den["decision"]["spread"] == "pass"
    assert den["qb_experience_warning"] is False
    assert den["qb_caveats"] == []

    quiet = deepcopy(ratings)
    for team in quiet["teams"]:
        if team["abbr"] in {"PIT", "NE"}:
            team["qb_note"] = ""
            team["qb_status"] = "starting"
    silent = build_board(quiet, lines, week=16)
    silent_by_id = {row["id"]: row for row in silent["games"]}
    for gid in ("401873144", "401873151", "401873112"):
        left, right = by_id[gid], silent_by_id[gid]
        for key in (
            "implied_home_margin", "implied_total_shaded", "spread_gap", "spread_gap_at_1_5",
            "spread_gap_adjusted", "total_gap", "raw_total", "decision",
        ):
            assert left[key] == right[key]
        assert left["decision"] == lean_decision(
            left["spread_gap_adjusted"], left["spread_gap_at_1_5_adjusted"], left["total_gap"]
        )

    over_lines = {
        "seen_at": "Sat Dec 26, 2026",
        "source": "fixture",
        "games": [_line("401873144", "CAR", "PIT", "2026-12-27T18:00:00Z", "PIT -2.5", 20.0, 0.0)],
    }
    over_board = build_board(ratings, over_lines, week=16)
    over_row = over_board["games"][0]
    assert over_row["decision"]["total"] == "over"
    assert over_row["over_lean_qb_caveat"] is True
    silent_over = build_board(quiet, over_lines, week=16)["games"][0]
    assert silent_over["implied_total_shaded"] == over_row["implied_total_shaded"]
    assert silent_over["decision"] == over_row["decision"]
    assert silent_over["over_lean_qb_caveat"] is False


def test_questionable_qb1_is_not_a_backup_start_and_overrides_can_flag_first_start():
    ratings = _ratings()
    wsh = next(team for team in ratings["teams"] if team["abbr"] == "WSH")
    assert wsh["qb_status"] == "questionable"
    assert team_qb_caveat("WSH", wsh) is None
    sea = next(team for team in ratings["teams"] if team["abbr"] == "SEA")
    assert team_qb_caveat("SEA", sea) is None

    lines = {
        "seen_at": "fixture",
        "games": [_line("1", "NYJ", "MIA", "2026-12-27T18:00:00Z", "NYJ -3", 40.5, 0.0)],
    }
    flagged = build_board(
        ratings, lines, week=16,
        injury_doc={"starters": {"NYJ": {"starting_qb": "Cade Klubnik", "first_start": True, "rookie": True}}},
    )
    row = flagged["games"][0]
    nyj = next(flag for flag in row["qb_caveats"] if flag["team"] == "NYJ")
    assert "rookie" in nyj["kinds"] or "first_time" in nyj["kinds"]
    plain = build_board(ratings, lines, week=16)["games"][0]
    assert plain["implied_home_margin"] == row["implied_home_margin"]
    assert plain["implied_total_shaded"] == row["implied_total_shaded"]
    assert plain["decision"] == row["decision"]


def test_board_date_filter_keeps_snf_on_sunday_and_omit_keeps_the_week(tmp_path):
    ratings = _ratings()
    lines = {
        "seen_at": "Sun Dec 27, 2026",
        "source": "fixture",
        "games": [
            _line("401873151", "NE", "NYJ", "2026-12-27T18:00:00Z", "NE -1.5", 36.5, 0.0),
            _line("401873154", "JAX", "DAL", "2026-12-28T01:20Z", "DAL -3", 48.5, 0.0),
            _line("401873155", "NYG", "DET", "2026-12-29T01:15Z", "DET -7", 45.5, 0.0),
        ],
    }
    sunday = build_board(ratings, lines, week=16, date="2026-12-27")
    assert [game["id"] for game in sunday["games"]] == ["401873151", "401873154"]
    assert sunday["game_date"] == "2026-12-27"
    week = build_board(ratings, lines, week=16)
    assert [game["id"] for game in week["games"]] == ["401873151", "401873154", "401873155"]
    assert "game_date" not in week

    lines_path = tmp_path / "lines.json"
    lines_path.write_text(json.dumps(lines))
    out = tmp_path / "board.json"
    assert main([
        "board", "--week", "16", "--lines", str(lines_path),
        "--ratings", str(PUB / "ratings.json"), "--data-dir", "",
        "--date", "2026-12-27", "--out", str(out),
    ]) == 0
    written = json.loads(out.read_text())
    assert [game["id"] for game in written["games"]] == ["401873151", "401873154"]


def test_draft_and_promote_date_filter_sunday_without_logging_monday():
    board = {
        "week": 16,
        "lines_seen_at": "fixture",
        "games": [
            {
                "id": "401873151",
                "game": "NE at NYJ",
                "home": "NYJ",
                "away": "NE",
                "week": 16,
                "kickoff": "2026-12-27T18:00:00Z",
                "market": "NE -1.5",
                "market_total": 36.5,
                "implied_home_margin": 1.0,
                "implied_total_shaded": 40.0,
                "spread_gap": 0.2,
                "spread_gap_at_1_5": 0.2,
                "total_gap": 3.5,
                "decision": {"spread": "pass", "total": "over"},
            },
            {
                "id": "401873154",
                "game": "JAX at DAL",
                "home": "DAL",
                "away": "JAX",
                "week": 16,
                "kickoff": "2026-12-28T01:20Z",
                "market": "DAL -3",
                "market_total": 48.5,
                "implied_home_margin": 6.0,
                "implied_total_shaded": 45.0,
                "spread_gap": 3.0,
                "spread_gap_at_1_5": 3.0,
                "spread_gap_adjusted": 3.0,
                "spread_gap_at_1_5_adjusted": 3.0,
                "total_gap": -3.5,
                "decision": {"spread": "home", "total": "under"},
            },
            {
                "id": "401873155",
                "game": "NYG at DET",
                "home": "DET",
                "away": "NYG",
                "week": 16,
                "kickoff": "2026-12-29T01:15Z",
                "market": "DET -7",
                "market_total": 45.5,
                "implied_home_margin": 10.0,
                "implied_total_shaded": 42.0,
                "spread_gap": 3.0,
                "spread_gap_at_1_5": 3.0,
                "spread_gap_adjusted": 3.0,
                "spread_gap_at_1_5_adjusted": 3.0,
                "total_gap": -3.5,
                "decision": {"spread": "home", "total": "under"},
            },
        ],
    }
    sunday_draft = save_draft(board, date="2026-12-27")
    assert [game["id"] for game in sunday_draft["games"]] == ["401873151", "401873154"]
    full_draft = save_draft(board)
    assert [game["id"] for game in full_draft["games"]] == ["401873151", "401873154", "401873155"]

    picks = {"picks": []}
    updated, marked, added = promote_draft(
        full_draft, picks, now="2026-12-27T12:00:00-05:00", date="2026-12-27",
    )
    ids = {row["espn_event_id"] for row in added}
    assert ids == {"401873151", "401873154"}
    assert marked["promoted"] is False
    assert "2026-12-27" in marked["promoted_dates"]
    later, done, monday = promote_draft(
        marked, updated, now="2026-12-27T12:00:00-05:00", date="2026-12-28",
    )
    assert {row["espn_event_id"] for row in monday} == {"401873155"}
    assert done["promoted"] is True
    assert len(later["picks"]) == len(added) + len(monday)


def test_verify_input_round_trips_into_verify_loader(tmp_path):
    board = {
        "week": 16,
        "lines_seen_at": "Sun Dec 27, 2026 10:00 AM ET",
        "lines_source": "fixture",
        "games": [
            {
                "id": "401873151",
                "game": "NE at NYJ",
                "home": "NYJ",
                "away": "NE",
                "kickoff": "2026-12-27T18:00:00Z",
                "market": "NE -1.5",
                "market_total": 36.5,
                "decision": {"spread": "pass", "total": "pass"},
            },
            {
                "id": "401873154",
                "game": "JAX at DAL",
                "home": "DAL",
                "away": "JAX",
                "kickoff": "2026-12-28T01:20Z",
                "market": "DAL -3",
                "market_total": 48.5,
                "decision": {"spread": "pass", "total": "pass"},
            },
            {
                "id": "401873155",
                "game": "NYG at DET",
                "home": "DET",
                "away": "NYG",
                "kickoff": "2026-12-29T01:15Z",
                "market": "DET -7",
                "market_total": 45.5,
                "decision": {"spread": "pass", "total": "pass"},
            },
        ],
    }
    lines = {
        "seen_at": "Sun Dec 27, 2026 10:00 AM ET",
        "source": "VegasInsider median across books",
        "games": [
            {"id": "401873151", "market": "NE -1.5", "total": 36.5, "home": "NYJ", "away": "NE",
             "kickoff": "2026-12-27T18:00:00Z"},
            {"id": "401873154", "market": "DAL -3", "total": 48.5, "home": "DAL", "away": "JAX",
             "kickoff": "2026-12-28T01:20Z"},
            {"id": "401873155", "market": "DET -7", "total": 45.5, "home": "DET", "away": "NYG",
             "kickoff": "2026-12-29T01:15Z"},
        ],
    }
    injuries = {
        "games": {
            "401873151": {
                "injuries": [{
                    "team": {"abbreviation": "NE"},
                    "injuries": [{
                        "status": "Out",
                        "athlete": {"displayName": "Drake Maye"},
                        "details": {"type": "Fibula"},
                    }],
                }],
            },
            "401873154": {"injuries": []},
            "401873155": {"injuries": []},
        }
    }
    weather_dir = tmp_path / "weather"
    weather_dir.mkdir()
    (weather_dir / "401873151.json").write_text(json.dumps({
        "temp_f": 41.0, "wind_mph": 12.0, "gust_mph": 20.0, "precip_mm_h": 0.0,
        "kind": "forecast", "source_url": "https://api.weather.gov/gridpoints/OKX/1,1/forecast/hourly",
        "fetched_at": "2026-12-27T14:00:00Z",
    }))
    (weather_dir / "401873154.json").write_text(json.dumps({
        "indoor": True, "kind": "indoor", "source": "venues.json",
    }))

    board_path = tmp_path / "board.json"
    lines_path = tmp_path / "lines.json"
    injuries_path = tmp_path / "injuries.json"
    board_path.write_text(json.dumps(board))
    lines_path.write_text(json.dumps(lines))
    injuries_path.write_text(json.dumps(injuries))
    out = tmp_path / "claims.json"
    payload = run_verify_input(
        board_path, lines_path, injuries_path=injuries_path, weather_path=weather_dir,
        date="2026-12-27", out=out,
    )
    loaded = payload_from_sources(input_payload=json.loads(out.read_text()))
    assert loaded["claims"] == payload["claims"]
    assert loaded["evidence"] == payload["evidence"]
    texts = [claim["text"] if isinstance(claim, dict) else claim for claim in loaded["claims"]]
    assert any("NE at NYJ market spread is NE -1.5" in text for text in texts)
    assert any("JAX at DAL market total is 48.5" in text for text in texts)
    assert any("Drake Maye (NE) is Out" in text for text in texts)
    assert any("NE at NYJ kickoff wind is 12.0 mph" in text for text in texts)
    assert not any("NYG at DET" in text for text in texts)
    evidence_text = " ".join(item["text"] for item in loaded["evidence"])
    assert "NE -1.5" in evidence_text
    assert "Drake Maye" in evidence_text
    assert "41.0 F" in evidence_text

    sunday = build_verify_input(board, lines, injuries=injuries, weather={
        "401873151": json.loads((weather_dir / "401873151.json").read_text()),
    }, date="2026-12-27")
    again = build_verify_input(board, lines, injuries=injuries, weather={
        "401873151": json.loads((weather_dir / "401873151.json").read_text()),
    }, date="2026-12-27")
    assert sunday == again

    with pytest.raises(OpsError):
        run_verify_input(board_path, lines_path, out=tmp_path / "ratings.json")
    with pytest.raises(OpsError):
        run_verify_input(board_path, lines_path, out=tmp_path / "picks.json")
    with pytest.raises(OpsError):
        run_verify_input(board_path, lines_path, out=tmp_path / "page_after.tsx")

    cli_out = tmp_path / "cli-claims.json"
    assert main([
        "verify-input", "--board", str(board_path), "--lines", str(lines_path),
        "--injuries", str(injuries_path), "--weather", str(weather_dir),
        "--date", "2026-12-27", "--out", str(cli_out),
    ]) == 0
    assert json.loads(cli_out.read_text())["claims"]
    assert main([
        "verify-input", "--board", str(board_path), "--lines", str(lines_path),
        "--out", str(tmp_path / "ratings.json"),
    ]) == 1
