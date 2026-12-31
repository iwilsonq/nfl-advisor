"""Write ratings and the model pick log in the shared football-feed/v1 format."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from nfl_advisor.errors import OpsError
from nfl_advisor.games import read_json
from nfl_advisor.grade import SPREAD_RE, TOTAL_RE

SCHEMA = "football-feed/v1"
LEAGUE = "nfl"
FEED_TZ = ZoneInfo("America/Los_Angeles")

# NFL uses the abbreviation lowercased as the team key. Group is the division.
DIVISIONS = {
    "ARI": "NFC West",
    "ATL": "NFC South",
    "BAL": "AFC North",
    "BUF": "AFC East",
    "CAR": "NFC South",
    "CHI": "NFC North",
    "CIN": "AFC North",
    "CLE": "AFC North",
    "DAL": "NFC East",
    "DEN": "AFC West",
    "DET": "NFC North",
    "GB": "NFC North",
    "HOU": "AFC South",
    "IND": "AFC South",
    "JAX": "AFC South",
    "KC": "AFC West",
    "LAC": "AFC West",
    "LAR": "NFC West",
    "LV": "AFC West",
    "MIA": "AFC East",
    "MIN": "NFC North",
    "NE": "AFC East",
    "NO": "NFC South",
    "NYG": "NFC East",
    "NYJ": "AFC East",
    "PHI": "NFC East",
    "PIT": "AFC North",
    "SEA": "NFC West",
    "SF": "NFC West",
    "TB": "NFC South",
    "TEN": "AFC South",
    "WSH": "NFC East",
}

# Source statuses that are not already one of the five feed values.
# Doubtful is treated as questionable. Anything else that is not clearly
# active, out, IR, or opted out maps to questionable.
PLAYER_STATUSES = ("active", "questionable", "out", "opted_out", "ir")

RATINGS_TOP_KEYS = ("schema", "league", "updated_at", "teams", "players")
PICKS_TOP_KEYS = ("schema", "league", "updated_at", "record", "picks")
TEAM_KEYS = (
    "key", "name", "abbr", "group", "record", "overall", "offense", "defense",
    "home_edge", "note",
)
PLAYER_KEYS = ("name", "team", "position", "value", "status", "note")
PICK_KEYS = (
    "id", "kickoff", "event", "game", "away", "home", "market", "lean", "line",
    "rating_line", "gap", "book", "line_seen_at", "reasons", "status", "grade",
    "result", "logged_at", "graded_at",
)

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

ISO_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)
PT_STAMP_RE = re.compile(
    r"(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+)?"
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+"
    r"(\d{1,2})(?:,\s*(\d{4}))?,?\s+"
    r"(?:(\d{4})\s+)?"
    r"(\d{1,2}):(\d{2})\s*(AM|PM)\s*PT",
    re.I,
)
DATE_ONLY_RE = re.compile(
    r"(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+)?"
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+"
    r"(\d{1,2}),\s*(\d{4})",
    re.I,
)
GAME_RE = re.compile(r"^\s*([A-Z]{2,3})\s+at\s+([A-Z]{2,3})\s*$", re.I)
SCORE_RE = re.compile(r"\b([A-Z]{2,3})\s+(\d+)\b")
TOTAL_ONLY_RE = re.compile(r"^\s*total\s+\d+\s*$", re.I)
FIRST_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _norm(text):
    return str(text).replace("−", "-").replace("–", "-").replace("—", "-")


def team_key(abbr):
    if not abbr:
        return None
    return str(abbr).strip().lower()


def format_feed_time(moment):
    local = moment.astimezone(FEED_TZ).replace(microsecond=0)
    return local.isoformat()


def parse_feed_time(value, default_year=None):
    """Return an aware datetime, or None when the source has no usable stamp.

    Naive and Zulu values are converted to America/Los_Angeles. PT prose stamps
    such as 'Sat Dec 5, 2026 1:06 PM PT' are read as Pacific time. A date with
    no clock time is midnight PT. A stamp with no year uses default_year.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        moment = value
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=FEED_TZ)
        return moment
    text = _norm(value).strip()
    if not text:
        return None
    iso_candidate = text.replace("Z", "+00:00")
    if ISO_RE.match(text) or ISO_RE.match(iso_candidate):
        try:
            moment = datetime.fromisoformat(iso_candidate)
        except ValueError:
            moment = None
        if moment is not None:
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=FEED_TZ)
            return moment
    match = PT_STAMP_RE.search(text)
    if match:
        month = MONTHS[match.group(1).lower()[:3]]
        day = int(match.group(2))
        year = match.group(3) or match.group(4) or default_year
        if year is None:
            return None
        hour = int(match.group(5))
        minute = int(match.group(6))
        ampm = match.group(7).upper()
        if ampm == "PM" and hour != 12:
            hour += 12
        if ampm == "AM" and hour == 12:
            hour = 0
        return datetime(int(year), month, day, hour, minute, tzinfo=FEED_TZ)
    date_match = DATE_ONLY_RE.search(text)
    if date_match:
        month = MONTHS[date_match.group(1).lower()[:3]]
        day = int(date_match.group(2))
        year = int(date_match.group(3))
        return datetime(year, month, day, 0, 0, tzinfo=FEED_TZ)
    leading = text.split("(", 1)[0].strip()
    if leading and leading != text:
        return parse_feed_time(leading, default_year=default_year)
    return None


