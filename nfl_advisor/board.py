"""Slate board for one week. Lines come from the file supplied for this run."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from nfl_advisor.errors import OpsError
from nfl_advisor.model import HOME_PRIOR, SITUATIONAL_CAP, cap_sit

SPREAD_BAR = 2.5
TOTAL_BAR = 3.0
LINE_RE = re.compile(r"^([A-Z]{2,3})\s*([+-])\s*(\d+(?:\.\d+)?)$")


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


def lean_decision(spread_gap, spread_gap_alt, total_gap, spread_bar=SPREAD_BAR, total_bar=TOTAL_BAR):
    """Spread leans need 2.5+ on the fitted base and on a 1.5 home edge. Totals need 3+."""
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
        }
    return out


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
                spread_bar=SPREAD_BAR, total_bar=TOTAL_BAR, data_dir=None, week=None):
    if "base_home" not in ratings or "totals_shade" not in ratings:
        raise OpsError("ratings file has no base_home or totals shade")
    base = float(ratings["base_home"])
    shade = ratings["totals_shade"]["pts"] if isinstance(ratings["totals_shade"], dict) else float(ratings["totals_shade"])
    shade = float(shade)
    league = float(ratings.get("league_avg_ppg"))
    teams = _teams_by_abbr(ratings)
    swap_notes = apply_confirmed_qb_swaps(teams, qvals or {}, qb_changes)
    games, stamp, source = _games_from_document(lines_document, seen_at)
    _attach_situational(games, data_dir, ratings)
    rows = []
    for game in games:
        home, away = game["home"], game["away"]
        if home not in teams or away not in teams:
            raise OpsError(f"{game.get('id')} teams {away} at {home} are not in the ratings")
        market = game.get("market")
        market_margin = parse_market(market, home) if market else None
        sit_raw = game.get("sit_home_pts")
        if sit_raw is None:
            rows.append({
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
            })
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
        decision = lean_decision(spread_gap, alt if alt is not None else spread_gap, total_gap, spread_bar, total_bar)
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
            "spread_gap": None if spread_gap is None else round(spread_gap, 2),
            "spread_gap_at_1_5": None if alt is None else round(alt, 2),
            "raw_total": round(raw, 2),
            "implied_total_shaded": round(shaded, 2),
            "shade": shade,
            "total_gap": None if total_gap is None else round(total_gap, 2),
            "situational_items": game.get("situational_items"),
            "weather": game.get("weather"),
            "weather_missing": bool(game.get("weather_missing")),
            "decision": decision,
        })
    return {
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


def load_lines(path):
    with open(path) as f:
        return json.load(f)
