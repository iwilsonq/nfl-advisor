"""NFL game-day filtering. Kickoffs are stored in UTC; the slate day is a US date."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nfl_advisor.errors import OpsError

DEFAULT_TZ = "America/New_York"


def parse_game_date(value):
    """Read YYYY-MM-DD. None means no date filter."""
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise OpsError(f"--date must be YYYY-MM-DD, got {value!r}") from exc


def resolve_tz(tz_name=None):
    name = (tz_name or DEFAULT_TZ).strip() or DEFAULT_TZ
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise OpsError(f"unknown timezone {name!r}") from exc


def parse_kickoff(value):
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        kick = datetime.fromisoformat(text)
    except ValueError as exc:
        raise OpsError(f"cannot read kickoff {value!r}") from exc
    if kick.tzinfo is None:
        kick = kick.replace(tzinfo=timezone.utc)
    return kick


def local_game_date(kickoff, tz_name=None):
    """Calendar date of a kickoff in the slate timezone."""
    moment = parse_kickoff(kickoff) if not isinstance(kickoff, datetime) else kickoff
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(resolve_tz(tz_name)).date()


def game_on_date(game, game_date, tz_name=None):
    """True when the game's kickoff falls on game_date in the slate timezone."""
    wanted = parse_game_date(game_date) if not isinstance(game_date, date) else game_date
    if wanted is None:
        return True
    kick = game.get("kickoff") if isinstance(game, dict) else None
    local = local_game_date(kick, tz_name)
    if local is None:
        label = None
        if isinstance(game, dict):
            label = game.get("game") or game.get("id")
        raise OpsError(f"{label or 'a game'} has no kickoff, so --date cannot place it on a game day")
    return local == wanted


def filter_games_by_date(games, game_date, tz_name=None):
    """Keep games whose kickoff falls on game_date. None leaves the list unchanged."""
    wanted = parse_game_date(game_date) if not isinstance(game_date, date) else game_date
    if wanted is None:
        return list(games or [])
    resolve_tz(tz_name)
    return [game for game in (games or []) if game_on_date(game, wanted, tz_name)]


def filter_lines_document(document, game_date, tz_name=None):
    """Filter a stamped lines file or an ESPN scoreboard to one game day."""
    wanted = parse_game_date(game_date) if not isinstance(game_date, date) else game_date
    if wanted is None or document is None:
        return document
    filtered = dict(document)
    if "events" in document and "games" not in document:
        events = []
        for event in document.get("events") or []:
            row = {"id": event.get("id"), "kickoff": event.get("date"), "game": event.get("id")}
            if game_on_date(row, wanted, tz_name):
                events.append(event)
        filtered["events"] = events
        return filtered
    filtered["games"] = filter_games_by_date(document.get("games") or [], wanted, tz_name)
    return filtered