def stamp_or_none(value, default_year=None):
    moment = parse_feed_time(value, default_year=default_year)
    if moment is None:
        return None
    return format_feed_time(moment)


def resolve_now(now):
    if now is None or str(now).strip() == "":
        return datetime.now(FEED_TZ)
    moment = parse_feed_time(now)
    if moment is None:
        raise OpsError(f"cannot read --now {now!r} as an ISO 8601 timestamp")
    return moment


def map_player_status(raw):
    """Map a source injury string onto the five feed statuses.

    Conservative rules:
    - Injured Reserve / IR -> ir
    - opted out -> opted_out
    - Out ... -> out
    - Questionable or Doubtful -> questionable
    - Active, Started, Expected to start/play -> active
    - Unconfirmed, not on the injury list, or any other wording -> questionable
    """
    text = _norm(raw or "").strip().lower()
    if not text:
        return "questionable"
    if text in PLAYER_STATUSES:
        return text
    if "injured reserve" in text or re.search(r"\bir\b", text):
        return "ir"
    if "opted out" in text or "opt-out" in text or "opted_out" in text:
        return "opted_out"
    if text.startswith("out") or re.search(r"\bout\b", text):
        return "out"
    if "questionable" in text or "doubtful" in text:
        return "questionable"
    if (
        text.startswith("active")
        or text.startswith("started")
        or "expected to start" in text
        or "expected to play" in text
    ):
        return "active"
    return "questionable"


