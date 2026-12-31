"""Build a verify --input payload from fetched board, lines, injuries, and weather.

Deterministic and offline. Nothing here calls the network.
"""

from __future__ import annotations

import json
from pathlib import Path

from nfl_advisor.errors import OpsError
from nfl_advisor.gameday import DEFAULT_TZ, filter_games_by_date, parse_game_date
from nfl_advisor.qb_caveat import KEY_INJURY_STATUSES, _athlete_name, _injury_status, _norm
from nfl_advisor.verify import payload_from_sources, refuse_protected_out


def _load_json(path, label):
    if path is None:
        return None
    file = Path(path)
    if not file.exists():
        raise OpsError(f"{label} file {path} does not exist")
    try:
        return json.loads(file.read_text())
    except json.JSONDecodeError as exc:
        raise OpsError(f"{label} file {path} is not JSON") from exc


def load_weather(path):
    """Accept a weather directory of <espn id>.json files or one JSON document."""
    if path is None:
        return {}
    target = Path(path)
    if not target.exists():
        raise OpsError(f"weather path {path} does not exist")
    if target.is_dir():
        out = {}
        for file in sorted(target.glob("*.json")):
            try:
                out[file.stem] = json.loads(file.read_text())
            except json.JSONDecodeError as exc:
                raise OpsError(f"weather file {file} is not JSON") from exc
        return out
    document = _load_json(target, "weather")
    if isinstance(document, dict) and "games" in document and isinstance(document["games"], list):
        return {str(row.get("id")): row.get("weather") or row for row in document["games"]}
    if isinstance(document, dict):
        if any(key in document for key in ("temp_f", "wind_mph", "indoor", "kind")):
            raise OpsError("a single-game weather file needs --weather as a directory or an id-keyed object")
        return {str(key): value for key, value in document.items()}
    raise OpsError("weather JSON must be an object keyed by ESPN event id")


def _games_from_board(board):
    if not isinstance(board, dict):
        raise OpsError("board JSON must be an object")
    games = board.get("games")
    if not isinstance(games, list):
        raise OpsError("board JSON has no games list")
    return games


def _lines_by_id(lines):
    if lines is None:
        return {}
    if isinstance(lines, dict) and "games" in lines:
        rows = lines.get("games") or []
    elif isinstance(lines, dict) and "events" in lines:
        rows = []
        for event in lines.get("events") or []:
            comp = (event.get("competitions") or [{}])[0]
            home = next((t for t in comp.get("competitors") or [] if t.get("homeAway") == "home"), {})
            away = next((t for t in comp.get("competitors") or [] if t.get("homeAway") == "away"), {})
            odds = (comp.get("odds") or [{}])[0]
            rows.append({
                "id": event.get("id"),
                "home": (home.get("team") or {}).get("abbreviation"),
                "away": (away.get("team") or {}).get("abbreviation"),
                "kickoff": event.get("date"),
                "market": odds.get("details"),
                "total": odds.get("overUnder"),
            })
    elif isinstance(lines, list):
        rows = lines
    else:
        raise OpsError("lines JSON must be a stamped lines file or a scoreboard")
    return {str(row.get("id")): row for row in rows if row.get("id") is not None}


def _injury_games(injuries):
    if not injuries:
        return {}
    games = injuries.get("games") if isinstance(injuries, dict) else None
    if isinstance(games, dict):
        return {str(key): value for key, value in games.items()}
    if isinstance(games, list):
        return {str(row.get("id") or row.get("game_id")): row for row in games}
    return {}


def _key_injury_items(game_injuries):
    items = []
    sides = game_injuries.get("injuries") if isinstance(game_injuries, dict) else game_injuries
    if not isinstance(sides, list):
        return items
    for side in sides:
        team = ((side.get("team") or {}).get("abbreviation")) or side.get("abbr") or side.get("team")
        nested = side.get("injuries")
        rows = nested if isinstance(nested, list) else [side]
        for item in rows:
            status = _injury_status(item)
            if _norm(status) not in KEY_INJURY_STATUSES:
                continue
            name = _athlete_name(item)
            if not name:
                continue
            detail = item.get("details") or {}
            body = detail.get("type") or item.get("injury") or ""
            items.append({
                "team": team,
                "player": name,
                "status": status,
                "detail": body,
            })
    items.sort(key=lambda row: (str(row.get("team") or ""), row["player"], row["status"]))
    return items


def _weather_for(game, weather_map):
    gid = str(game.get("id"))
    if gid in weather_map:
        return weather_map[gid]
    return game.get("weather")


def _is_indoor(weather):
    return bool(weather) and (weather.get("indoor") is True or weather.get("kind") == "indoor")


def _fmt_number(value):
    if value is None:
        return None
    number = float(value)
    if number == int(number):
        return str(int(number))
    return f"{number:.1f}".rstrip("0").rstrip(".") if abs(number * 10 - int(number * 10)) < 1e-9 else str(number)


def _claim(claim_id, text):
    return {"id": claim_id, "text": text}


def _evidence(evidence_id, text):
    return {"id": evidence_id, "text": text}


