"""An early board is a draft. Promote writes leans into the pick log only before kickoff."""

from __future__ import annotations

from datetime import datetime, timezone

from nfl_advisor.board import LINE_RE, adjust_spread_gap, lean_decision, parse_market
from nfl_advisor.errors import OpsError
from nfl_advisor.gameday import DEFAULT_TZ, filter_games_by_date, parse_game_date

MANUAL_SOURCE = "draft --manual-adjust"
WEATHER_SOURCE = "draft --weather-adj"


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


def _parse_points(text, label):
    try:
        return float(text)
    except (TypeError, ValueError) as exc:
        raise OpsError(f"{label} amount {text!r} is not a number") from exc


def parse_manual_adjust(text):
    """ID:spread|total:PTS:REASON. The reason may contain colons."""
    parts = str(text).split(":", 3)
    if len(parts) != 4 or not all(part.strip() for part in parts[:3]):
        raise OpsError(
            "manual adjustment must be ID:spread|total:PTS:REASON, "
            f"for example 401873111:total:-1:16 mph wind, gusts to 27; got {text!r}"
        )
    game_id, target, points, reason = (part.strip() for part in parts)
    if target not in ("spread", "total"):
        raise OpsError(f"manual adjustment target must be spread or total, not {target!r}")
    if not reason:
        raise OpsError(f"manual adjustment {game_id} needs a reason")
    return {
        "id": game_id,
        "target": target,
        "amount": _parse_points(points, "manual adjustment"),
        "reason": reason,
        "source": MANUAL_SOURCE,
    }


def parse_weather_adj(text):
    """ID:PTS:REASON. Always a total adjustment from draft --weather-adj."""
    parts = str(text).split(":", 2)
    if len(parts) != 3 or not parts[0].strip() or not parts[1].strip():
        raise OpsError(
            "weather adjustment must be ID:PTS:REASON, "
            f"for example 401873123:-1.5:NWS rain; got {text!r}"
        )
    game_id, points, reason = parts[0].strip(), parts[1].strip(), parts[2].strip()
    if not reason:
        raise OpsError(f"weather adjustment {game_id} needs a reason")
    return {
        "id": game_id,
        "target": "total",
        "amount": _parse_points(points, "weather adjustment"),
        "reason": reason,
        "source": WEATHER_SOURCE,
    }


def _apply_one(row, adjustment):
    amount = float(adjustment["amount"])
    target = adjustment["target"]
    record = {
        "id": str(row.get("id")),
        "game": row.get("game"),
        "target": target,
        "amount": amount,
        "reason": adjustment["reason"],
        "source": adjustment["source"],
    }
    row.setdefault("adjustments", []).append(record)
    if target == "total":
        if row.get("implied_total_shaded") is None:
            raise OpsError(f"{row.get('game') or row.get('id')} has no implied total to adjust")
        implied = float(row["implied_total_shaded"]) + amount
        row["implied_total_shaded"] = round(implied, 2)
        market = row.get("market_total")
        gap = None if market is None else implied - float(market)
        row["total_gap"] = None if gap is None else round(gap, 2)
    else:
        if row.get("implied_home_margin") is None:
            raise OpsError(f"{row.get('game') or row.get('id')} has no implied spread to adjust")
        implied = float(row["implied_home_margin"]) + amount
        row["implied_home_margin"] = round(implied, 2)
        if row.get("spread_gap") is not None:
            row["spread_gap"] = round(float(row["spread_gap"]) + amount, 2)
        if row.get("spread_gap_at_1_5") is not None:
            row["spread_gap_at_1_5"] = round(float(row["spread_gap_at_1_5"]) + amount, 2)
        market_margin = row.get("market_home_margin")
        if market_margin is None and row.get("market") and row.get("home"):
            market_margin = parse_market(row.get("market"), row.get("home"))
            row["market_home_margin"] = market_margin
        implied = row.get("implied_home_margin")
        implied_alt = row.get("implied_home_margin_at_1_5")
        if implied_alt is None and market_margin is not None and row.get("spread_gap_at_1_5") is not None:
            implied_alt = float(market_margin) + float(row["spread_gap_at_1_5"])
            row["implied_home_margin_at_1_5"] = round(implied_alt, 2)
        adjusted, key_note = adjust_spread_gap(row.get("spread_gap"), market_margin, implied)
        adjusted_alt, key_note_alt = adjust_spread_gap(
            row.get("spread_gap_at_1_5"), market_margin, implied_alt
        )
        row["spread_gap_adjusted"] = None if adjusted is None else round(adjusted, 2)
        row["spread_gap_at_1_5_adjusted"] = None if adjusted_alt is None else round(adjusted_alt, 2)
        row["key_numbers"] = key_note
        row["key_numbers_at_1_5"] = key_note_alt
    decision = dict(row.get("decision") or {})
    alt = row.get("spread_gap_at_1_5_adjusted")
    if alt is None:
        alt = row.get("spread_gap_at_1_5")
    fitted = row.get("spread_gap_adjusted")
    if fitted is None:
        fitted = row.get("spread_gap")
    if alt is None:
        alt = fitted
    recomputed = lean_decision(fitted, alt, row.get("total_gap"))
    if target == "total" and recomputed["total"] is not None:
        decision["total"] = recomputed["total"]
    if target == "spread" and recomputed["spread"] is not None:
        decision["spread"] = recomputed["spread"]
    row["decision"] = decision
    return record


