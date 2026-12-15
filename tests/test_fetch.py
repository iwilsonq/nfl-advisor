"""Offline fetch tests. The transport never opens a socket."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from nfl_advisor.board import build_board
from nfl_advisor.errors import OpsError
from nfl_advisor.fetch import close_record, run_fetch
from nfl_advisor.games import load_box, load_completed_games
from nfl_advisor.grade import grade_log
from nfl_advisor.http_client import Client
from nfl_advisor.vegas import parse_vegas_html

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "data" / "fixtures" / "fetch"
PUB = ROOT / "data" / "published"
NOW = datetime(2026, 12, 11, 20, 0, tzinfo=timezone.utc)
HOURLY = "https://api.weather.gov/gridpoints/TEST/1,1/forecast/hourly"
SYNTHETIC = json.dumps({
    "header": {"competitions": [{"status": {"type": {"name": "STATUS_SCHEDULED"}}, "competitors": []}]},
    "pickcenter": [],
    "injuries": [],
    "boxscore": {"players": []},
})


def load(path):
    return json.loads(Path(path).read_text())


def hourly_body():
    periods = []
    start = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
    for step in range(54):
        moment = start + timedelta(hours=step)
        periods.append({
            "startTime": moment.isoformat(),
            "temperature": 45,
            "temperatureUnit": "F",
            "windSpeed": "8 mph",
            "windGust": "14 mph",
            "shortForecast": "Cloudy",
        })
    return json.dumps({"properties": {"periods": periods}})


def transport_factory(vi_html=None, calls=None):
    vi = vi_html if vi_html is not None else (FIX / "vegasinsider-week14.html").read_text()
    summary = (FIX / "summary-401873109.json").read_text()
    scoreboard = (ROOT / "wk14.json").read_text()
    hourly = hourly_body()

    def transport(url, headers):
        if calls is not None:
            calls.append((url, dict(headers)))
        if url.startswith("https://www.vegasinsider.com/nfl/odds/las-vegas"):
            if "?" in url:
                raise AssertionError(url)
            assert "Mozilla" in headers["User-Agent"]
            return 200, vi
        if "site.api.espn.com" in url and "scoreboard" in url:
            assert "Mozilla" in headers["User-Agent"]
            return 200, scoreboard
        if url.endswith("summary?event=401873109"):
            return 200, summary
        if "summary?event=" in url:
            return 200, SYNTHETIC
        if url.startswith("https://api.weather.gov/points/"):
            assert headers["User-Agent"].startswith("nfl-advisor/")
            return 200, json.dumps({"properties": {"forecastHourly": HOURLY}})
        if url == HOURLY:
            return 200, hourly
        if "open-meteo.com" in url:
            return 429, '{"error":true,"reason":"Daily API request limit exceeded"}'
        raise AssertionError(url)

    return transport


def client(vi_html=None, calls=None):
    return Client(transport=transport_factory(vi_html, calls), attempts=3, sleep=lambda _s: None, polite_delay=0)


def season_with_weather(tmp_path, out):
    season = tmp_path / "season"
    season.mkdir()
    (season / "venues.json").symlink_to(ROOT / "venues.json")
    for week in range(1, 19):
        source = ROOT / f"wk{week}.json"
        if source.exists():
            (season / source.name).symlink_to(source)
    config = season / "data" / "config"
    config.mkdir(parents=True)
    (config / "factors.json").symlink_to(ROOT / "data" / "config" / "factors.json")
    weather = season / "weather"
    weather.mkdir()
    for path in (out / "weather").glob("*.json"):
        (weather / path.name).write_text(path.read_text())
    return season


def test_vegas_page_parses_books_and_marks_the_final():
    doc = parse_vegas_html((FIX / "vegasinsider-week14.html").read_text())
    assert doc["books"] == [
        "bet365", "betmgm", "caesars", "draftkings", "fanatics", "fanduel", "hardrock", "kalshi",
    ]
    vikings = next(game for game in doc["games"] if game["away"] == "MIN" and game["home"] == "NE")
    assert vikings["pregame"] is False
    assert vikings["away_rotation"] == 101 and vikings["home_rotation"] == 102
    assert any(book["away_spread"] == -1.5 and book["book"] == "caesars" for book in vikings["books"])
    broncos = next(game for game in doc["games"] if game["away"] == "DEN")
    spreads = sorted(book["away_spread"] for book in broncos["books"])
    assert (spreads[3] + spreads[4]) / 2 == -2.5
    commanders = next(game for game in doc["games"] if game["home"] == "WSH")
    assert commanders["away"] == "HOU"


def test_fetch_lines_feed_board_and_grade_for_min_at_ne(tmp_path):
    out = tmp_path / "out"
    protected = out / "ratings.json"
    picks_file = out / "picks.json"
    out.mkdir()
    protected.write_text('{"do":"not touch"}\n')
    picks_file.write_text('{"picks":[]}\n')
    manifest = run_fetch(
        14, out, purpose="all", venues_path=ROOT / "venues.json",
        games_path=out / "season-games.json", schedule_path=out / "season-schedule.json",
        box_path=out / "season-box.json", client=client(), now=NOW,
    )
    assert manifest["lines_source"] == "vegasinsider"
    assert manifest["lines_fallback"] is None
    assert "kalshi" in manifest["books"]
    assert protected.read_text() == '{"do":"not touch"}\n'
    assert picks_file.read_text() == '{"picks":[]}\n'

    lines = load(out / "lines" / "week14.json")
    assert lines["seen_at"]
    assert "median" in lines["market_rule"]
    by_id = {game["id"]: game for game in lines["games"]}
    vikings = by_id["401873109"]
    assert vikings["live_lines_ignored"] is True
    assert vikings["market"] == "MIN -4.5"
    assert vikings["total"] == 39.5
    assert vikings["book_count"] == 8
    assert vikings["market_source"] == "espn_pickcenter"
    assert vikings["fetched_at"] and vikings["source_url"]
    assert all(flag["kind"] == "espn_odds_vs_pickcenter" for flag in vikings["disagreements"])
    assert vikings["disagreements"][0]["odds_feed"] == "MIN -6"
    assert vikings["disagreements"][0]["pickcenter"] == "MIN -4.5"
    broncos = by_id["401873112"]
    assert broncos["pregame"] is True
    assert broncos["market"] == "DEN -2.5"
    assert broncos["total"] == 43
    assert broncos["book_count"] == 8
    assert broncos["rotation"]["away"] == 109
    assert any(flag["kind"] == "vegasinsider_median_vs_odds_feed" for flag in broncos["disagreements"])
    assert (out / "raw" / "vegasinsider" / "nfl-odds-las-vegas.html").exists()
    assert (out / "raw" / "espn" / "summary-401873109.json").exists()

    weather = load(out / "weather" / "401873112.json")
    assert weather["open_meteo_degraded"] is True
    assert weather["degraded_to"] == "nws"
    assert weather["temp_f"] == 45
    assert weather["source_url"].startswith("https://api.weather.gov/")
    assert not (out / "weather" / "401873109.json").exists()

    injuries = load(out / "injuries" / "week14.json")
    assert "qb_changes" not in injuries
    assert "not applied" in injuries["note"].lower() or "Not applied" in injuries["note"]
    listed = injuries["games"]["401873109"]["injuries"]
    assert listed and listed[0]["injuries"][0]["athlete"]["displayName"]

    season = season_with_weather(tmp_path, out)
    board = build_board(load(PUB / "ratings.json"), lines, data_dir=str(season), week=14)
    row = next(game for game in board["games"] if game["id"] == "401873109")
    assert round(-row["implied_home_margin"], 1) == 6.6
    assert round(row["implied_total_shaded"], 1) == 36.4
    assert row["market_total"] == 39.5
    assert row["decision"]["total"] == "under"
    assert row["decision"]["spread"] == "pass"

    finals = load(out / "finals" / "week14.json")
    closes = load(out / "closes" / "week14.json")
    assert finals["401873109"]["hs"] == 9 and finals["401873109"]["as"] == 10
    graded = grade_log({
        "picks": [{
            "espn_event_id": "401873109",
            "game": "MIN at NE",
            "week": 14,
            "type": "total",
            "side": "Under 39.5",
        }],
    }, finals, closes)
    assert graded["model_picks"][0]["result"] == "W"
    assert graded["model_record"]["totals"] == {"w": 1, "l": 0, "p": 0}

    loaded = load_completed_games(out / "games" / "week14.json", out / "schedule" / "week14.json")
    monday = next(game for game in loaded if game["id"] == "401873109")
    assert monday["away"] == "MIN" and monday["as_"] == 10 and monday["hs"] == 9
    box = load_box(out / "box" / "week14.json")
    assert box["401873109"]["MIN"][0] == ["Kirk Cousins", "24/38"]
    assert "_fetched_at" not in box["401873109"]

    again = run_fetch(
        14, out, purpose="all", venues_path=ROOT / "venues.json",
        games_path=out / "season-games.json", client=client(), now=NOW,
    )
    assert len(load(out / "lines" / "week14.json")["games"]) == 15
    assert len(load(out / "season-games.json")) == 1
    assert again["lines_source"] == "vegasinsider"


def test_vegas_parse_failure_falls_back_to_espn_and_is_recorded(tmp_path):
    out = tmp_path / "out"
    manifest = run_fetch(
        14, out, purpose="board", venues_path=ROOT / "venues.json",
        client=client("<html><body>odds table missing</body></html>"), now=NOW,
    )
    assert manifest["lines_source"] == "espn"
    assert "cannot" in manifest["lines_fallback"]["error"].lower() or manifest["lines_fallback"]["error"]
    lines = load(out / "lines" / "week14.json")
    assert lines["lines_fallback"]["source"] == "espn_pickcenter"
    vikings = next(game for game in lines["games"] if game["id"] == "401873109")
    assert vikings["market"] == "MIN -4.5"
    assert vikings["market_source"] == "espn_pickcenter"
    assert vikings["books"] == []


def test_espn_odds_disagreement_is_a_close_mismatch_for_grade():
    record = close_record(
        {"spread": "DEN -16.5", "total": 36.5, "open_spread": "DEN -9.5", "open_total": 47.5},
        "DEN -17.5", 37.5, "2026-12-06T16:01:00+00:00",
        "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event=401873103",
        "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates=2026&seasontype=2&week=13",
    )
    assert record["summary_spread"] == "DEN -16.5"
    assert record["odds_reads"][0]["spread"] == "DEN -17.5"
    pick = next(row for row in load(PUB / "picks.json")["picks"] if row["espn_event_id"] == "401873103")
    graded = grade_log(
        {"picks": [pick]},
        {"401873103": load(ROOT / "data" / "fixtures" / "finals.json")["401873103"]},
        {"401873103": record},
    )
    den = graded["model_picks"][0]
    assert den["close_mismatch"]["summary_spread"] == "DEN -16.5"
    assert den["close_mismatch"]["odds_reads"][0]["spread"] == "DEN -17.5"
    assert den["clv_pts"] is None


def test_client_retries_timeouts_and_does_not_retry_429():
    attempts = {"n": 0}

    def flaky(url, headers):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise TimeoutError("slow")
        return 200, "ok"

    response = Client(transport=flaky, attempts=3, sleep=lambda _s: None).get("https://example.test/a", {})
    assert response.status == 200 and response.body == "ok"
    assert attempts["n"] == 3

    once = {"n": 0}

    def limited(url, headers):
        once["n"] += 1
        return 429, "limit"

    limited_response = Client(transport=limited, attempts=3, sleep=lambda _s: None).get("https://example.test/b", {})
    assert limited_response.status == 429
    assert once["n"] == 1


def test_pit_jax_qpf_disagreement_is_a_manifest_warning(tmp_path):
    """Dec 14: Open-Meteo 429 and a cached 0.13 mm/h versus about 21 mm, 7 PM–1 AM ET."""
    from datetime import datetime, timezone

    from nfl_advisor.weather_fetch import points_url

    out = tmp_path / "out"
    weather = out / "weather"
    weather.mkdir(parents=True)
    (weather / "401873123.json").write_text(json.dumps({"precip_mm_h": 0.13}) + "\n")
    venue = load(ROOT / "venues.json")["3712"]
    grid_url = "https://api.weather.gov/gridpoints/JAX/1,1"
    hourly_url = "https://api.weather.gov/gridpoints/JAX/1,1/forecast/hourly"
    values = []
    for hour in range(6):
        values.append({
            "validTime": f"2026-12-15T{hour:02d}:00:00+00:00/PT1H",
            "value": 3.5,
        })
    scoreboard = {
        "events": [{
            "id": "401873123",
            "date": "2026-12-15T01:15Z",
            "week": {"number": 14},
            "status": {"type": {"name": "STATUS_SCHEDULED"}},
            "competitions": [{
                "neutralSite": False,
                "venue": {"id": "3712"},
                "competitors": [
                    {"homeAway": "home", "team": {"abbreviation": "JAX"}},
                    {"homeAway": "away", "team": {"abbreviation": "PIT"}},
                ],
                "odds": [{"details": "JAX -7", "overUnder": 42.5}],
            }],
        }],
    }

    def transport(url, headers):
        assert headers.get("User-Agent")
        if url.startswith("https://www.vegasinsider.com/"):
            return 200, "<html></html>"
        if "scoreboard" in url:
            return 200, json.dumps(scoreboard)
        if "summary?event=" in url:
            return 200, SYNTHETIC
        if url == points_url(venue["lat"], venue["lon"]):
            return 200, json.dumps({"properties": {
                "forecastHourly": hourly_url,
                "forecastGridData": grid_url,
            }})
        if url == hourly_url:
            return 200, json.dumps({"properties": {"periods": [{
                "startTime": "2026-12-15T01:00:00+00:00",
                "temperature": 62,
                "temperatureUnit": "F",
                "windSpeed": "8 mph",
            }]}})
        if url == grid_url:
            return 200, json.dumps({"properties": {"quantitativePrecipitation": {
                "uom": "wmoUnit:mm",
                "values": values,
            }}})
        if "open-meteo.com" in url:
            return 429, '{"reason":"Daily API request limit exceeded"}'
        raise AssertionError(url)

    manifest = run_fetch(
        14, out, purpose="board", venues_path=ROOT / "venues.json",
        client=Client(transport=transport, sleep=lambda _s: None),
        now=datetime(2026, 12, 14, 18, tzinfo=timezone.utc),
    )
    assert manifest["weather"] != []
    assert manifest["warnings"]
    assert any("429" in warning for warning in manifest["warnings"])
    cache = load(out / "weather" / "401873123.json")
    assert cache["nws_qpf_mm"] == 21.0
    assert cache["open_meteo_precip_mm_h"] == 0.13
    assert cache["nws_qpf_source_url"] == grid_url
    assert cache["nws_qpf_fetched_at"]
    assert cache["open_meteo_fetched_at"]
    assert cache["precip_disagreement"]["nws_qpf_mm"] == 21.0
    assert cache["precip_disagreement"]["open_meteo_mm_h"] == 0.13
    assert "7" in cache["nws_qpf_window"]["start"] or cache["nws_qpf_window"]["start"].startswith("2026-12-14T19:")
    row = manifest["weather"][0]
    assert row["disagreement"]["note"]
    assert any("disagree" in warning for warning in manifest["warnings"])


def test_fetch_refuses_to_write_ratings(tmp_path):
    from nfl_advisor.fetch import _write_json
    with pytest.raises(OpsError):
        _write_json(tmp_path / "ratings.json", {"teams": []})
    with pytest.raises(OpsError):
        _write_json(tmp_path / "picks.json", {"picks": []})
