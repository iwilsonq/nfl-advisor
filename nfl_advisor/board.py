"""Slate board for one week. Lines come from the file supplied for this run."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from nfl_advisor.errors import OpsError
from nfl_advisor.gameday import filter_games_by_date, filter_lines_document
from nfl_advisor.model import HOME_PRIOR, SITUATIONAL_CAP, cap_sit
from nfl_advisor.qb_caveat import attach_qb_caveats, game_qb_caveats

SPREAD_BAR = 2.5
TOTAL_BAR = 3.0
LINE_RE = re.compile(r"^([A-Z]{2,3})\s*([+-])\s*(\d+(?:\.\d+)?)$")

# Ian named 3, 6, 7, 10, and 14. 17 is not a key number here.
# Crossing boosts follow this season's 224-game margin frequencies:
# 3 landed in 16.1% of games, 6 and 7 in 7.6%, 10 in 4.9%, 14 in 4.0%.
# Neighbors 4 and 5 landed in about 4%. Sizes stay small so a key number
# nudges a lean and does not create one from a tiny gap.
KEY_NUMBERS = (3, 6, 7, 10, 14)
KEY_CROSS_BOOST = {3: 0.40, 6: 0.20, 7: 0.20, 10: 0.10, 14: 0.08}
KEY_GET_BONUS = {3: 0.25, 6: 0.12, 7: 0.12, 10: 0.06, 14: 0.05}
KEY_LAY_PENALTY = {3: 0.25, 6: 0.12, 7: 0.12, 10: 0.06, 14: 0.05}


def parse_market(text, home):
    """Market home margin. 'DEN -3' with home NYJ is -3 (home is getting 3)."""
    if text is None:
        return None
    raw = str(text).strip()
    if raw.upper() == "EVEN":
        return 0.0
    match = LINE_RE.match(raw)
    if not match:
        raise OpsError(f"cannot read market line {text!r}")
    favorite, _sign, number = match.group(1), match.group(2), float(match.group(3))
    if _sign != "-":
        raise OpsError(f"market line {text!r} is not a favorite price")
    if favorite == home:
        return number
    return -number


def implied_home_margin(home_overall, away_overall, base_home, sit_raw, neutral=False, cap=SITUATIONAL_CAP):
    sit = cap_sit(sit_raw, cap)
    base = 0.0 if neutral else base_home
    return (home_overall - away_overall + base) + sit, sit


def gap_at_home_edge(home_overall, away_overall, base_home, sit_capped, market_home_margin, neutral, alt_base):
    """Spread gap after swapping the fitted base for another home-edge choice."""
    if market_home_margin is None:
        return None
    base = 0.0 if neutral else base_home
    alt = 0.0 if neutral else alt_base
    implied = home_overall - away_overall + base + sit_capped
    return (implied - base + alt) - market_home_margin


def signed_key_margins():
    """Key numbers on both sides of zero, as signed home margins."""
    signed = []
    for key in KEY_NUMBERS:
        signed.extend((-float(key), float(key)))
    return tuple(signed)


def keys_strictly_between(market_home_margin, implied_home_margin):
    """Signed key margins that lie strictly between the market and our implied spread."""
    if market_home_margin is None or implied_home_margin is None:
        return []
    low = min(float(market_home_margin), float(implied_home_margin))
    high = max(float(market_home_margin), float(implied_home_margin))
    return [key for key in signed_key_margins() if low < key < high]


def market_key_number(market_home_margin):
    """Absolute key number if the market sits exactly on 3, 6, 7, 10, or 14."""
    if market_home_margin is None:
        return None
    magnitude = abs(float(market_home_margin))
    for key in KEY_NUMBERS:
        if abs(magnitude - key) < 1e-9:
            return key
    return None


def lean_side_from_gap(spread_gap):
    if spread_gap is None or float(spread_gap) == 0:
        return None
    return "home" if float(spread_gap) > 0 else "away"


def market_key_role(market_home_margin, lean_side):
    """Whether the leaned side is getting the market key number or laying it."""
    key = market_key_number(market_home_margin)
    if key is None or lean_side is None or float(market_home_margin) == 0:
        return None
    home_is_favorite = float(market_home_margin) > 0
    if lean_side == "home":
        return "laying" if home_is_favorite else "getting"
    return "getting" if home_is_favorite else "laying"


def key_number_note(market_home_margin, implied_home_margin, spread_gap):
    """Record which key numbers the spread gap crosses and how the market sits on one."""
    crossed_signed = keys_strictly_between(market_home_margin, implied_home_margin)
    crossed = []
    for key in crossed_signed:
        absolute = abs(int(key)) if float(key) == int(key) else abs(key)
        if absolute not in crossed:
            crossed.append(absolute)
    side = lean_side_from_gap(spread_gap)
    on_key = market_key_number(market_home_margin)
    role = market_key_role(market_home_margin, side)
    return {
        "crossed": crossed,
        "crossed_signed": crossed_signed,
        "market_on_key": on_key,
        "lean_side": side,
        "getting_key": role == "getting",
        "laying_key": role == "laying",
        "market_role": role,
    }


def key_number_adjustment(note):
    """Points added to the absolute gap. Positive helps the lean; negative hurts it."""
    if not note:
        return 0.0
    adjustment = 0.0
    for key in note.get("crossed_signed") or []:
        adjustment += KEY_CROSS_BOOST[abs(int(key))]
    on_key = note.get("market_on_key")
    if on_key is not None and note.get("getting_key"):
        adjustment += KEY_GET_BONUS[on_key]
    elif on_key is not None and note.get("laying_key"):
        adjustment -= KEY_LAY_PENALTY[on_key]
    return adjustment


def adjust_spread_gap(spread_gap, market_home_margin, implied_home_margin):
    """Key-number-adjusted gap. The raw sign is kept so the lean side cannot flip."""
    if spread_gap is None or market_home_margin is None or implied_home_margin is None:
        return None, None
    raw = float(spread_gap)
    note = key_number_note(market_home_margin, implied_home_margin, raw)
    adjustment = key_number_adjustment(note)
    note["adjustment"] = round(adjustment, 2)
    if raw == 0:
        note["adjusted_gap"] = 0.0
        return 0.0, note
    magnitude = max(0.0, abs(raw) + adjustment)
    adjusted = magnitude if raw > 0 else -magnitude
    note["adjusted_gap"] = round(adjusted, 2)
    return adjusted, note


def implied_at_home_edge(implied_home_margin, base_home, neutral, alt_base=HOME_PRIOR):
    """Implied home margin after swapping the fitted base for another home-edge choice."""
    if implied_home_margin is None:
        return None
    if neutral:
        return float(implied_home_margin)
    return float(implied_home_margin) - float(base_home) + float(alt_base)


def lean_decision(spread_gap, spread_gap_alt, total_gap, spread_bar=SPREAD_BAR, total_bar=TOTAL_BAR):
    """Spread leans need 2.5+ on the fitted base and on a 1.5 home edge. Totals need 3+.

    Callers pass the key-number-adjusted spread gaps. The bar itself stays 2.5.
    """
    spread = None
    total = None
    if spread_gap is not None and spread_gap_alt is not None:
        clears = abs(spread_gap) >= spread_bar and abs(spread_gap_alt) >= spread_bar
        if clears:
            spread = "home" if spread_gap > 0 else "away"
        else:
            spread = "pass"
    if total_gap is not None:
        if abs(total_gap) >= total_bar:
            total = "over" if total_gap > 0 else "under"
        else:
            total = "pass"
    return {"spread": spread, "total": total}


def raw_total(home_off, home_def, away_off, away_def, league_avg):
    return 2 * league_avg + home_off - away_def + away_off - home_def


def apply_confirmed_qb_swaps(teams, qvals, changes):
    """Move a team's overall by the stored quarterback values. Questionable tags do not move it."""
    notes = []
    for change in changes or []:
        team = change["team"]
        if team not in teams:
            raise OpsError(f"quarterback change for unknown team {team}")
        if not change.get("confirmed"):
            notes.append({
                "team": team,
                "applied": False,
                "reason": change.get("note") or "quarterback change is not confirmed",
            })
            continue
        current = teams[team]["starting_qb"]
        new = change["to"]
        stated_from = change.get("from")
        if stated_from and stated_from != current:
            raise OpsError(
                f"{team} ratings list {current}, but the change says the starter was {stated_from}"
            )
        if new == current:
            notes.append({"team": team, "applied": False, "reason": f"already rated at {current}"})
            continue
        if new not in qvals or current not in qvals:
            raise OpsError(f"no stored quarterback value for {current} or {new}")
        delta = qvals[new] - qvals[current]
        teams[team]["overall"] = teams[team]["overall"] + delta
        teams[team]["offense"] = teams[team]["offense"] + delta
        teams[team]["starting_qb"] = new
        notes.append({
            "team": team,
            "applied": True,
            "from": current if not stated_from else stated_from,
            "to": new,
            "delta": delta,
        })
    return notes


