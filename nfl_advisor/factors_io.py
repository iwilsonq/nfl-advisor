"""Merge one week's situational factors into the season file.

The rows are `Situational.game_factors`, the same call the board uses.
Only the week's event ids are written. Earlier weeks stay as they were.
"""

from __future__ import annotations

import json
from pathlib import Path

from nfl_advisor.errors import OpsError
from nfl_advisor.situational import Situational


def week_factors(data_dir, week_ids, ratings):
    engine = Situational(data_dir=str(data_dir), fetch_weather=False)
    rating_map = {team["abbr"]: float(team["overall"]) for team in ratings["teams"]}
    starter_map = {team["abbr"]: team["starting_qb"] for team in ratings["teams"]}
    fresh = {}
    missing = []
    for gid in week_ids:
        gid = str(gid)
        if gid not in engine.by_id:
            missing.append(gid)
            continue
        fresh[gid] = engine.game_factors(
            gid, use_weather=True, ratings=rating_map, starters=starter_map,
        )
    return fresh, missing


def merge_week_factors(data_dir, week_ids, ratings, factors_path):
    """Replace only this week's ids in factors_path. Return (fresh rows, missing ids)."""
    fresh, missing = week_factors(data_dir, week_ids, ratings)
    path = Path(factors_path)
    existing = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            raise OpsError(f"factors file is not JSON: {path}") from exc
    if not isinstance(existing, dict):
        raise OpsError(f"factors file must be an object keyed by event id: {path}")
    updated = dict(existing)
    for gid, row in fresh.items():
        updated[str(gid)] = row
    for gid, row in existing.items():
        if str(gid) not in fresh and updated[str(gid)] != row:
            raise OpsError(f"refusing to change past factor row {gid}")
    return updated, fresh, missing
