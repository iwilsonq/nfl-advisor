"""Offline Kalshi and Polymarket comparison tests. No live sockets."""

import json
from pathlib import Path

import pytest

from nfl_advisor.cli import main
from nfl_advisor.exchange_markets import (
    fetch_kalshi_game,
    fetch_polymarket_game,
    kalshi_event_ticker,
    polymarket_date_candidates,
    polymarket_slug,
)
from nfl_advisor.fair_prob import (
    LADDER_SHIFT,
    NORMAL_FALLBACK,
    fair_home_exceeds,
    fair_home_win,
    interpolate_survival,
)
from nfl_advisor.http_client import Client
from nfl_advisor.markets import build_markets, format_table

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "data" / "fixtures" / "markets"
FETCHED_AT = "2026-12-31T16:28:00+00:00"


def load(path):
    return json.loads(Path(path).read_text())


def board():
    return load(FIX / "bal_cin_board.json")


def fixture_transport(calls=None, missing_poly=False, missing_kalshi=False):
    kalshi_game = (FIX / "empty_kalshi.json").read_text() if missing_kalshi else (FIX / "kalshi_game.json").read_text()
    kalshi_spread = (FIX / "empty_kalshi.json").read_text() if missing_kalshi else (FIX / "kalshi_spread.json").read_text()
    kalshi_total = (FIX / "empty_kalshi.json").read_text() if missing_kalshi else (FIX / "kalshi_total.json").read_text()
    poly = (FIX / "empty_poly.json").read_text() if missing_poly else (FIX / "polymarket_event.json").read_text()

    def transport(url, headers):
        if calls is not None:
            calls.append(url)
        assert "Authorization" not in headers
        if "api.elections.kalshi.com" in url:
            if "KXNFLGAME-26DEC31BALCIN" in url:
                return 200, kalshi_game
            if "KXNFLSPREAD-26DEC31BALCIN" in url:
                return 200, kalshi_spread
            if "KXNFLTOTAL-26DEC31BALCIN" in url:
                return 200, kalshi_total
            return 200, (FIX / "empty_kalshi.json").read_text()
        if "gamma-api.polymarket.com/events" in url:
            if "nfl-bal-cin-2027-01-01" in url:
                return 200, poly
            return 200, (FIX / "empty_poly.json").read_text()
        if "clob.polymarket.com/book" in url:
            raise AssertionError(f"CLOB should not be needed when gamma has bid/ask: {url}")
        raise AssertionError(url)

    return transport


def client(**kwargs):
    return Client(transport=fixture_transport(**kwargs), attempts=2, sleep=lambda _s: None, polite_delay=0)


def test_date_conventions_for_bal_at_cin():
    game = board()["games"][0]
    assert kalshi_event_ticker("KXNFLGAME", __import__("datetime").date(2026, 12, 31), "BAL", "CIN") == (
        "KXNFLGAME-26DEC31BALCIN"
    )
    days = polymarket_date_candidates(game["kickoff"])
    assert str(days[0]) == "2027-01-01"
    assert polymarket_slug("BAL", "CIN", days[0]) == "nfl-bal-cin-2027-01-01"


def test_kalshi_and_polymarket_fetch_store_quotes():
    game = board()["games"][0]
    http = client()
    kalshi = fetch_kalshi_game(http, game, FETCHED_AT)
    poly = fetch_polymarket_game(http, game, FETCHED_AT)
    assert kalshi["matched"] is True
    assert kalshi["moneyline"]["home"]["bid"] == 0.83
    assert kalshi["moneyline"]["home"]["ask"] == 0.84
    assert kalshi["moneyline"]["away"]["ask"] == 0.17
    cin11 = next(row for row in kalshi["spread_ladder"] if row["ticker"].endswith("-CIN11"))
    assert cin11["line"] == 10.5
    assert cin11["bid"] == 0.51 and cin11["ask"] == 0.52
    assert cin11["no_buy"] == 0.49
    over = next(row for row in kalshi["total_ladder"] if row["line"] == 51.5)
    assert over["bid"] == 0.50 and over["ask"] == 0.51
    assert kalshi["source_urls"]["moneyline"].startswith("https://api.elections.kalshi.com/")
    assert kalshi["moneyline"]["home"]["fetched_at"] == FETCHED_AT
    assert poly["matched"] is True
    assert poly["event_ids"]["slug"] == "nfl-bal-cin-2027-01-01"
    assert poly["moneyline"]["away"]["ask"] == 0.17
    assert poly["moneyline"]["home"]["ask"] == pytest.approx(0.84)
    cin105 = next(row for row in poly["spread_ladder"] if row["line"] == 10.5 and row["team"] == "CIN")
    assert cin105["home_threshold"] == 10.5
    assert any(row["line"] == 50.5 for row in poly["total_ladder"])
    assert not any(row.get("sportsMarketType") == "first_half_moneyline" for row in poly["spread_ladder"])