def _teams_by_abbr(ratings):
    out = {}
    for team in ratings["teams"]:
        out[team["abbr"]] = {
            "overall": float(team["overall"]),
            "offense": float(team["offense"]),
            "defense": float(team["defense"]),
            "starting_qb": team["starting_qb"],
            "backup_qb": team.get("backup_qb"),
            "qb_status": team.get("qb_status"),
            "qb_note": team.get("qb_note"),
            "rookie": team.get("rookie"),
            "first_start": team.get("first_start"),
        }
    return out


def _qb_cards(ratings):
    """Original team cards, including backup and note fields the number does not use."""
    return {team["abbr"]: dict(team) for team in ratings["teams"]}


def _games_from_document(document, seen_at):
    """Accept a stamped lines document or an ESPN scoreboard that was stamped by the caller."""
    if "events" in document and "games" not in document:
        if not seen_at:
            raise OpsError(
                "this file is a schedule snapshot and has no seen-at stamp; "
                "pass --seen-at for the moment these lines were read, or pass a stamped lines file"
            )
        games = []
        for event in document["events"]:
            comp = event["competitions"][0]
            home = next(t for t in comp["competitors"] if t["homeAway"] == "home")
            away = next(t for t in comp["competitors"] if t["homeAway"] == "away")
            odds = (comp.get("odds") or [{}])[0]
            games.append({
                "id": event["id"],
                "home": home["team"]["abbreviation"],
                "away": away["team"]["abbreviation"],
                "kickoff": event.get("date"),
                "neutral": bool(comp.get("neutralSite")),
                "market": odds.get("details"),
                "total": odds.get("overUnder"),
                "sit_home_pts": None,
            })
        return games, seen_at, "scoreboard"
    if not document.get("seen_at") and not seen_at:
        raise OpsError("lines file has no seen_at; refusing to treat it as the current line")
    stamp = seen_at or document["seen_at"]
    return document["games"], stamp, document.get("source") or "lines file"


