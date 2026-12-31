"""Compare board numbers to Kalshi and Polymarket prices.

Informational only. The lean bar and the board decision are not changed.
Exchange fees are ignored.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nfl_advisor.errors import OpsError
from nfl_advisor.exchange_markets import fetch_game_markets, parse_kickoff
from nfl_advisor.fair_prob import (
    DEFAULT_MARGIN_SD,
    DEFAULT_TOTAL_SD,
    fair_home_exceeds,
    fair_home_win,
    fair_over,
)
from nfl_advisor.http_client import Client

DEFAULT_TZ = "America/New_York"
FEES_NOTE = (
    "Exchange fees are ignored. Edge is our fair probability minus the buy price, "
    "in percentage points. This comparison does not change the lean bar or the board decision."
)
PROBABILITY_NOTE = (
    "Fair P(home by > k) = market P(home by > k + (market_margin - our_margin)), "
    "interpolated on the exchange ladder. Totals use the same shift on the over ladder. "
    "A query past the last rung is extrapolated from the end slope and clamped. "
    "A labeled normal fallback is used only when the ladder has fewer than three rungs."
)


def parse_game_date(value):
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


def game_on_date(game, game_date, tz_name=None):
    wanted = parse_game_date(game_date) if not isinstance(game_date, date) else game_date
    if wanted is None:
        return True
    kick = parse_kickoff(game.get("kickoff") if isinstance(game, dict) else None)
    if kick is None:
        label = None
        if isinstance(game, dict):
            label = game.get("game") or game.get("id")
        raise OpsError(f"{label or 'a game'} has no kickoff, so --date cannot place it on a game day")
    return kick.astimezone(resolve_tz(tz_name)).date() == wanted


def filter_games_by_date(games, game_date, tz_name=None):
    wanted = parse_game_date(game_date) if not isinstance(game_date, date) else game_date
    if wanted is None:
        return list(games or [])
    resolve_tz(tz_name)
    return [game for game in (games or []) if game_on_date(game, wanted, tz_name)]


def _pp(fair, buy):
    if fair is None or buy is None:
        return None
    return round((float(fair) - float(buy)) * 100.0, 2)


def _side_row(label, team, buy, mid, last, bid, ask, fair_info, volume=None, liquidity=None,
              open_interest=None, ticker=None, source_url=None):
    fair = None if not fair_info else fair_info.get("fair")
    row = {
        "label": label,
        "team": team,
        "buy": buy,
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "last": last,
        "fair": fair,
        "edge_pp": _pp(fair, buy),
        "method": None if not fair_info else fair_info.get("method"),
        "volume": volume,
        "liquidity": liquidity,
        "open_interest": open_interest,
        "ticker": ticker,
        "source_url": source_url,
    }
    if fair_info:
        for key in ("shift", "market_threshold", "extrapolated", "ladder_rungs",
                    "fallback", "normal_sd", "note", "moneyline_source"):
            if key in fair_info:
                row[key] = fair_info[key]
    return row


def _nearest_lines(lines, target):
    values = sorted({float(line) for line in lines})
    if not values or target is None:
        return []
    best = min(abs(line - float(target)) for line in values)
    return [line for line in values if abs(abs(line - float(target)) - best) < 1e-9]


def _spread_rungs_for_market(venue, market_home_margin):
    if market_home_margin is None:
        return []
    favorite_is_home = float(market_home_margin) >= 0
    target = abs(float(market_home_margin))
    # Sportsbook 11 is nearest the 10.5 "wins by over" rung.
    over_target = target - 0.5 if abs(target - round(target)) < 1e-9 else target
    favorite_rows = []
    for row in venue.get("spread_ladder") or []:
        threshold = row.get("home_threshold")
        if threshold is None:
            continue
        if favorite_is_home and float(threshold) > 0:
            favorite_rows.append(row)
        if (not favorite_is_home) and float(threshold) < 0:
            favorite_rows.append(row)
    lines = [abs(float(row.get("line"))) for row in favorite_rows]
    nearest = set(_nearest_lines(lines, over_target if target else 0.5))
    return [row for row in favorite_rows if abs(float(row.get("line"))) in nearest]


def _total_rungs_for_market(venue, market_total):
    lines = [row["line"] for row in venue.get("total_ladder") or [] if row.get("line") is not None]
    nearest = set(_nearest_lines(lines, market_total))
    return [row for row in venue.get("total_ladder") or [] if row.get("line") in nearest]


def _complement_fair(fair_info):
    if not fair_info or fair_info.get("fair") is None:
        return None
    flipped = dict(fair_info)
    flipped["fair"] = round(1.0 - float(fair_info["fair"]), 4)
    return flipped


def compare_venue(game, venue, margin_sd=DEFAULT_MARGIN_SD, total_sd=DEFAULT_TOTAL_SD):
    home, away = game["home"], game["away"]
    our_margin = game.get("implied_home_margin")
    market_margin = game.get("market_home_margin")
    our_total = game.get("implied_total_shaded")
    market_total = game.get("market_total")
    survival = venue.get("home_survival") or []
    total_survival = venue.get("total_survival") or []
    ml_home = (venue.get("moneyline") or {}).get("home") or {}
    ml_away = (venue.get("moneyline") or {}).get("away") or {}
    home_win = fair_home_win(
        survival, ml_home.get("mid"), market_margin, our_margin, margin_sd=margin_sd
    )
    away_win = _complement_fair(home_win)
    moneyline = {
        "home": _side_row(
            f"{home} wins", home, ml_home.get("ask"), ml_home.get("mid"), ml_home.get("last"),
            ml_home.get("bid"), ml_home.get("ask"), home_win,
            volume=ml_home.get("volume"), liquidity=ml_home.get("liquidity"),
            open_interest=ml_home.get("open_interest"), ticker=ml_home.get("ticker") or ml_home.get("slug"),
            source_url=ml_home.get("source_url"),
        ) if ml_home else None,
        "away": _side_row(
            f"{away} wins", away, ml_away.get("ask"), ml_away.get("mid"), ml_away.get("last"),
            ml_away.get("bid"), ml_away.get("ask"), away_win,
            volume=ml_away.get("volume"), liquidity=ml_away.get("liquidity"),
            open_interest=ml_away.get("open_interest"), ticker=ml_away.get("ticker") or ml_away.get("slug"),
            source_url=ml_away.get("source_url"),
        ) if ml_away else None,
    }
    spreads = []
    for row in _spread_rungs_for_market(venue, market_margin):
        threshold = float(row.get("home_threshold"))
        # Home favorite laying `line`: yes = home by over line. Dog buy is No = 1 - yes bid.
        if threshold > 0:
            favorite_fair = fair_home_exceeds(
                survival, threshold, market_margin, our_margin, margin_sd=margin_sd
            )
            dog_fair = _complement_fair(favorite_fair)
            spreads.append({
                "line": row.get("line"),
                "home_threshold": threshold,
                "favorite": home,
                "dog": away,
                "favorite_side": _side_row(
                    f"{home} by over {row.get('line')}", home, row.get("ask"), row.get("mid"),
                    row.get("last"), row.get("bid"), row.get("ask"), favorite_fair,
                    volume=row.get("volume"), liquidity=row.get("liquidity"),
                    open_interest=row.get("open_interest"),
                    ticker=row.get("ticker") or row.get("slug"), source_url=row.get("source_url"),
                ),
                "dog_side": _side_row(
                    f"{away} +{row.get('line')}", away, row.get("no_buy") if row.get("no_buy") is not None
                    else (None if row.get("bid") is None else round(1.0 - row.get("bid"), 4)),
                    None if row.get("mid") is None else round(1.0 - row.get("mid"), 4),
                    None if row.get("last") is None else round(1.0 - row.get("last"), 4),
                    None if row.get("ask") is None else round(1.0 - row.get("ask"), 4),
                    None if row.get("bid") is None else round(1.0 - row.get("bid"), 4),
                    dog_fair,
                    volume=row.get("volume"), liquidity=row.get("liquidity"),
                    open_interest=row.get("open_interest"),
                    ticker=row.get("ticker") or row.get("slug"), source_url=row.get("source_url"),
                ),
            })
        else:
            dog_line = abs(threshold)
            favorite_fair = fair_home_exceeds(
                survival, threshold, market_margin, our_margin, margin_sd=margin_sd
            )
            # threshold negative: P(home > -line) = P(away does not cover -line)
            # favorite is away: P(away by > line) = 1 - P(home > -line)
            away_cover = _complement_fair(favorite_fair)
            spreads.append({
                "line": row.get("line"),
                "home_threshold": threshold,
                "favorite": away,
                "dog": home,
                "favorite_side": _side_row(
                    f"{away} by over {dog_line}", away, row.get("ask"), row.get("mid"),
                    row.get("last"), row.get("bid"), row.get("ask"), away_cover,
                    volume=row.get("volume"), liquidity=row.get("liquidity"),
                    open_interest=row.get("open_interest"),
                    ticker=row.get("ticker") or row.get("slug"), source_url=row.get("source_url"),
                ),
                "dog_side": _side_row(
                    f"{home} +{dog_line}", home,
                    row.get("no_buy") if row.get("no_buy") is not None
                    else (None if row.get("bid") is None else round(1.0 - row.get("bid"), 4)),
                    None if row.get("mid") is None else round(1.0 - row.get("mid"), 4),
                    None if row.get("last") is None else round(1.0 - row.get("last"), 4),
                    None if row.get("ask") is None else round(1.0 - row.get("ask"), 4),
                    None if row.get("bid") is None else round(1.0 - row.get("bid"), 4),
                    favorite_fair,
                    volume=row.get("volume"), liquidity=row.get("liquidity"),
                    open_interest=row.get("open_interest"),
                    ticker=row.get("ticker") or row.get("slug"), source_url=row.get("source_url"),
                ),
            })
    totals = []
    for row in _total_rungs_for_market(venue, market_total):
        over_fair = fair_over(
            total_survival, row.get("line"), market_total, our_total, total_sd=total_sd
        )
        under_fair = _complement_fair(over_fair)
        no_buy = row.get("no_buy")
        if no_buy is None and row.get("bid") is not None:
            no_buy = round(1.0 - row.get("bid"), 4)
        totals.append({
            "line": row.get("line"),
            "over": _side_row(
                f"Over {row.get('line')}", None, row.get("ask"), row.get("mid"), row.get("last"),
                row.get("bid"), row.get("ask"), over_fair,
                volume=row.get("volume"), liquidity=row.get("liquidity"),
                open_interest=row.get("open_interest"),
                ticker=row.get("ticker") or row.get("slug"), source_url=row.get("source_url"),
            ),
            "under": _side_row(
                f"Under {row.get('line')}", None, no_buy,
                None if row.get("mid") is None else round(1.0 - row.get("mid"), 4),
                None if row.get("last") is None else round(1.0 - row.get("last"), 4),
                None if row.get("ask") is None else round(1.0 - row.get("ask"), 4),
                no_buy,
                under_fair,
                volume=row.get("volume"), liquidity=row.get("liquidity"),
                open_interest=row.get("open_interest"),
                ticker=row.get("ticker") or row.get("slug"), source_url=row.get("source_url"),
            ),
        })
    return {
        "venue": venue.get("venue"),
        "matched": bool(venue.get("matched")),
        "event_ids": venue.get("event_ids"),
        "source_urls": venue.get("source_urls"),
        "fetched_at": venue.get("fetched_at"),
        "missing": venue.get("missing") or [],
        "moneyline": moneyline,
        "spread": spreads,
        "total": totals,
        "ladder": {
            "spread_rungs": len(venue.get("spread_ladder") or []),
            "total_rungs": len(venue.get("total_ladder") or []),
        },
    }


def compare_game(game, fetched, margin_sd=DEFAULT_MARGIN_SD, total_sd=DEFAULT_TOTAL_SD):
    return {
        "id": game.get("id"),
        "game": game.get("game"),
        "home": game.get("home"),
        "away": game.get("away"),
        "kickoff": game.get("kickoff"),
        "market_home_margin": game.get("market_home_margin"),
        "market_total": game.get("market_total"),
        "implied_home_margin": game.get("implied_home_margin"),
        "implied_total_shaded": game.get("implied_total_shaded"),
        "spread_gap": game.get("spread_gap"),
        "total_gap": game.get("total_gap"),
        "decision": game.get("decision"),
        "venues": {
            "kalshi": compare_venue(game, fetched["kalshi"], margin_sd, total_sd),
            "polymarket": compare_venue(game, fetched["polymarket"], margin_sd, total_sd),
        },
    }


def build_markets(board, client=None, date=None, tz_name=None, fetched_at=None,
                  margin_sd=DEFAULT_MARGIN_SD, total_sd=DEFAULT_TOTAL_SD):
    games = board.get("games") if isinstance(board, dict) else board
    if not isinstance(games, list):
        raise OpsError("board JSON has no games list")
    selected = filter_games_by_date(games, date, tz_name)
    stamp = fetched_at or datetime.now(timezone.utc).isoformat()
    http = client or Client(timeout=20, attempts=3, polite_delay=0.2)
    rows = []
    unmatched = []
    for game in selected:
        fetched = fetch_game_markets(http, game, stamp)
        row = compare_game(game, fetched, margin_sd=margin_sd, total_sd=total_sd)
        rows.append(row)
        for venue_name, venue in row["venues"].items():
            if not venue.get("matched"):
                unmatched.append({
                    "id": game.get("id"),
                    "game": game.get("game"),
                    "venue": venue_name,
                    "missing": venue.get("missing"),
                })
    payload = {
        "fetched_at": stamp,
        "fees_ignored": True,
        "fees_note": FEES_NOTE,
        "probability_method": PROBABILITY_NOTE,
        "margin_sd": float(margin_sd),
        "total_sd": float(total_sd),
        "read_only": True,
        "games": rows,
        "unmatched": unmatched,
    }
    if date:
        payload["game_date"] = str(parse_game_date(date))
        payload["game_date_tz"] = tz_name or DEFAULT_TZ
    return payload


def _fmt_price(value):
    if value is None:
        return "  n/a"
    return f"{float(value):5.2f}"


def _fmt_edge(value):
    if value is None:
        return "   n/a"
    return f"{float(value):+6.1f}"


def format_table(payload):
    lines = [
        "Exchange comparison (read-only). Fees ignored. Edge = fair - buy, in percentage points.",
        payload.get("probability_method") or PROBABILITY_NOTE,
        "",
    ]
    for game in payload.get("games") or []:
        lines.append(
            f"{game.get('game')}  implied home {game.get('implied_home_margin')}  "
            f"market home {game.get('market_home_margin')}  "
            f"shaded total {game.get('implied_total_shaded')} vs {game.get('market_total')}"
        )
        for venue_name in ("kalshi", "polymarket"):
            venue = (game.get("venues") or {}).get(venue_name) or {}
            if not venue.get("matched"):
                reason = "; ".join(
                    str(item.get("reason") or item.get("what")) for item in (venue.get("missing") or [])
                ) or "unmatched"
                lines.append(f"  {venue_name}: unmatched ({reason})")
                continue
            ml = venue.get("moneyline") or {}
            for side in ("away", "home"):
                row = ml.get(side)
                if not row:
                    lines.append(f"  {venue_name} ML {side}: missing")
                    continue
                lines.append(
                    f"  {venue_name} ML {row['label']:<16} buy {_fmt_price(row.get('buy'))}  "
                    f"mid {_fmt_price(row.get('mid'))}  fair {_fmt_price(row.get('fair'))}  "
                    f"edge {_fmt_edge(row.get('edge_pp'))}pp  {row.get('method') or ''}"
                )
            for spread in venue.get("spread") or []:
                for key in ("dog_side", "favorite_side"):
                    row = spread.get(key) or {}
                    lines.append(
                        f"  {venue_name} SP {row.get('label', ''):<16} buy {_fmt_price(row.get('buy'))}  "
                        f"mid {_fmt_price(row.get('mid'))}  fair {_fmt_price(row.get('fair'))}  "
                        f"edge {_fmt_edge(row.get('edge_pp'))}pp  {row.get('method') or ''}"
                    )
            for total in venue.get("total") or []:
                for key in ("over", "under"):
                    row = total.get(key) or {}
                    lines.append(
                        f"  {venue_name} TT {row.get('label', ''):<16} buy {_fmt_price(row.get('buy'))}  "
                        f"mid {_fmt_price(row.get('mid'))}  fair {_fmt_price(row.get('fair'))}  "
                        f"edge {_fmt_edge(row.get('edge_pp'))}pp  {row.get('method') or ''}"
                    )
        lines.append("")
    if payload.get("unmatched"):
        lines.append(f"Unmatched markets: {len(payload['unmatched'])}")
    lines.append(payload.get("fees_note") or FEES_NOTE)
    return "\n".join(lines) + "\n"