def test_missing_market_is_reported_not_invented():
    payload = build_markets(board(), client=client(missing_kalshi=True, missing_poly=True), fetched_at=FETCHED_AT)
    game = payload["games"][0]
    assert game["venues"]["kalshi"]["matched"] is False
    assert game["venues"]["polymarket"]["matched"] is False
    assert game["venues"]["kalshi"]["moneyline"]["home"] is None
    assert payload["unmatched"]
    text = format_table(payload)
    assert "unmatched" in text
    assert "invent" not in text


def test_bal_cin_fair_cover_and_moneyline():
    payload = build_markets(board(), client=client(), fetched_at=FETCHED_AT)
    kalshi = payload["games"][0]["venues"]["kalshi"]
    spread = kalshi["spread"][0]
    assert spread["line"] == 10.5
    dog = spread["dog_side"]
    fav = spread["favorite_side"]
    assert dog["label"].startswith("BAL +10.5")
    assert dog["buy"] == 0.49
    assert dog["fair"] == pytest.approx(0.52, abs=0.03)
    assert dog["method"] == LADDER_SHIFT
    assert fav["buy"] == 0.52
    ml_away = kalshi["moneyline"]["away"]
    assert ml_away["buy"] == 0.17
    assert ml_away["fair"] == pytest.approx(0.19, abs=0.03)
    poly = payload["games"][0]["venues"]["polymarket"]
    assert poly["matched"] is True
    assert poly["spread"], "Polymarket spread rung nearest CIN -11 should be reported"
    assert poly["spread"][0]["line"] == 10.5
    assert poly["spread"][0]["dog_side"]["label"].startswith("BAL +10.5")
    assert payload["games"][0]["decision"] == {"spread": "pass", "total": "pass"}
    assert payload["fees_ignored"] is True
    assert "fees are ignored" in payload["fees_note"].lower()
    table = format_table(payload)
    assert "BAL at CIN" in table
    assert "Fees ignored" in table


def test_thin_ladder_uses_labeled_normal_fallback():
    result = fair_home_exceeds([(10.5, 0.515)], 10.5, 11.0, 9.07)
    assert result["method"] == NORMAL_FALLBACK
    assert "Normal" in result["note"]
    win = fair_home_win([(10.5, 0.515)], 0.835, 11.0, 9.07)
    assert win["method"] == NORMAL_FALLBACK


def test_ladder_end_extrapolation_is_marked():
    rungs = [(1.5, 0.81), (2.5, 0.80), (10.5, 0.51)]
    value, extrapolated = interpolate_survival(rungs, 20.0)
    assert extrapolated is True
    assert 0.01 <= value <= 0.99
    fair = fair_home_exceeds(rungs, 18.0, 11.0, 9.07)
    assert fair["method"] == LADDER_SHIFT
    assert fair["extrapolated"] is True


def test_date_filter_and_cli(tmp_path, monkeypatch, capsys):
    source = tmp_path / "board.json"
    source.write_text(json.dumps(board()))
    http = client()
    monkeypatch.setattr("nfl_advisor.cli.Client", lambda **kwargs: http)
    out = tmp_path / "markets.json"
    assert main(["markets", "--board", str(source), "--date", "2026-12-31", "--out", str(out)]) == 0
    written = json.loads(out.read_text())
    assert written["game_date"] == "2026-12-31"
    assert written["game_date_tz"] == "America/New_York"
    assert written["games"][0]["game"] == "BAL at CIN"
    err = capsys.readouterr().err
    assert "BAL at CIN" in err

    empty = tmp_path / "empty.json"
    assert main(["markets", "--board", str(source), "--date", "2026-12-30", "--out", str(empty), "--text"]) == 0
    filtered = json.loads(empty.read_text())
    assert filtered["games"] == []

    assert main(["markets", "--board", str(source), "--out", str(tmp_path / "ratings.json")]) == 1
    assert "refusing to write ratings.json" in capsys.readouterr().err


def test_no_authenticated_endpoints_in_transport_calls():
    calls = []
    build_markets(board(), client=client(calls=calls), fetched_at=FETCHED_AT)
    joined = " ".join(calls)
    assert "portfolio" not in joined
    assert "/orders" not in joined
    assert "login" not in joined
    assert all(
        url.startswith("https://api.elections.kalshi.com/")
        or url.startswith("https://gamma-api.polymarket.com/")
        or url.startswith("https://clob.polymarket.com/book")
        for url in calls
    )