def _attach_situational(games, data_dir, ratings):
    """Fill situational points from the season files when the lines did not bring one.

    Weather comes from the cache in that directory. Nothing is fetched and nothing is invented.
    """
    if not data_dir:
        return
    from nfl_advisor.situational import Situational

    engine = Situational(data_dir=data_dir, fetch_weather=False)
    rating_map = {team["abbr"]: team["overall"] for team in ratings["teams"]}
    starter_map = {team["abbr"]: team["starting_qb"] for team in ratings["teams"]}
    for game in games:
        if game.get("sit_home_pts") is not None:
            continue
        gid = str(game["id"])
        if gid not in engine.by_id:
            continue
        factors = engine.game_factors(gid, use_weather=True, ratings=rating_map, starters=starter_map)
        game["sit_home_pts"] = factors["home_pts"]
        game["situational_items"] = factors["items"]
        game["weather"] = factors["weather"]
        stored = engine.by_id[gid]
        if factors["weather"] is None and not engine.indoor(stored["venue"]):
            game["weather_missing"] = True


def build_board(ratings, lines_document, qvals=None, seen_at=None, qb_changes=None, caveats=None,
                spread_bar=SPREAD_BAR, total_bar=TOTAL_BAR, data_dir=None, week=None,
                date=None, tz_name=None, injury_doc=None):
    if "base_home" not in ratings or "totals_shade" not in ratings:
        raise OpsError("ratings file has no base_home or totals shade")
    base = float(ratings["base_home"])
    shade = ratings["totals_shade"]["pts"] if isinstance(ratings["totals_shade"], dict) else float(ratings["totals_shade"])
    shade = float(shade)
    league = float(ratings.get("league_avg_ppg"))
    cards = _qb_cards(ratings)
    teams = _teams_by_abbr(ratings)
    swap_notes = apply_confirmed_qb_swaps(teams, qvals or {}, qb_changes)
    if date:
        lines_document = filter_lines_document(lines_document, date, tz_name)
    games, stamp, source = _games_from_document(lines_document, seen_at)
    if date:
        games = filter_games_by_date(games, date, tz_name)
    _attach_situational(games, data_dir, ratings)
    active_starters = {abbr: row["starting_qb"] for abbr, row in teams.items()}
    rows = []
    for game in games:
        home, away = game["home"], game["away"]
        if home not in teams or away not in teams:
            raise OpsError(f"{game.get('id')} teams {away} at {home} are not in the ratings")
        qb_flags = game_qb_caveats(
            game, cards, active_starters=active_starters, swap_notes=swap_notes, injury_doc=injury_doc,
        )
        market = game.get("market")
        market_margin = parse_market(market, home) if market else None
        sit_raw = game.get("sit_home_pts")
        if sit_raw is None:
            rows.append(attach_qb_caveats({
                "id": game["id"],
                "game": f"{away} at {home}",
                "home": home,
                "away": away,
                "kickoff": game.get("kickoff"),
                "market": market,
                "market_total": game.get("total"),
                "lines_seen_at": stamp,
                "decision": {"spread": "pass", "total": "pass"},
                "missing": ["sit_home_pts"],
                "note": "no situational number was supplied for this run; no lean is written",
            }, qb_flags))
            continue
        implied, sit = implied_home_margin(
            teams[home]["overall"], teams[away]["overall"], base, float(sit_raw), bool(game.get("neutral"))
        )
        raw = raw_total(
            teams[home]["offense"], teams[home]["defense"],
            teams[away]["offense"], teams[away]["defense"], league,
        )
        shaded = raw - shade
        total_market = game.get("total")
        total_gap = None if total_market is None else shaded - float(total_market)
        spread_gap = None if market_margin is None else implied - market_margin
        alt = gap_at_home_edge(
            teams[home]["overall"], teams[away]["overall"], base, sit, market_margin,
            bool(game.get("neutral")), HOME_PRIOR,
        )
        implied_alt = implied_at_home_edge(implied, base, bool(game.get("neutral")), HOME_PRIOR)
        adjusted, key_note = adjust_spread_gap(spread_gap, market_margin, implied)
        adjusted_alt, key_note_alt = adjust_spread_gap(alt, market_margin, implied_alt)
        decision = lean_decision(
            adjusted, adjusted_alt if adjusted_alt is not None else adjusted, total_gap, spread_bar, total_bar
        )
        if spread_gap is None:
            decision["spread"] = "pass"
        row_week = game.get("week", week)
        rows.append({
            "id": str(game["id"]),
            "game": f"{away} at {home}",
            "home": home,
            "away": away,
            "week": None if row_week is None else int(row_week),
            "kickoff": game.get("kickoff"),
            "neutral": bool(game.get("neutral")),
            "market": market,
            "market_home_margin": market_margin,
            "market_total": None if total_market is None else float(total_market),
            "lines_seen_at": stamp,
            "lines_source": source,
            "base_home": base,
            "sit_home_pts": float(sit_raw),
            "sit_capped": sit,
            "implied_home_margin": round(implied, 2),
            "implied_home_margin_at_1_5": None if implied_alt is None else round(implied_alt, 2),
            "spread_gap": None if spread_gap is None else round(spread_gap, 2),
            "spread_gap_at_1_5": None if alt is None else round(alt, 2),
            "spread_gap_adjusted": None if adjusted is None else round(adjusted, 2),
            "spread_gap_at_1_5_adjusted": None if adjusted_alt is None else round(adjusted_alt, 2),
            "key_numbers": key_note,
            "key_numbers_at_1_5": key_note_alt,
            "raw_total": round(raw, 2),
            "implied_total_shaded": round(shaded, 2),
            "shade": shade,
            "total_gap": None if total_gap is None else round(total_gap, 2),
            "situational_items": game.get("situational_items"),
            "weather": game.get("weather"),
            "weather_missing": bool(game.get("weather_missing")),
            "decision": decision,
        })
        attach_qb_caveats(rows[-1], qb_flags)
    payload = {
        "lines_seen_at": stamp,
        "lines_source": source,
        "base_home": base,
        "shade": shade,
        "situational_cap": SITUATIONAL_CAP,
        "spread_bar": spread_bar,
        "total_bar": total_bar,
        "home_edge_check": HOME_PRIOR,
        "qb_adjustments": swap_notes,
        "caveats": list(caveats or []),
        "built_at": datetime.now(timezone.utc).isoformat(),
        "week": None if week is None else int(week),
        "games": rows,
    }
    if date:
        payload["game_date"] = str(date)
        payload["game_date_tz"] = tz_name or "America/New_York"
    return payload


def load_lines(path):
    with open(path) as f:
        return json.load(f)