def apply_draft_adjustments(games, adjustments):
    """Copy the board games, record each adjustment, and recompute that side's gap and decision."""
    copied = []
    by_id = {}
    for game in games or []:
        row = dict(game)
        if isinstance(row.get("decision"), dict):
            row["decision"] = dict(row["decision"])
        copied.append(row)
        by_id.setdefault(str(row.get("id")), []).append(row)
    applied = []
    for adjustment in adjustments or []:
        rows = by_id.get(str(adjustment["id"]))
        if not rows:
            raise OpsError(f"no game {adjustment['id']} on this board")
        for row in rows:
            applied.append(_apply_one(row, adjustment))
    return copied, applied


def save_draft(board, created_at=None, not_for_log=False, reason=None, adjustments=None,
               date=None, tz_name=None):
    """Save a board as a draft. This does not touch the pick log."""
    source_games = board.get("games") or []
    if parse_game_date(date) is not None:
        source_games = filter_games_by_date(source_games, date, tz_name or DEFAULT_TZ)
        kept = {str(game.get("id")) for game in source_games}
        adjustments = [row for row in (adjustments or []) if str(row.get("id")) in kept]
    games, applied = apply_draft_adjustments(source_games, adjustments)
    payload = {
        "status": "draft",
        "not_for_log": bool(not_for_log or board.get("not_for_log")),
        "reason": reason or board.get("reason"),
        "created_at": created_at or board.get("built_at"),
        "lines_seen_at": board.get("lines_seen_at"),
        "week": board.get("week"),
        "adjustments": applied,
        "games": games,
    }
    if parse_game_date(date) is not None:
        payload["game_date"] = str(date)
        payload["game_date_tz"] = tz_name or DEFAULT_TZ
    return payload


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


def promote_draft(draft, picks, now=None, logged_at=None, date=None, tz_name=None):
    """Append the draft's leans to the model pick log. Refuses after kickoff or when the draft is not for the log."""
    if draft.get("status") != "draft":
        raise OpsError("promote only accepts a draft")
    if draft.get("not_for_log"):
        why = draft.get("reason") or "this draft is marked not for the log"
        raise OpsError(f"refusing to promote: {why}")
    wanted = parse_game_date(date)
    if draft.get("promoted") and wanted is None:
        raise OpsError("this draft was already promoted")
    promoted_dates = list(draft.get("promoted_dates") or [])
    if wanted is not None and str(wanted) in promoted_dates:
        raise OpsError(f"this draft was already promoted for {wanted}")
    if draft.get("promoted") and wanted is not None:
        raise OpsError("this draft was already promoted")
    moment = _now(now)
    scoped = dict(draft)
    if wanted is not None:
        scoped["games"] = filter_games_by_date(draft.get("games") or [], wanted, tz_name or DEFAULT_TZ)
    leans = _lean_rows(scoped)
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
    marked["promoted_at"] = moment.isoformat()
    if wanted is None:
        marked["promoted"] = True
    else:
        promoted_dates.append(str(wanted))
        marked["promoted_dates"] = promoted_dates
        remaining = []
        logged_ids = {str(row.get("espn_event_id")) for row in existing}
        for game in draft.get("games") or []:
            decision = game.get("decision") or {}
            has_lean = decision.get("spread") in ("home", "away") or decision.get("total") in ("over", "under")
            if has_lean and str(game.get("id")) not in logged_ids:
                remaining.append(game)
        marked["promoted"] = not remaining
        marked["game_date"] = str(wanted)
        marked["game_date_tz"] = tz_name or DEFAULT_TZ
    return updated, marked, added
