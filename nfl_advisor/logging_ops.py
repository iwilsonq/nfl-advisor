"""An early board is a draft. Promote writes leans into the pick log only before kickoff."""

from __future__ import annotations

from datetime import datetime, timezone

from nfl_advisor.board import LINE_RE
from nfl_advisor.errors import OpsError


def _parse_kick(value):
    if not value:
        raise OpsError("a row is missing kickoff, so it cannot be promoted")
    text = str(value).replace("Z", "+00:00")
    kick = datetime.fromisoformat(text)
    if kick.tzinfo is None:
        kick = kick.replace(tzinfo=timezone.utc)
    return kick


def _now(value):
    if value is None:
        return datetime.now(timezone.utc)
    text = str(value).replace("Z", "+00:00")
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _points(number):
    """'8.5' and '3', the way the pick log writes a line."""
    value = round(float(number), 2)
    if value == int(value):
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def spread_side(game):
    """Team plus the signed line grade already reads, such as 'DET -8.5' or 'TB +2.5'."""
    market = game.get("market")
    if market is None or str(market).strip() == "":
        raise OpsError(f"spread lean for {game.get('game') or game.get('id')} has no market line")
    decision = (game.get("decision") or {}).get("spread")
    if decision == "home":
        team = game["home"]
    elif decision == "away":
        team = game["away"]
    else:
        raise OpsError(f"spread lean for {game.get('game')} is not home or away")
    raw = str(market).strip()
    if raw.upper() == "EVEN":
        return f"{team} +0"
    match = LINE_RE.match(raw)
    if not match or match.group(2) != "-":
        raise OpsError(f"cannot read market line {market!r} for {game.get('game')}")
    favorite, number = match.group(1), float(match.group(3))
    points = _points(number)
    if team == favorite:
        return f"{team} -{points}"
    return f"{team} +{points}"


def save_draft(board, created_at=None, not_for_log=False, reason=None):
    """Save a board as a draft. This does not touch the pick log."""
    return {
        "status": "draft",
        "not_for_log": bool(not_for_log or board.get("not_for_log")),
        "reason": reason or board.get("reason"),
        "created_at": created_at or board.get("built_at"),
        "lines_seen_at": board.get("lines_seen_at"),
        "week": board.get("week"),
        "games": board.get("games") or [],
    }


def _week(draft, game):
    week = game.get("week")
    if week is None:
        week = draft.get("week")
    if week is None:
        raise OpsError(f"{game.get('game') or game.get('id')} has no week, so it cannot be promoted")
    return int(week)


def _lean_rows(draft):
    leans = []
    for game in draft.get("games") or []:
        decision = game.get("decision") or {}
        kick = game.get("kickoff")
        if decision.get("spread") in ("home", "away"):
            leans.append({
                "espn_event_id": game["id"],
                "game": game["game"],
                "week": _week(draft, game),
                "type": "spread",
                "side": spread_side(game),
                "market_line": game.get("market"),
                "implied_home_margin": game.get("implied_home_margin"),
                "gap_pts": game.get("spread_gap"),
                "kickoff": kick,
                "lines_seen_at": game.get("lines_seen_at") or draft.get("lines_seen_at"),
                "status": "logged",
            })
        if decision.get("total") in ("over", "under"):
            leans.append({
                "espn_event_id": game["id"],
                "game": game["game"],
                "week": _week(draft, game),
                "type": "total",
                "side": f"{decision['total'].title()} {game.get('market_total')}",
                "market_line": game.get("market_total"),
                "implied_total_shaded": game.get("implied_total_shaded"),
                "gap_pts": game.get("total_gap"),
                "kickoff": kick,
                "lines_seen_at": game.get("lines_seen_at") or draft.get("lines_seen_at"),
                "status": "logged",
            })
    return leans


def promote_draft(draft, picks, now=None, logged_at=None):
    """Append the draft's leans to the model pick log. Refuses after kickoff or when the draft is not for the log."""
    if draft.get("status") != "draft":
        raise OpsError("promote only accepts a draft")
    if draft.get("not_for_log"):
        why = draft.get("reason") or "this draft is marked not for the log"
        raise OpsError(f"refusing to promote: {why}")
    if draft.get("promoted"):
        raise OpsError("this draft was already promoted")
    moment = _now(now)
    leans = _lean_rows(draft)
    if not leans:
        raise OpsError("draft has no leans to promote")
    for lean in leans:
        kick = _parse_kick(lean["kickoff"])
        if moment >= kick:
            raise OpsError(f"{lean['game']} has already kicked off ({lean['kickoff']}); not logged")
        lean["logged_at"] = logged_at or moment.isoformat()
    existing = list(picks.get("picks") or [])
    seen = {(str(row.get("espn_event_id")), row.get("type"), row.get("side")) for row in existing}
    added = []
    for lean in leans:
        key = (str(lean["espn_event_id"]), lean["type"], lean["side"])
        if key in seen:
            raise OpsError(f"pick log already has {lean['game']} {lean['type']} {lean['side']}")
        existing.append(lean)
        added.append(lean)
    updated = dict(picks)
    updated["picks"] = existing
    marked = dict(draft)
    marked["promoted"] = True
    marked["promoted_at"] = moment.isoformat()
    return updated, marked, added