def _as_float(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = _norm(value).strip()
    match = FIRST_NUMBER_RE.search(text)
    if not match:
        return None
    return float(match.group(0))


def _team_home_edge(team, ratings):
    for key in ("home_edge", "base_home"):
        if team.get(key) is not None and team.get(key) != "":
            return _as_float(team.get(key))
    return None


def export_teams(ratings):
    rows = ratings.get("teams") or []
    if len(rows) != 32:
        raise OpsError(f"ratings has {len(rows)} teams, expected 32")
    teams = []
    seen = set()
    for row in rows:
        abbr = str(row.get("abbr") or "").strip().upper()
        if abbr not in DIVISIONS:
            raise OpsError(f"unknown team abbreviation {abbr!r}")
        key = team_key(abbr)
        if key in seen:
            raise OpsError(f"duplicate team {abbr}")
        seen.add(key)
        note = row.get("note")
        teams.append({
            "key": key,
            "name": row.get("team") or row.get("name"),
            "abbr": abbr,
            "group": DIVISIONS[abbr],
            "record": row.get("record"),
            "overall": _as_float(row.get("overall")),
            "offense": _as_float(row.get("offense")),
            "defense": _as_float(row.get("defense")),
            "home_edge": _team_home_edge(row, ratings),
            "note": " ".join(str(note).split()) if note else None,
        })
    missing = [abbr for abbr in DIVISIONS if team_key(abbr) not in seen]
    if missing:
        raise OpsError(f"ratings is missing teams {missing}")
    return teams


def export_players(ratings):
    players = []
    for row in ratings.get("players") or []:
        abbr = str(row.get("team") or "").strip().upper()
        if abbr not in DIVISIONS:
            raise OpsError(f"player {row.get('player')!r} has unknown team {abbr!r}")
        value = row.get("value_pts")
        if value is None:
            value = row.get("value")
        status_raw = row.get("status")
        note = row.get("note")
        players.append({
            "name": row.get("player") or row.get("name"),
            "team": team_key(abbr),
            "position": row.get("position"),
            "value": _as_float(value),
            "status": map_player_status(status_raw),
            "note": " ".join(str(note).split()) if note else None,
        })
    return players


def model_picks(picks_doc):
    """Model-record leans only. Ian's bets and in_model_record false stay out."""
    rows = []
    for pick in picks_doc.get("picks") or []:
        if pick.get("in_model_record") is False:
            continue
        rows.append(pick)
    return rows


def _parse_game(game):
    match = GAME_RE.match(_norm(game or ""))
    if not match:
        raise OpsError(f"cannot read game {game!r} as 'AWAY at HOME'")
    return match.group(1).upper(), match.group(2).upper()


def _parse_spread_side(side):
    match = SPREAD_RE.search(_norm(side or ""))
    if not match:
        return None, None
    abbr = match.group(1).upper()
    number = float(match.group(3))
    signed = number if match.group(2) == "+" else -number
    return abbr, signed


def _signed_for_team(line_text, team, home, away):
    match = SPREAD_RE.search(_norm(line_text or ""))
    if not match:
        return None
    abbr = match.group(1).upper()
    number = float(match.group(3))
    signed_for_abbr = number if match.group(2) == "+" else -number
    if abbr == team:
        return signed_for_abbr
    if abbr in (home, away):
        return -signed_for_abbr
    return None


def _parse_total_side(side):
    match = TOTAL_RE.search(_norm(side or ""))
    if not match:
        return None, None
    return match.group(1).lower(), float(match.group(2))


def _market_total(market_line, side_line):
    if isinstance(market_line, (int, float)) and not isinstance(market_line, bool):
        return float(market_line)
    text = _norm(market_line or "")
    ou = re.search(r"(?:O/U|over/under)\s+(\d+(?:\.\d+)?)", text, re.I)
    if ou:
        return float(ou.group(1))
    if side_line is not None:
        return float(side_line)
    number = _as_float(text)
    return number


def _rating_total(pick):
    if pick.get("implied_total_shaded") is not None:
        return _as_float(pick.get("implied_total_shaded"))
    implied = pick.get("implied_line")
    if implied is None:
        return None
    return _as_float(implied)


def _rating_spread(pick, lean, home, away):
    implied = pick.get("implied_line")
    signed = _signed_for_team(implied, lean, home, away) if implied else None
    if signed is not None:
        return signed
    margin = pick.get("implied_home_margin")
    if margin is None:
        return None
    home_margin = _as_float(margin)
    if home_margin is None:
        return None
    # Home margin is positive when home is favored. The lean's line is the
    # opposite sign of that team's expected margin.
    if lean == home:
        return -home_margin
    if lean == away:
        return home_margin
    return None


def _reasons_list(reasons):
    if reasons is None:
        return None
    if isinstance(reasons, list):
        items = [str(item).strip() for item in reasons if str(item).strip()]
        return items or None
    text = str(reasons).strip()
    if not text:
        return None
    parts = [part.strip() for part in SENTENCE_RE.split(text) if part.strip()]
    return parts or [text]


def _pick_status(pick, grade):
    raw = str(pick.get("status") or "").strip().lower()
    if raw in {"open", "graded", "void"}:
        return raw
    if grade in {"W", "L", "P"}:
        return "graded"
    if raw in {"pending", ""}:
        return "open"
    return "open"


def _grade_letter(pick):
    result = pick.get("result")
    if isinstance(result, dict):
        letter = result.get("result")
    else:
        letter = result if isinstance(result, str) else pick.get("grade")
    if letter is None:
        return None
    letter = str(letter).strip().upper()
    if letter in {"W", "L", "P"}:
        return letter
    return None


def _final_score_text(pick):
    result = pick.get("result")
    if isinstance(result, dict):
        return result.get("final_score")
    return pick.get("final_score")


def format_result(pick, away, home):
    """'AWAY as, HOME hs' when both team scores are in the source, else null."""
    text = _final_score_text(pick)
    if not text:
        return None
    cleaned = _norm(text)
    if TOTAL_ONLY_RE.match(cleaned.split("(")[0].strip()):
        return None
    scores = {abbr.upper(): int(pts) for abbr, pts in SCORE_RE.findall(cleaned)}
    if away in scores and home in scores:
        return f"{away} {scores[away]}, {home} {scores[home]}"
    return None


def _year_hint(pick):
    for key in ("logged_at", "kickoff", "seen_at", "lines_seen_at"):
        moment = parse_feed_time(pick.get(key))
        if moment is not None:
            return moment.year
    result = pick.get("result")
    if isinstance(result, dict):
        moment = parse_feed_time(result.get("graded_at"))
        if moment is not None:
            return moment.year
    return 2026


def _kickoff_stamp(pick, year):
    for key in ("kickoff", "kickoff_pt"):
        stamp = stamp_or_none(pick.get(key), default_year=year)
        if stamp:
            return stamp
    return None


def _line_seen_stamp(pick, year):
    for key in ("lines_seen_at", "seen_at"):
        stamp = stamp_or_none(pick.get(key), default_year=year)
        if stamp:
            return stamp
    return None


def _graded_at_stamp(pick, year):
    result = pick.get("result")
    raw = None
    if isinstance(result, dict):
        raw = result.get("graded_at")
    if raw is None:
        raw = pick.get("graded_at")
    return stamp_or_none(raw, default_year=year)


def pick_id(kickoff_stamp, away, home, market):
    if not kickoff_stamp:
        raise OpsError(f"cannot build a stable id for {away} at {home} {market}: missing kickoff")
    day = kickoff_stamp[:10]
    return f"{day}-{team_key(away)}-{team_key(home)}-{market}"


def export_pick(pick):
    away, home = _parse_game(pick.get("game"))
    market = str(pick.get("type") or pick.get("market") or "").strip().lower()
    if market not in {"spread", "total"}:
        raise OpsError(f"pick {pick.get('game')!r} has market {market!r}, expected spread or total")
    year = _year_hint(pick)
    kickoff = _kickoff_stamp(pick, year)
    week = pick.get("week")
    event = f"Week {int(week)}" if week is not None else None
    side = pick.get("side") or pick.get("bet")
    if market == "spread":
        lean_abbr, line = _parse_spread_side(side)
        if lean_abbr is None:
            lean_abbr, line = None, None
        if lean_abbr is None and pick.get("market_line"):
            # Fall back to the logged side only; do not invent a lean.
            lean_abbr, line = None, None
        lean = team_key(lean_abbr) if lean_abbr else None
        if line is None and lean_abbr:
            line = _signed_for_team(pick.get("market_line"), lean_abbr, home, away)
        rating_line = _rating_spread(pick, lean_abbr, home, away) if lean_abbr else None
    else:
        lean, side_line = _parse_total_side(side)
        line = _market_total(pick.get("market_line"), side_line)
        rating_line = _rating_total(pick)
    gap = None
    if rating_line is not None and line is not None:
        gap = round(abs(float(rating_line) - float(line)), 2)
    grade = _grade_letter(pick)
    status = _pick_status(pick, grade)
    if status != "graded":
        grade = None if status == "open" else grade
    result = format_result(pick, away, home) if status == "graded" else None
    logged_at = stamp_or_none(pick.get("logged_at"), default_year=year)
    graded_at = _graded_at_stamp(pick, year) if status == "graded" else None
    return {
        "id": pick_id(kickoff, away, home, market),
        "kickoff": kickoff,
        "event": event,
        "game": f"{away} vs {home}",
        "away": team_key(away),
        "home": team_key(home),
        "market": market,
        "lean": lean,
        "line": None if line is None else float(line),
        "rating_line": None if rating_line is None else float(rating_line),
        "gap": gap,
        "book": pick.get("book"),
        "line_seen_at": _line_seen_stamp(pick, year),
        "reasons": _reasons_list(pick.get("reasons")),
        "status": status,
        "grade": grade,
        "result": result,
        "logged_at": logged_at,
        "graded_at": graded_at,
    }


def tally_record(picks):
    ats = {"wins": 0, "losses": 0, "pushes": 0}
    totals = {"wins": 0, "losses": 0, "pushes": 0}
    open_count = 0
    bucket_for = {"spread": ats, "total": totals}
    letter_for = {"W": "wins", "L": "losses", "P": "pushes"}
    for pick in picks:
        if pick["status"] == "open":
            open_count += 1
            continue
        if pick["status"] != "graded":
            continue
        bucket = bucket_for.get(pick["market"])
        key = letter_for.get(pick.get("grade"))
        if bucket is None or key is None:
            raise OpsError(
                f"graded pick {pick.get('id')} is missing a W/L/P grade "
                f"(market {pick.get('market')!r}, grade {pick.get('grade')!r})"
            )
        bucket[key] += 1
    return {"ats": ats, "totals": totals, "open": open_count}


def _source_record(picks_doc):
    record = picks_doc.get("record") or {}
    ats = record.get("ats") or {}
    totals = record.get("totals") or {}

    def triple(block):
        return {
            "wins": int(block.get("wins", block.get("w", 0)) or 0),
            "losses": int(block.get("losses", block.get("l", 0)) or 0),
            "pushes": int(block.get("pushes", block.get("p", 0)) or 0),
        }

    if not ats and not totals:
        return None
    return {"ats": triple(ats), "totals": triple(totals)}


def assert_record_matches(record, picks, source_record=None):
    computed = tally_record(picks)
    if computed != record:
        raise OpsError(
            "feed record does not match the exported picks: "
            f"record {record} != picks {computed}"
        )
    if source_record is not None:
        for label in ("ats", "totals"):
            if source_record[label] != computed[label]:
                raise OpsError(
                    f"source {label} record {source_record[label]} does not match "
                    f"the exported picks {computed[label]}"
                )
    return computed


def build_ratings_feed(ratings, now):
    updated_at = format_feed_time(resolve_now(now) if not isinstance(now, datetime) else now)
    payload = {
        "schema": SCHEMA,
        "league": LEAGUE,
        "updated_at": updated_at,
        "teams": export_teams(ratings),
        "players": export_players(ratings),
    }
    extra = set(payload) - set(RATINGS_TOP_KEYS)
    if extra:
        raise OpsError(f"ratings feed has extra keys {sorted(extra)}")
    return payload


def build_picks_feed(picks_doc, now):
    updated_at = format_feed_time(resolve_now(now) if not isinstance(now, datetime) else now)
    exported = [export_pick(pick) for pick in model_picks(picks_doc)]
    ids = [row["id"] for row in exported]
    if len(ids) != len(set(ids)):
        raise OpsError(f"duplicate pick ids in export: {ids}")
    record = tally_record(exported)
    assert_record_matches(record, exported, _source_record(picks_doc))
    payload = {
        "schema": SCHEMA,
        "league": LEAGUE,
        "updated_at": updated_at,
        "record": record,
        "picks": exported,
    }
    extra = set(payload) - set(PICKS_TOP_KEYS)
    if extra:
        raise OpsError(f"picks feed has extra keys {sorted(extra)}")
    return payload


def refuse_overwrite(out_dir, ratings_path, picks_path):
    out = Path(out_dir).resolve()
    sources = {
        Path(ratings_path).resolve(): "ratings",
        Path(picks_path).resolve(): "picks",
    }
    for name in ("ratings.json", "picks.json"):
        dest = (out / name).resolve()
        if dest in sources:
            raise OpsError(
                f"refusing --out-dir {out_dir}: writing {dest} would overwrite the source {sources[dest]} file"
            )
    source_dirs = {Path(ratings_path).resolve().parent, Path(picks_path).resolve().parent}
    if out in source_dirs and (
        (out / "ratings.json").resolve() == Path(ratings_path).resolve()
        or (out / "picks.json").resolve() == Path(picks_path).resolve()
    ):
        raise OpsError(
            f"refusing --out-dir {out_dir}: it would overwrite the source ratings.json or picks.json"
        )


def _target_mode(dest):
    """Keep an existing file's mode. New dashboard files are 0644 so another process can read them."""
    try:
        return dest.stat().st_mode & 0o777
    except FileNotFoundError:
        return 0o644


def atomic_write_json(path, payload):
    """Write JSON to a temp file in the same folder, then os.replace."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    mode = _target_mode(dest)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, dest)
    except Exception:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass
        raise


def null_fields(ratings_feed, picks_feed):
    """Fields that are null on every exported row of that kind, plus pick fields null on any row."""
    always = {"ratings": [], "players": [], "picks": []}
    sometimes = {"picks": []}
    for kind, rows, keys in (
        ("ratings", ratings_feed.get("teams") or [], TEAM_KEYS),
        ("players", ratings_feed.get("players") or [], PLAYER_KEYS),
        ("picks", picks_feed.get("picks") or [], PICK_KEYS),
    ):
        if not rows:
            continue
        for key in keys:
            values = [row.get(key) for row in rows]
            if all(value is None for value in values):
                always[kind].append(key)
            elif kind == "picks" and any(value is None for value in values):
                sometimes[kind].append(key)
    return {"always_null": always, "sometimes_null": sometimes}


def export_feed(ratings_path, picks_path, out_dir, now=None):
    refuse_overwrite(out_dir, ratings_path, picks_path)
    ratings = read_json(ratings_path)
    picks_doc = read_json(picks_path)
    moment = resolve_now(now)
    ratings_feed = build_ratings_feed(ratings, moment)
    picks_feed = build_picks_feed(picks_doc, moment)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    atomic_write_json(out / "ratings.json", ratings_feed)
    atomic_write_json(out / "picks.json", picks_feed)
    return {
        "ratings": ratings_feed,
        "picks": picks_feed,
        "null_fields": null_fields(ratings_feed, picks_feed),
        "out_dir": str(out),
    }
