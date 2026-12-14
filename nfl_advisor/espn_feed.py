"""Read the ESPN scoreboard and game summary fields fetch stores.

The scoreboard odds feed and the summary pickcenter are kept as separate
numbers. A difference is a disagreement, not a choice.
"""

from __future__ import annotations

import re

from nfl_advisor.errors import OpsError

SPREAD_RE = re.compile(r"([A-Z]{2,3})\s*([+-])\s*(\d+(?:\.\d+)?)")
TOTAL_RE = re.compile(r"[ou]?\s*(\d+(?:\.\d+)?)", re.I)


def scoreboard_url(season, week, season_type=2):
    return (
        "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
        f"?dates={int(season)}&seasontype={int(season_type)}&week={int(week)}"
    )


def summary_url(event_id):
    return (
        "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary"
        f"?event={event_id}"
    )


def _week_number(value, default):
    if isinstance(value, dict):
        value = value.get("number")
    if value is None or value == "":
        return int(default)
    return int(value)


def events_from_scoreboard(document, week):
    if not isinstance(document, dict) or "events" not in document:
        raise OpsError("ESPN scoreboard has no events")
    events = []
    for event in document["events"]:
        try:
            comp = event["competitions"][0]
            home = next(team for team in comp["competitors"] if team["homeAway"] == "home")
            away = next(team for team in comp["competitors"] if team["homeAway"] == "away")
        except (KeyError, IndexError, StopIteration, TypeError) as exc:
            raise OpsError(f"scoreboard event {event.get('id')} has no home and away") from exc
        odds = (comp.get("odds") or [{}])[0]
        status = ((event.get("status") or {}).get("type") or {}).get("name")
        events.append({
            "id": str(event["id"]),
            "week": _week_number(event.get("week"), week),
            "kickoff": event.get("date"),
            "home": home["team"]["abbreviation"],
            "away": away["team"]["abbreviation"],
            "neutral": bool(comp.get("neutralSite")),
            "status": status,
            "final": status == "STATUS_FINAL",
            "odds_spread": odds.get("details"),
            "odds_total": odds.get("overUnder"),
            "venue_id": str((comp.get("venue") or {}).get("id") or ""),
        })
    if not events:
        raise OpsError(f"ESPN scoreboard for week {week} has no games")
    return events


def _signed_line(text):
    raw = " ".join(str(text or "").split())
    if raw == "":
        return None
    lowered = raw.lower()
    if lowered in ("pk", "even"):
        return 0.0
    match = re.fullmatch(r"([+-])?\s*(\d+(?:\.\d+)?)", raw)
    if not match:
        return None
    number = float(match.group(2))
    if match.group(1) == "-":
        return -number
    return number


def _favorite(away, home, away_line, home_line):
    away_signed = _signed_line(away_line)
    home_signed = _signed_line(home_line)
    if away_signed is None and home_signed is None:
        return None
    if away_signed is not None and away_signed < 0:
        return f"{away} -{_points(abs(away_signed))}"
    if home_signed is not None and home_signed < 0:
        return f"{home} -{_points(abs(home_signed))}"
    if away_signed == 0 or home_signed == 0:
        return "EVEN"
    return None


def _points(number):
    value = round(float(number), 2)
    if value == int(value):
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _total_line(text, fallback=None):
    if text:
        match = TOTAL_RE.search(str(text))
        if match:
            return float(match.group(1))
    if fallback is None or fallback == "":
        return None
    return float(fallback)


def pickcenter_lines(summary, away, home):
    """DraftKings open and close from the summary pickcenter. None when it is absent."""
    rows = summary.get("pickcenter") or []
    if not rows:
        return None
    row = rows[0]
    spread = row.get("pointSpread") or {}
    total = row.get("total") or {}
    away_close = ((spread.get("away") or {}).get("close") or {}).get("line")
    home_close = ((spread.get("home") or {}).get("close") or {}).get("line")
    away_open = ((spread.get("away") or {}).get("open") or {}).get("line")
    home_open = ((spread.get("home") or {}).get("open") or {}).get("line")
    close_spread = row.get("details") or _favorite(away, home, away_close, home_close)
    open_spread = _favorite(away, home, away_open, home_open)
    close_total = _total_line(
        ((total.get("over") or {}).get("close") or {}).get("line"),
        row.get("overUnder"),
    )
    open_total = _total_line(((total.get("over") or {}).get("open") or {}).get("line"))
    if close_spread is None and close_total is None:
        return None
    return {
        "spread": close_spread,
        "total": close_total,
        "open_spread": open_spread,
        "open_total": open_total,
        "provider": (row.get("provider") or {}).get("name") or "DraftKings",
    }


def spread_identity(text):
    """(team, points) for a favorite price, or None."""
    if text is None:
        return None
    raw = str(text).strip()
    if raw.upper() == "EVEN":
        return ("EVEN", 0.0)
    match = SPREAD_RE.search(raw)
    if not match or match.group(2) != "-":
        return None
    return (match.group(1), round(float(match.group(3)), 2))


def lines_disagree(left, right, left_total=None, right_total=None):
    """True when two spread strings or two totals are both present and not the same number."""
    left_id = spread_identity(left)
    right_id = spread_identity(right)
    if left_id and right_id and left_id != right_id:
        return True
    if left_total is not None and right_total is not None:
        if round(float(left_total), 2) != round(float(right_total), 2):
            return True
    return False


def market_from_away_spread(away, home, away_spread):
    if away_spread is None:
        return None
    if abs(away_spread) < 1e-9:
        return "EVEN"
    if away_spread < 0:
        return f"{away} -{_points(abs(away_spread))}"
    return f"{home} -{_points(away_spread)}"
