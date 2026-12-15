"""Fetch the files board, grade, and rerate already read.

VegasInsider is the pregame line. The board number is the median spread and
the median total across the book columns. Open and Consensus are kept and are
not part of that median. ESPN pickcenter is the fallback when the VegasInsider
page cannot be parsed, and it is the close for a game that has already
started. Those live columns are stored and are not used as a line or a close.

Nothing here writes ratings.json or picks.json, and injuries are not applied.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from nfl_advisor.errors import OpsError
from nfl_advisor.espn_feed import (
    events_from_scoreboard,
    lines_disagree,
    market_from_away_spread,
    pickcenter_lines,
    scoreboard_url,
    summary_url,
)
from nfl_advisor.games import game_from_summary, passing_from_summary
from nfl_advisor.http_client import BROWSER_UA, Client
from nfl_advisor.vegas import VI_LINES_URL, VegasParseError, parse_vegas_html
from nfl_advisor.weather_fetch import fetch_game_weather

FORBIDDEN = {"ratings.json", "picks.json"}
MARKET_RULE = (
    "Pregame spread and total are the median across VegasInsider book columns. "
    "Open and Consensus are recorded and left out of the median. "
    "Kalshi is a book column and is included; the median keeps one outlier from setting the line. "
    "A game that has started or ended is not priced from those columns. "
    "Its line and its close are the ESPN summary pickcenter. "
    "If the VegasInsider HTML cannot be parsed, the line falls back to that pickcenter and the failure is recorded. "
    "An ESPN scoreboard odds number that differs from pickcenter is kept and flagged."
)


def _now(value):
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _median(values):
    numbers = sorted(value for value in values if value is not None)
    count = len(numbers)
    if count == 0:
        return None
    mid = count // 2
    if count % 2:
        return numbers[mid]
    return (numbers[mid - 1] + numbers[mid]) / 2.0


def _write_text(path, text):
    path = Path(path)
    if path.name in FORBIDDEN:
        raise OpsError(f"refusing to write {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text)
    temporary.replace(path)


def _write_json(path, payload):
    _write_text(path, json.dumps(payload, indent=1) + "\n")


def _load_json(response, label):
    try:
        return json.loads(response.body)
    except json.JSONDecodeError as exc:
        raise OpsError(f"{label} was not JSON ({response.status})") from exc


def close_record(pick, odds_spread, odds_total, fetched_at, summary, scoreboard):
    """Closing line for grade. An odds-feed disagreement is an odds_read, not a silent pick."""
    record = {
        "summary_spread": None if not pick else pick.get("spread"),
        "summary_total": None if not pick else pick.get("total"),
        "open_spread": None if not pick else pick.get("open_spread"),
        "open_total": None if not pick else pick.get("open_total"),
        "fetched_at": fetched_at,
        "source_url": summary,
        "odds_reads": [],
    }
    if pick and lines_disagree(odds_spread, pick.get("spread"), odds_total, pick.get("total")):
        record["odds_reads"].append({
            "seen_at": fetched_at,
            "spread": odds_spread,
            "total": odds_total,
            "source": "ESPN scoreboard odds",
            "source_url": scoreboard,
        })
    return record


def _book_numbers(game):
    spreads = []
    totals = []
    for book in game["books"]:
        if book.get("away_spread") is not None:
            spreads.append(book["away_spread"])
        total = book.get("total")
        under = book.get("under_total")
        if total is None:
            continue
        if under is not None and round(float(under), 2) != round(float(total), 2):
            continue
        totals.append(total)
    return _median(spreads), _median(totals), len(spreads)


def _flag(kind, **fields):
    fields["kind"] = kind
    fields["note"] = "both numbers are kept; neither one is dropped"
    return fields


def _line_flags(event, pick, vi_game, market, total):
    flags = []
    odds_spread = event.get("odds_spread")
    odds_total = event.get("odds_total")
    pick_spread = None if not pick else pick.get("spread")
    pick_total = None if not pick else pick.get("total")
    if lines_disagree(odds_spread, pick_spread, odds_total, pick_total):
        flags.append(_flag(
            "espn_odds_vs_pickcenter",
            odds_feed=odds_spread,
            odds_total=odds_total,
            pickcenter=pick_spread,
            pickcenter_total=pick_total,
        ))
    if not vi_game or not vi_game["pregame"]:
        return flags
    if lines_disagree(market, pick_spread, total, pick_total):
        flags.append(_flag(
            "vegasinsider_median_vs_pickcenter",
            median=market,
            median_total=total,
            pickcenter=pick_spread,
            pickcenter_total=pick_total,
        ))
    if lines_disagree(market, odds_spread, total, odds_total):
        flags.append(_flag(
            "vegasinsider_median_vs_odds_feed",
            median=market,
            median_total=total,
            odds_feed=odds_spread,
            odds_total=odds_total,
        ))
    draftkings = next((book for book in vi_game["books"] if book["book"] == "draftkings"), None)
    if draftkings and draftkings.get("away_spread") is not None:
        dk_market = market_from_away_spread(event["away"], event["home"], draftkings["away_spread"])
        if lines_disagree(dk_market, pick_spread, draftkings.get("total"), pick_total):
            flags.append(_flag(
                "vegasinsider_draftkings_vs_pickcenter",
                vegasinsider_draftkings=dk_market,
                vegasinsider_total=draftkings.get("total"),
                pickcenter=pick_spread,
                pickcenter_total=pick_total,
            ))
    return flags


def _match_vegas(vi_games, events):
    by_pair = {}
    for event in events:
        by_pair.setdefault((event["away"], event["home"]), []).append(event)
    matched = {}
    for game in vi_games:
        hits = list(by_pair.get((game["away"], game["home"]), []))
        if game.get("kickoff") and len(hits) > 1:
            day = game["kickoff"][:10]
            same_day = [hit for hit in hits if str(hit.get("kickoff") or "").startswith(day)]
            if same_day:
                hits = same_day
        if len(hits) != 1:
            raise OpsError(
                f"VegasInsider {game['away']} at {game['home']} "
                f"(rotation {game['away_rotation']}/{game['home_rotation']}) "
                "does not map to one ESPN event"
            )
        matched[hits[0]["id"]] = game
    return matched


def _merge_rows(path, rows):
    path = Path(path)
    existing = []
    if path.exists():
        existing = json.loads(path.read_text())
    by_id = {str(row["id"]): row for row in existing}
    for row in rows:
        by_id[str(row["id"])] = row
    merged = sorted(by_id.values(), key=lambda row: (row.get("date") or "", str(row["id"])))
    _write_json(path, merged)
    return merged


def _cached_precip(path):
    path = Path(path)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text()).get("precip_mm_h")
    except (json.JSONDecodeError, OSError):
        return None


def _merge_box(path, box):
    path = Path(path)
    existing = {}
    if path.exists():
        existing = json.loads(path.read_text())
    existing.update(box)
    _write_json(path, existing)
    return existing


def run_fetch(week, out_dir, season=2026, purpose="all", venues_path=None, games_path=None,
              schedule_path=None, box_path=None, client=None, now=None, season_type=2,
              data_dir=None, ratings_path=None, factors_path=None):
    """Fetch one week and write the command inputs under out_dir.

    purpose ``board`` writes lines, weather, and injuries.
    purpose ``results`` writes finals, closes, games, schedule, and boxes.
    purpose ``all`` writes both.
    """
    if purpose not in ("board", "results", "all"):
        raise OpsError(f"unknown fetch purpose {purpose!r}")
    moment = _now(now)
    fetched_at = moment.isoformat()
    out = Path(out_dir)
    if client is None:
        client = Client()
    warnings = []
    browser = {"User-Agent": BROWSER_UA, "Accept": "application/json"}
    board = purpose in ("board", "all")
    results = purpose in ("results", "all")

    vi_doc = None
    vi_error = None
    if board:
        try:
            page = client.get(VI_LINES_URL, {"User-Agent": BROWSER_UA, "Accept": "text/html"})
            client.pause()
            _write_text(out / "raw" / "vegasinsider" / "nfl-odds-las-vegas.html", page.body)
            vi_doc = parse_vegas_html(page.body)
        except (OpsError, VegasParseError, json.JSONDecodeError) as exc:
            vi_error = str(exc)
            warnings.append(f"VegasInsider lines were not used: {exc}")

    board_url = scoreboard_url(season, week, season_type)
    scoreboard = client.get(board_url, browser)
    client.pause()
    scoreboard_doc = _load_json(scoreboard, "ESPN scoreboard")
    _write_text(out / "raw" / "espn" / f"scoreboard-week{week}.json", scoreboard.body)
    _write_json(out / f"wk{week}.json", scoreboard_doc)
    events = events_from_scoreboard(scoreboard_doc, week)
    vi_by_id = _match_vegas(vi_doc["games"], events) if vi_doc else {}

    venues = {}
    if venues_path:
        venues = json.loads(Path(venues_path).read_text())

    summaries = {}
    for event in events:
        url = summary_url(event["id"])
        response = client.get(url, browser)
        client.pause()
        _write_text(out / "raw" / "espn" / f"summary-{event['id']}.json", response.body)
        summaries[event["id"]] = _load_json(response, f"ESPN summary {event['id']}")

    lines = []
    finals = {}
    closes = {}
    games = []
    schedule = []
    box = {}
    injury_games = {}
    disagreements = []
    live_ignored = []
    weather_notes = []

    for event in events:
        summary = summaries[event["id"]]
        header = (summary.get("header") or {})
        comp = (header.get("competitions") or [{}])[0]
        status = ((comp.get("status") or {}).get("type") or {}).get("name") or event["status"]
        final = status == "STATUS_FINAL"
        pick = pickcenter_lines(summary, event["away"], event["home"])
        vi_game = vi_by_id.get(event["id"])
        market = None
        total = None
        market_source = None
        source_url = summary_url(event["id"])
        book_count = 0
        if vi_game:
            away_spread, vi_total, book_count = _book_numbers(vi_game)
            if vi_game["pregame"] and (away_spread is not None or vi_total is not None):
                market = market_from_away_spread(event["away"], event["home"], away_spread)
                total = vi_total
                market_source = "vegasinsider_median"
                source_url = VI_LINES_URL
        if market_source is None:
            if pick and (pick.get("spread") or pick.get("total") is not None):
                market = pick.get("spread")
                total = pick.get("total")
                market_source = "espn_pickcenter"
            elif event.get("odds_spread") or event.get("odds_total") is not None:
                market = event.get("odds_spread")
                total = event.get("odds_total")
                market_source = "espn_scoreboard"
                source_url = board_url
        if vi_game and not vi_game["pregame"]:
            live_ignored.append(event["id"])
        flags = _line_flags(event, pick, vi_game, market, total)
        disagreements.extend({"id": event["id"], **flag} for flag in flags)
        draftkings = None
        if vi_game:
            draftkings = next((book for book in vi_game["books"] if book["book"] == "draftkings"), None)
        row = {
            "id": event["id"],
            "week": event["week"],
            "home": event["home"],
            "away": event["away"],
            "kickoff": event["kickoff"],
            "neutral": event["neutral"],
            "market": market,
            "total": total,
            "market_source": market_source,
            "pregame": None if vi_game is None else bool(vi_game["pregame"]),
            "book_count": book_count,
            "books": [] if not vi_game else vi_game["books"],
            "open": None if not vi_game else vi_game["open"],
            "consensus": None if not vi_game else vi_game["consensus"],
            "rotation": None if not vi_game else {
                "away": vi_game["away_rotation"],
                "home": vi_game["home_rotation"],
            },
            "usable_as_line": market is not None or total is not None,
            "live_lines_ignored": bool(vi_game and not vi_game["pregame"]),
            "espn_draftkings": {
                "scoreboard_spread": event.get("odds_spread"),
                "scoreboard_total": event.get("odds_total"),
                "pickcenter_spread": None if not pick else pick.get("spread"),
                "pickcenter_total": None if not pick else pick.get("total"),
                "pickcenter_open_spread": None if not pick else pick.get("open_spread"),
                "pickcenter_open_total": None if not pick else pick.get("open_total"),
                "vegasinsider_spread": None if not draftkings else market_from_away_spread(
                    event["away"], event["home"], draftkings.get("away_spread")
                ),
                "vegasinsider_total": None if not draftkings else draftkings.get("total"),
                "source_url": summary_url(event["id"]),
            },
            "disagreements": flags,
            "fetched_at": fetched_at,
            "source_url": source_url,
        }
        lines.append(row)

        injury_games[event["id"]] = {
            "fetched_at": fetched_at,
            "source_url": summary_url(event["id"]),
            "injuries": summary.get("injuries") or [],
        }
        schedule.append({
            "id": event["id"],
            "week": event["week"],
            "completed": final,
            "kickoff": event["kickoff"],
            "home": event["home"],
            "away": event["away"],
            "fetched_at": fetched_at,
            "source_url": summary_url(event["id"]),
        })
        if final:
            game = game_from_summary(summary, event["id"], event["week"])
            if game is None:
                raise OpsError(f"summary {event['id']} says final but has no score")
            game["fetched_at"] = fetched_at
            game["source_url"] = summary_url(event["id"])
            games.append(game)
            finals[event["id"]] = {
                "home": game["home"],
                "away": game["away"],
                "hs": game["hs"],
                "as": game["as_"],
                "fetched_at": fetched_at,
                "source_url": summary_url(event["id"]),
            }
            closes[event["id"]] = close_record(
                pick, event.get("odds_spread"), event.get("odds_total"),
                fetched_at, summary_url(event["id"]), board_url,
            )
            passing = passing_from_summary(summary)
            if passing:
                box[event["id"]] = {
                    **passing,
                    "_fetched_at": fetched_at,
                    "_source_url": summary_url(event["id"]),
                }

        if board and event.get("kickoff"):
            kick = _now(event["kickoff"])
            if kick <= moment:
                row["weather_skipped"] = "kickoff is already past; the hourly forecast is not used as a kickoff observation"
            else:
                venue = venues.get(event["venue_id"])
                if venue is None:
                    row["weather_missing"] = True
                    weather_notes.append({"id": event["id"], "notes": ["no venue coordinates"]})
                else:
                    prior_rate = _cached_precip(out / "weather" / f"{event['id']}.json")
                    cache, notes, raw_parts = fetch_game_weather(
                        client, venue, kick, moment, fetched_at, prior_precip_mm_h=prior_rate,
                    )
                    for part in raw_parts:
                        folder = "open-meteo" if part["name"] == "open-meteo" else "nws"
                        _write_text(
                            out / "raw" / folder / f"{event['id']}-{part['name']}.json",
                            part["body"],
                        )
                    keep = cache and (
                        cache.get("indoor") or cache.get("temp_f") is not None or cache.get("nws_qpf_mm") is not None
                    )
                    if keep:
                        _write_json(out / "weather" / f"{event['id']}.json", cache)
                        row["weather_cache"] = f"weather/{event['id']}.json"
                    else:
                        row["weather_missing"] = True
                    if notes or (cache or {}).get("precip_disagreement"):
                        weather_notes.append({
                            "id": event["id"],
                            "notes": notes,
                            "open_meteo_precip_mm_h": None if not cache else cache.get("open_meteo_precip_mm_h"),
                            "nws_qpf_mm": None if not cache else cache.get("nws_qpf_mm"),
                            "disagreement": None if not cache else cache.get("precip_disagreement"),
                        })
                        row["weather_notes"] = notes
                    for note in notes:
                        warnings.append(f"{event['id']}: {note}")

    files = {}
    if board:
        lines_doc = {
            "seen_at": fetched_at,
            "fetched_at": fetched_at,
            "source": (
                "VegasInsider median across books"
                if vi_doc else
                "ESPN pickcenter; VegasInsider was not parsed"
            ),
            "source_url": VI_LINES_URL if vi_doc else board_url,
            "market_rule": MARKET_RULE,
            "books": [] if not vi_doc else vi_doc["books"],
            "lines_fallback": None if vi_doc else {"source": "espn_pickcenter", "error": vi_error},
            "games": lines,
        }
        path = out / "lines" / f"week{week}.json"
        _write_json(path, lines_doc)
        files["lines"] = str(path)
    if results:
        for name, payload in (
            ("finals", finals),
            ("closes", closes),
            ("games", games),
            ("schedule", schedule),
            ("box", box),
        ):
            path = out / name / f"week{week}.json"
            _write_json(path, payload)
            files[name] = str(path)
        if games_path:
            _merge_rows(games_path, games)
            files["games_merged"] = str(games_path)
        if schedule_path:
            _merge_rows(schedule_path, schedule)
            files["schedule_merged"] = str(schedule_path)
        if box_path:
            _merge_box(box_path, box)
            files["box_merged"] = str(box_path)
    injury_doc = {
        "fetched_at": fetched_at,
        "source": "ESPN summary injuries",
        "source_url": "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary",
        "note": "Raw injury list per game. Not applied to ratings. The routine decides quarterback changes.",
        "games": injury_games,
    }
    injury_path = out / "injuries" / f"week{week}.json"
    _write_json(injury_path, injury_doc)
    files["injuries"] = str(injury_path)
    files["week_file"] = str(out / f"wk{week}.json")
    if results and (factors_path or data_dir or ratings_path):
        if not (factors_path and data_dir and ratings_path):
            raise OpsError("writing situational factors needs --factors, --data-dir, and --ratings together")
        from nfl_advisor.factors_io import merge_week_factors
        ratings_doc = json.loads(Path(ratings_path).read_text())
        updated, fresh, missing = merge_week_factors(
            data_dir, [event["id"] for event in events], ratings_doc, factors_path,
        )
        _write_json(factors_path, updated)
        week_factors_path = out / "factors" / f"week{week}.json"
        _write_json(week_factors_path, fresh)
        files["factors"] = str(factors_path)
        files["week_factors"] = str(week_factors_path)
        for gid in missing:
            warnings.append(f"{gid}: no situational row; the season files do not list this game")

    manifest = {
        "week": int(week),
        "season": int(season),
        "purpose": purpose,
        "fetched_at": fetched_at,
        "market_rule": MARKET_RULE,
        "books": [] if not vi_doc else vi_doc["books"],
        "lines_source": "vegasinsider" if vi_doc else "espn",
        "lines_fallback": None if not vi_error else {"source": "espn_pickcenter", "error": vi_error},
        "files": files,
        "disagreements": disagreements,
        "live_lines_ignored": live_ignored,
        "weather": weather_notes,
        "warnings": warnings,
    }
    manifest_path = out / "manifest" / f"week{week}.json"
    _write_json(manifest_path, manifest)
    manifest["files"] = {**files, "manifest": str(manifest_path)}
    return manifest