def build_verify_input(board, lines, injuries=None, weather=None, date=None, tz_name=None):
    """Return {claims, evidence} that nfl verify --input can load."""
    games = _games_from_board(board)
    if parse_game_date(date) is not None:
        games = filter_games_by_date(games, date, tz_name or DEFAULT_TZ)
    games = sorted(games, key=lambda row: str(row.get("id")))
    line_map = _lines_by_id(lines)
    injury_map = _injury_games(injuries)
    weather_map = weather or {}
    claims = []
    evidence = []
    seen_evidence = set()

    def add_evidence(evidence_id, text):
        if evidence_id in seen_evidence:
            return
        seen_evidence.add(evidence_id)
        evidence.append(_evidence(evidence_id, text))

    for game in games:
        gid = str(game.get("id"))
        label = game.get("game") or f"{game.get('away')} at {game.get('home')}"
        line = line_map.get(gid) or {}
        market = game.get("market") if game.get("market") is not None else line.get("market")
        total = game.get("market_total")
        if total is None:
            total = line.get("total")
        seen_at = (
            game.get("lines_seen_at")
            or board.get("lines_seen_at")
            or (lines or {}).get("seen_at")
        )
        source = game.get("lines_source") or board.get("lines_source") or (lines or {}).get("source")
        line_bits = [f"{label} ESPN {gid}"]
        if market is not None:
            claims.append(_claim(f"{gid}-spread", f"{label} market spread is {market}"))
            line_bits.append(f"market spread {market}")
        if total is not None:
            claims.append(_claim(f"{gid}-total", f"{label} market total is {_fmt_number(total)}"))
            line_bits.append(f"market total {_fmt_number(total)}")
        if seen_at:
            line_bits.append(f"seen_at {seen_at}")
        if source:
            line_bits.append(f"source {source}")
        if line:
            if line.get("market") is not None:
                line_bits.append(f"lines file spread {line.get('market')}")
            if line.get("total") is not None:
                line_bits.append(f"lines file total {_fmt_number(line.get('total'))}")
        add_evidence(f"lines-{gid}", ". ".join(line_bits) + ".")

        injury_items = _key_injury_items(injury_map.get(gid) or {})
        for item in injury_items:
            team = item.get("team") or ""
            player = item["player"]
            status = item["status"]
            detail = f" ({item['detail']})" if item.get("detail") else ""
            claims.append(_claim(
                f"{gid}-injury-{_norm(team)}-{_norm(player).replace(' ', '-')}",
                f"{player} ({team}) is {status} for {label}",
            ))
            add_evidence(
                f"injuries-{gid}-{_norm(player).replace(' ', '-')}",
                f"Injury list for {label} ESPN {gid}: {player} ({team}) status {status}{detail}.",
            )

        forecast = _weather_for(game, weather_map)
        if forecast and not _is_indoor(forecast):
            bits = [f"Outdoor weather for {label} ESPN {gid}"]
            if forecast.get("temp_f") is not None:
                bits.append(f"temperature {forecast['temp_f']} F")
                claims.append(_claim(
                    f"{gid}-weather-temp",
                    f"{label} kickoff temperature is {forecast['temp_f']} F",
                ))
            if forecast.get("wind_mph") is not None:
                bits.append(f"wind {forecast['wind_mph']} mph")
                claims.append(_claim(
                    f"{gid}-weather-wind",
                    f"{label} kickoff wind is {forecast['wind_mph']} mph",
                ))
            if forecast.get("gust_mph") is not None:
                bits.append(f"gusts {forecast['gust_mph']} mph")
            if forecast.get("precip_mm_h") is not None:
                bits.append(f"precipitation {forecast['precip_mm_h']} mm/h")
            if forecast.get("nws_qpf_mm") is not None:
                bits.append(f"NWS QPF {forecast['nws_qpf_mm']} mm")
            if forecast.get("source_url") or forecast.get("source"):
                bits.append(f"source {forecast.get('source_url') or forecast.get('source')}")
            if forecast.get("fetched_at"):
                bits.append(f"fetched_at {forecast['fetched_at']}")
            add_evidence(f"weather-{gid}", ". ".join(bits) + ".")
        elif forecast and _is_indoor(forecast):
            add_evidence(
                f"weather-{gid}",
                f"{label} ESPN {gid} is indoor; no outdoor forecast is used.",
            )

    if not claims:
        raise OpsError("verify-input found no claims for the selected games")
    payload = {"claims": claims, "evidence": evidence}
    payload_from_sources(input_payload=payload)
    return payload


def write_verify_input(payload, out):
    if out:
        refuse_protected_out(out)
        Path(out).write_text(json.dumps(payload, indent=1) + "\n")
    return payload


def run_verify_input(board_path, lines_path, injuries_path=None, weather_path=None,
                     date=None, tz_name=None, out=None):
    board = _load_json(board_path, "board")
    lines = _load_json(lines_path, "lines")
    injuries = _load_json(injuries_path, "injuries") if injuries_path else None
    weather = load_weather(weather_path) if weather_path else {}
    payload = build_verify_input(
        board, lines, injuries=injuries, weather=weather, date=date, tz_name=tz_name,
    )
    return write_verify_input(payload, out)
