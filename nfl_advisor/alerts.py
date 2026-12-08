"""Late alerts: flag an implied number only when it moves by a point or more."""

from __future__ import annotations

from nfl_advisor.errors import OpsError

MOVE = 1.0


def _qb_delta(change, qvals):
    if not change.get("confirmed"):
        return 0.0, "not a confirmed starter change"
    old, new = change.get("from"), change.get("to")
    if old not in qvals or new not in qvals:
        raise OpsError(f"no stored quarterback value for {old} or {new}")
    return float(qvals[new]) - float(qvals[old]), f"{old} to {new}"


def compare_late(board, updates, qvals):
    """Recompute from a previous board plus inactives, quarterback status, or weather.

    Questionable tags that leave the rated starter in place do not move the number.
    A non-quarterback inactive is a caveat unless the update says to apply a stored value.
    """
    alerts = []
    caveats = []
    updates = updates or {}
    for change in updates.get("qb") or []:
        if not change.get("confirmed"):
            caveats.append({
                "team": change.get("team"),
                "player": change.get("player") or change.get("from"),
                "note": "questionable or unconfirmed; rated starter unchanged",
            })
    for inactive in updates.get("inactives") or []:
        if inactive.get("apply"):
            raise OpsError(
                f"{inactive.get('player')} is marked apply=true; this command does not invent a non-quarterback point value"
            )
        caveats.append({
            "team": inactive.get("team"),
            "player": inactive.get("player"),
            "position": inactive.get("position"),
            "value_pts": inactive.get("value_pts"),
            "applied": False,
            "note": "not applied to the number",
        })
    games = board.get("games") or []
    by_id = {str(game["id"]): game for game in games}
    sit_updates = {str(row["id"]): row for row in (updates.get("situational") or [])}
    for game in games:
        gid = str(game["id"])
        margin_delta = 0.0
        total_delta = 0.0
        reasons = []
        for change in updates.get("qb") or []:
            team = change.get("team")
            if team not in (game.get("home"), game.get("away")):
                continue
            delta, why = _qb_delta(change, qvals)
            if not change.get("confirmed"):
                continue
            sign = 1.0 if team == game.get("home") else -1.0
            margin_delta += sign * delta
            total_delta += delta
            reasons.append(f"{team} {why} ({delta:+.2f})")
        sit = sit_updates.get(gid)
        if sit is not None:
            before = sit.get("sit_home_pts_before")
            after = sit.get("sit_home_pts_after")
            if before is None or after is None:
                raise OpsError(f"situational update for {gid} needs both sit numbers")
            moved = float(after) - float(before)
            margin_delta += moved
            reasons.append(f"situational {before} to {after}")
        moved_margin = abs(margin_delta) >= MOVE
        moved_total = abs(total_delta) >= MOVE
        if moved_margin or moved_total:
            alerts.append({
                "id": gid,
                "game": game.get("game"),
                "old_implied_home_margin": game.get("implied_home_margin"),
                "new_implied_home_margin": None if game.get("implied_home_margin") is None else round(game["implied_home_margin"] + margin_delta, 2),
                "old_implied_total_shaded": game.get("implied_total_shaded"),
                "new_implied_total_shaded": None if game.get("implied_total_shaded") is None else round(game["implied_total_shaded"] + total_delta, 2),
                "margin_delta": round(margin_delta, 2),
                "total_delta": round(total_delta, 2),
                "reasons": reasons,
            })
    unused = [gid for gid in sit_updates if gid not in by_id]
    if unused:
        raise OpsError(f"situational update names games that are not on the board: {unused}")
    if not alerts:
        return {
            "message": "No number moved by a point.",
            "alerts": [],
            "caveats": caveats,
        }
    return {
        "message": f"{len(alerts)} number(s) moved by a point or more.",
        "alerts": alerts,
        "caveats": caveats,
    }
