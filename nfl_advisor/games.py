"""Load completed games and refuse a count that does not match the schedule."""

from __future__ import annotations

import json
from pathlib import Path

from nfl_advisor.errors import OpsError

MONDAY_DAL_SEA = "401873108"


def read_json(path):
    with open(path) as f:
        return json.load(f)


def game_from_summary(summary, gid, week):
    """Return a game row from an ESPN summary, or None when it is not final."""
    try:
        comp = summary["header"]["competitions"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise OpsError(f"summary {gid} has no header competition") from exc
    status = comp.get("status", {}).get("type", {}).get("name")
    if status != "STATUS_FINAL":
        return None
    home = away = None
    for team in comp.get("competitors") or []:
        row = {
            "abbr": team["team"]["abbreviation"],
            "score": team.get("score"),
        }
        if team.get("homeAway") == "home":
            home = row
        elif team.get("homeAway") == "away":
            away = row
    if home is None or away is None or home["score"] is None or away["score"] is None:
        raise OpsError(f"final {gid} is missing a home or away score")
    if week is None:
        raise OpsError(f"final {gid} is not on the completed schedule, so it has no week")
    return {
        "week": int(week),
        "date": comp.get("date"),
        "home": home["abbr"],
        "away": away["abbr"],
        "hs": int(home["score"]),
        "as_": int(away["score"]),
        "neutral": bool(comp.get("neutralSite")),
        "id": str(gid),
        "ot": "OT" in ((comp.get("status") or {}).get("type", {}).get("detail") or ""),
    }


def passing_from_summary(summary):
    out = {}
    for team in (summary.get("boxscore") or {}).get("players") or []:
        abbr = team["team"]["abbreviation"]
        for cat in team.get("statistics") or []:
            if cat.get("name") != "passing":
                continue
            out[abbr] = [
                [athlete["athlete"]["displayName"], (athlete.get("stats") or [None])[0]]
                for athlete in cat.get("athletes") or []
            ]
    return out


def _schedule_index(schedule):
    by_id = {}
    for row in schedule:
        gid = str(row["id"])
        if gid in by_id:
            raise OpsError(f"schedule lists {gid} twice")
        by_id[gid] = row
    return by_id


def load_completed_games(games_path, schedule_path, summaries_dir=None):
    """Load finals and merge any final summary the games file skipped.

    `adopted.load_completed_games()` only scanned games.json, pm/*.json, and one
    Houston-Pittsburgh file, so Monday DAL at SEA (401873108) never got in.
    A summary directory is part of the load, and the result has to match the
    completed schedule exactly.
    """
    games = read_json(games_path)
    schedule = read_json(schedule_path)
    by_sched = _schedule_index(schedule)
    by_id = {}
    for game in games:
        gid = str(game["id"])
        row = dict(game)
        row["id"] = gid
        row["hs"] = int(row["hs"])
        row["as_"] = int(row.get("as_", row.get("as")))
        row["week"] = int(row["week"])
        row["neutral"] = bool(row.get("neutral"))
        by_id[gid] = row
    if summaries_dir:
        folder = Path(summaries_dir)
        if not folder.is_dir():
            raise OpsError(f"summaries directory does not exist: {folder}")
        for path in sorted(folder.glob("*.json")):
            gid = path.stem
            summary = read_json(path)
            week = (by_sched.get(gid) or {}).get("week")
            rec = game_from_summary(summary, gid, week)
            if rec is None:
                continue
            if gid not in by_id:
                by_id[gid] = rec
    loaded = sorted(by_id.values(), key=lambda g: (g.get("date") or "", g["id"]))
    check_schedule(loaded, schedule)
    return loaded


def check_schedule(games, schedule):
    completed = {str(row["id"]) for row in schedule if row.get("completed", True)}
    loaded = {str(g["id"]) for g in games}
    missing = sorted(completed - loaded)
    extra = sorted(loaded - completed)
    if missing or extra or len(loaded) != len(completed):
        raise OpsError(
            f"completed-game count {len(loaded)} does not match the completed schedule "
            f"{len(completed)}; missing {missing}; extra {extra}"
        )


def load_box(box_path, summaries_dir=None):
    box = {}
    if box_path:
        raw = read_json(box_path)
        for gid, teams in raw.items():
            if not isinstance(teams, dict):
                continue
            box[str(gid)] = {
                abbr: [list(pair) for pair in passers]
                for abbr, passers in teams.items()
                if not str(abbr).startswith("_") and isinstance(passers, list)
            }
    if summaries_dir:
        for path in sorted(Path(summaries_dir).glob("*.json")):
            gid = path.stem
            passing = passing_from_summary(read_json(path))
            if passing and gid not in box:
                box[gid] = passing
    return box


def require_boxes(games, box):
    missing = []
    for game in games:
        gid = str(game["id"])
        sides = box.get(gid) or {}
        if game["home"] not in sides or game["away"] not in sides:
            missing.append(gid)
    if missing:
        raise OpsError(
            "passing box is missing for "
            + ", ".join(missing[:12])
            + ("..." if len(missing) > 12 else "")
            + "; refusing to invent quarterback attempts"
        )
