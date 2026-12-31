"""Read-only Kalshi and Polymarket NFL game markets.

Public GET only. No order, portfolio, or authenticated endpoints, and no
credentials. A missing or unmatched market is reported and never invented.

Kalshi event tickers use the US Eastern game date:
KXNFLGAME-26DEC31BALCIN. Verified on 2026-12-31: that ticker returns
BAL at CIN, and KXNFLGAME-27JAN01BALCIN returns no markets.

Polymarket event slugs use the UTC date of the event endDate. That is the
UTC kickoff date when the game ends the same UTC day, and the next UTC
date when an afternoon kickoff finishes after midnight UTC. BAL at CIN
(kickoff 2027-01-01T01:15Z) is nfl-bal-cin-2027-01-01. WSH at JAX
(kickoff 2027-01-02T21:30Z) is nfl-was-jax-2027-01-03.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from nfl_advisor.errors import OpsError
from nfl_advisor.http_client import Client

KALSHI_BASE = "https://api.elections.kalshi.com/trade-api/v2/markets"
POLY_GAMMA = "https://gamma-api.polymarket.com/events"
POLY_CLOB_BOOK = "https://clob.polymarket.com/book"
KALSHI_UA = "nfl-advisor/0.1 (weekly NFL ratings; public market data)"
EASTERN = ZoneInfo("America/New_York")

# ESPN abbreviations that the exchanges spell differently.
KALSHI_ABBR = {"WSH": "WAS", "JAX": "JAC"}
POLY_ABBR = {"WSH": "was", "LAR": "la", "JAX": "jax"}

TEAM_WORDS = {
    "SEA": ("Seattle", "Seahawks"),
    "NE": ("New England", "Patriots"),
    "LAR": ("Los Angeles R", "Rams"),
    "SF": ("San Francisco", "49ers"),
    "CIN": ("Cincinnati", "Bengals"),
    "TB": ("Tampa Bay", "Buccaneers"),
    "DET": ("Detroit", "Lions"),
    "NO": ("New Orleans", "Saints"),
    "TEN": ("Tennessee", "Titans"),
    "NYJ": ("New York J", "Jets"),
    "IND": ("Indianapolis", "Colts"),
    "BAL": ("Baltimore", "Ravens"),
    "PIT": ("Pittsburgh", "Steelers"),
    "ATL": ("Atlanta", "Falcons"),
    "CAR": ("Carolina", "Panthers"),
    "CHI": ("Chicago", "Bears"),
    "JAX": ("Jacksonville", "Jaguars"),
    "CLE": ("Cleveland", "Browns"),
    "HOU": ("Houston", "Texans"),
    "BUF": ("Buffalo", "Bills"),
    "LV": ("Las Vegas", "Raiders"),
    "MIA": ("Miami", "Dolphins"),
    "MIN": ("Minnesota", "Vikings"),
    "GB": ("Green Bay", "Packers"),
    "PHI": ("Philadelphia", "Eagles"),
    "WSH": ("Washington", "Commanders"),
    "LAC": ("Los Angeles C", "Chargers"),
    "ARI": ("Arizona", "Cardinals"),
    "NYG": ("New York G", "Giants"),
    "DAL": ("Dallas", "Cowboys"),
    "KC": ("Kansas City", "Chiefs"),
    "DEN": ("Denver", "Broncos"),
}

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

SPREAD_TITLE = re.compile(
    r"^(?P<team>.+?) wins by over (?P<line>\d+(?:\.\d+)?) points$", re.I
)
TOTAL_TITLE = re.compile(r"^Over (?P<line>\d+(?:\.\d+)?) points$", re.I)


def parse_kickoff(value):
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def kalshi_abbr(espn):
    return KALSHI_ABBR.get(espn, espn)


def poly_abbr(espn):
    return POLY_ABBR.get(espn, espn.lower())


def eastern_game_date(kickoff):
    moment = parse_kickoff(kickoff)
    if moment is None:
        return None
    return moment.astimezone(EASTERN).date()


def kalshi_date_token(game_date):
    return f"{game_date.year % 100:02d}{MONTHS[game_date.month - 1]}{game_date.day:02d}"


def kalshi_event_ticker(series, game_date, away, home):
    return f"{series}-{kalshi_date_token(game_date)}{kalshi_abbr(away)}{kalshi_abbr(home)}"


def kalshi_markets_url(series, event_ticker, cursor=None):
    query = {"series_ticker": series, "event_ticker": event_ticker, "limit": 200}
    if cursor:
        query["cursor"] = cursor
    return f"{KALSHI_BASE}?{urlencode(query)}"


def polymarket_slug(away, home, day):
    return f"nfl-{poly_abbr(away)}-{poly_abbr(home)}-{day.isoformat()}"


def polymarket_event_url(slug):
    return f"{POLY_GAMMA}?{urlencode({'slug': slug})}"


def polymarket_date_candidates(kickoff):
    """UTC kickoff date, next UTC date, then the Eastern date, unique, in that order."""
    moment = parse_kickoff(kickoff)
    if moment is None:
        return []
    utc_day = moment.astimezone(timezone.utc).date()
    eastern_day = moment.astimezone(EASTERN).date()
    ordered = [utc_day, utc_day + timedelta(days=1), eastern_day]
    seen = []
    for day in ordered:
        if day not in seen:
            seen.append(day)
    return seen


def _float(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _mid(bid, ask, last):
    if bid is not None and ask is not None:
        return round((float(bid) + float(ask)) / 2.0, 4)
    if last is not None:
        return round(float(last), 4)
    if bid is not None:
        return round(float(bid), 4)
    if ask is not None:
        return round(float(ask), 4)
    return None


def _headers():
    return {"User-Agent": KALSHI_UA, "Accept": "application/json"}


def _get_json(client, url, fetched_at, missing, label):
    """GET JSON. A failure is recorded on `missing` and returns None."""
    last_error = None
    for attempt in range(max(1, client.attempts)):
        try:
            response = client.get(url, _headers())
        except OpsError as exc:
            last_error = str(exc)
            break
        if response.status == 429:
            last_error = f"{label} returned 429"
            client.sleep(0.6 * (attempt + 1))
            continue
        if response.status >= 400:
            last_error = f"{label} returned {response.status}"
            break
        try:
            payload = json.loads(response.body)
        except json.JSONDecodeError:
            last_error = f"{label} was not JSON"
            break
        if isinstance(payload, dict) and payload.get("error"):
            last_error = f"{label} error {payload.get('error')}"
            break
        return payload, response.url
    missing.append({
        "what": label,
        "url": url,
        "reason": last_error or f"{label} failed",
        "fetched_at": fetched_at,
    })
    return None, url


def _team_from_text(text, home, away):
    blob = str(text or "").lower()
    for abbr in (home, away):
        words = TEAM_WORDS.get(abbr) or ()
        tokens = [abbr.lower(), *(word.lower() for word in words)]
        if any(token and token in blob for token in tokens):
            return abbr
    return None


def _quote_from_kalshi(market, fetched_at, url):
    bid = _float(market.get("yes_bid_dollars"))
    ask = _float(market.get("yes_ask_dollars"))
    last = _float(market.get("last_price_dollars"))
    return {
        "ticker": market.get("ticker"),
        "yes_sub_title": market.get("yes_sub_title"),
        "bid": bid,
        "ask": ask,
        "mid": _mid(bid, ask, last),
        "last": last,
        "volume": _float(market.get("volume_fp")),
        "open_interest": _float(market.get("open_interest_fp")),
        "no_buy": None if bid is None else round(1.0 - float(bid), 4),
        "fetched_at": fetched_at,
        "source_url": url,
        "venue": "kalshi",
    }


def fetch_kalshi_event_markets(client, series, event_ticker, fetched_at, missing):
    markets = []
    cursor = None
    source_url = kalshi_markets_url(series, event_ticker)
    while True:
        url = kalshi_markets_url(series, event_ticker, cursor)
        payload, source_url = _get_json(client, url, fetched_at, missing, event_ticker)
        if payload is None:
            return [], source_url
        markets.extend(payload.get("markets") or [])
        cursor = payload.get("cursor") or None
        if not cursor:
            break
    return markets, source_url


def parse_kalshi_game(game, moneyline, spreads, totals, urls, fetched_at):
    home, away = game["home"], game["away"]
    parsed = {
        "venue": "kalshi",
        "matched": False,
        "event_ids": {},
        "source_urls": urls,
        "moneyline": {},
        "spread_ladder": [],
        "total_ladder": [],
        "home_survival": [],
        "total_survival": [],
        "fetched_at": fetched_at,
        "missing": [],
    }
    for market in moneyline:
        quote = _quote_from_kalshi(market, fetched_at, urls.get("moneyline"))
        team = _team_from_text(market.get("yes_sub_title") or market.get("ticker"), home, away)
        if team is None:
            ticker = str(market.get("ticker") or "")
            if ticker.endswith("-" + kalshi_abbr(home)):
                team = home
            elif ticker.endswith("-" + kalshi_abbr(away)):
                team = away
        if team is None:
            parsed["missing"].append({"what": "kalshi moneyline team", "ticker": market.get("ticker")})
            continue
        side = "home" if team == home else "away"
        quote["team"] = team
        quote["side"] = side
        parsed["moneyline"][side] = quote
    for market in spreads:
        quote = _quote_from_kalshi(market, fetched_at, urls.get("spread"))
        title = market.get("yes_sub_title") or ""
        match = SPREAD_TITLE.match(title.strip())
        team = None
        line = None
        if match:
            team = _team_from_text(match.group("team"), home, away)
            line = float(match.group("line"))
        if team is None or line is None:
            parsed["missing"].append({"what": "kalshi spread parse", "ticker": market.get("ticker"), "title": title})
            continue
        quote["team"] = team
        quote["line"] = line
        quote["home_threshold"] = line if team == home else -line
        parsed["spread_ladder"].append(quote)
        if quote["mid"] is None:
            continue
        if team == home:
            parsed["home_survival"].append((line, quote["mid"]))
        else:
            parsed["home_survival"].append((-line, round(1.0 - quote["mid"], 4)))
    for market in totals:
        quote = _quote_from_kalshi(market, fetched_at, urls.get("total"))
        title = market.get("yes_sub_title") or ""
        match = TOTAL_TITLE.match(title.strip())
        if not match:
            parsed["missing"].append({"what": "kalshi total parse", "ticker": market.get("ticker"), "title": title})
            continue
        line = float(match.group("line"))
        quote["line"] = line
        parsed["total_ladder"].append(quote)
        if quote["mid"] is not None:
            parsed["total_survival"].append((line, quote["mid"]))
    parsed["spread_ladder"].sort(key=lambda row: (row["team"], row["line"]))
    parsed["total_ladder"].sort(key=lambda row: row["line"])
    parsed["matched"] = bool(parsed["moneyline"] or parsed["spread_ladder"] or parsed["total_ladder"])
    if not parsed["matched"]:
        parsed["missing"].append({"what": "kalshi event", "reason": "no markets returned"})
    return parsed


def fetch_kalshi_game(client, game, fetched_at):
    missing = []
    kickoff = game.get("kickoff")
    eastern = eastern_game_date(kickoff)
    if eastern is None:
        return {
            "venue": "kalshi",
            "matched": False,
            "missing": [{"what": "kalshi match", "reason": "game has no kickoff"}],
            "fetched_at": fetched_at,
            "source_urls": {},
            "moneyline": {},
            "spread_ladder": [],
            "total_ladder": [],
            "home_survival": [],
            "total_survival": [],
        }
    home, away = game["home"], game["away"]
    date_candidates = [eastern]
    utc_day = parse_kickoff(kickoff).astimezone(timezone.utc).date()
    if utc_day != eastern:
        date_candidates.append(utc_day)
    last_parsed = None
    for day in date_candidates:
        urls = {}
        raw = {}
        empty = True
        for key, series in (("moneyline", "KXNFLGAME"), ("spread", "KXNFLSPREAD"), ("total", "KXNFLTOTAL")):
            ticker = kalshi_event_ticker(series, day, away, home)
            markets, url = fetch_kalshi_event_markets(client, series, ticker, fetched_at, missing)
            urls[key] = url
            raw[key] = markets
            if markets:
                empty = False
            client.pause()
        parsed = parse_kalshi_game(game, raw["moneyline"], raw["spread"], raw["total"], urls, fetched_at)
        parsed["event_ids"] = {
            "moneyline": kalshi_event_ticker("KXNFLGAME", day, away, home),
            "spread": kalshi_event_ticker("KXNFLSPREAD", day, away, home),
            "total": kalshi_event_ticker("KXNFLTOTAL", day, away, home),
            "date_token_source": "eastern" if day == eastern else "utc_fallback",
        }
        parsed["missing"] = missing + parsed["missing"]
        last_parsed = parsed
        if not empty:
            return parsed
    return last_parsed


def _parse_json_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _poly_quote(market, fetched_at, url, outcome_index, outcome_name):
    prices = [_float(item) for item in _parse_json_list(market.get("outcomePrices"))]
    bid = _float(market.get("bestBid"))
    ask = _float(market.get("bestAsk"))
    last = _float(market.get("lastTradePrice"))
    # Gamma bestBid/bestAsk are for the first outcome. The second outcome
    # is the complement: bid_2 = 1 - ask_1, ask_2 = 1 - bid_1.
    if outcome_index == 1:
        bid, ask = (None if ask is None else round(1.0 - ask, 4),
                    None if bid is None else round(1.0 - bid, 4))
        if last is not None:
            last = round(1.0 - last, 4)
    price = prices[outcome_index] if outcome_index < len(prices) else None
    mid = _mid(bid, ask, last if last is not None else price)
    tokens = _parse_json_list(market.get("clobTokenIds"))
    return {
        "slug": market.get("slug"),
        "question": market.get("question"),
        "outcome": outcome_name,
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "last": last if last is not None else price,
        "outcome_price": price,
        "volume": _float(market.get("volume")),
        "liquidity": _float(market.get("liquidity")),
        "token_id": tokens[outcome_index] if outcome_index < len(tokens) else None,
        "no_buy": None if bid is None else round(1.0 - float(bid), 4),
        "fetched_at": fetched_at,
        "source_url": url,
        "venue": "polymarket",
    }


def _maybe_clob(client, quote, fetched_at, missing):
    """Fill bid/ask from the public CLOB book when gamma omitted them."""
    if quote.get("token_id") is None:
        return quote
    if quote.get("bid") is not None and quote.get("ask") is not None:
        return quote
    url = f"{POLY_CLOB_BOOK}?token_id={quote['token_id']}"
    payload, source = _get_json(client, url, fetched_at, missing, f"clob {quote.get('slug')}")
    if not isinstance(payload, dict):
        return quote
    bids = payload.get("bids") or []
    asks = payload.get("asks") or []
    if bids:
        quote["bid"] = _float(bids[-1].get("price") if isinstance(bids[-1], dict) else bids[-1])
    if asks:
        quote["ask"] = _float(asks[-1].get("price") if isinstance(asks[-1], dict) else asks[-1])
    quote["mid"] = _mid(quote.get("bid"), quote.get("ask"), quote.get("last"))
    quote["clob_url"] = source
    return quote


def parse_polymarket_event(game, event, url, fetched_at, client=None, missing=None):
    home, away = game["home"], game["away"]
    missing = missing if missing is not None else []
    parsed = {
        "venue": "polymarket",
        "matched": True,
        "event_ids": {"slug": event.get("slug"), "eventDate": event.get("eventDate"), "endDate": event.get("endDate")},
        "source_urls": {"event": url},
        "moneyline": {},
        "spread_ladder": [],
        "total_ladder": [],
        "home_survival": [],
        "total_survival": [],
        "fetched_at": fetched_at,
        "missing": missing,
    }
    for market in event.get("markets") or []:
        kind = market.get("sportsMarketType")
        outcomes = _parse_json_list(market.get("outcomes"))
        if kind == "moneyline" and len(outcomes) >= 2:
            for index, name in enumerate(outcomes[:2]):
                team = _team_from_text(name, home, away)
                if team is None:
                    continue
                quote = _poly_quote(market, fetched_at, url, index, name)
                if client is not None:
                    quote = _maybe_clob(client, quote, fetched_at, missing)
                side = "home" if team == home else "away"
                quote["team"] = team
                quote["side"] = side
                parsed["moneyline"][side] = quote
        elif kind == "spreads":
            line = _float(market.get("line"))
            if line is None or len(outcomes) < 2:
                parsed["missing"].append({"what": "polymarket spread parse", "slug": market.get("slug")})
                continue
            favorite = _team_from_text(outcomes[0], home, away)
            if favorite is None:
                parsed["missing"].append({"what": "polymarket spread team", "slug": market.get("slug")})
                continue
            # line is negative when the named favorite lays points, e.g. Bengals -10.5
            magnitude = abs(line)
            quote = _poly_quote(market, fetched_at, url, 0, outcomes[0])
            if client is not None:
                quote = _maybe_clob(client, quote, fetched_at, missing)
            quote["team"] = favorite
            quote["line"] = magnitude
            quote["signed_line"] = line
            quote["home_threshold"] = magnitude if favorite == home else -magnitude
            parsed["spread_ladder"].append(quote)
            if quote["mid"] is None:
                continue
            if favorite == home:
                parsed["home_survival"].append((magnitude, quote["mid"]))
            else:
                parsed["home_survival"].append((-magnitude, round(1.0 - quote["mid"], 4)))
        elif kind == "totals":
            line = _float(market.get("line"))
            if line is None:
                parsed["missing"].append({"what": "polymarket total parse", "slug": market.get("slug")})
                continue
            quote = _poly_quote(market, fetched_at, url, 0, outcomes[0] if outcomes else "Over")
            if client is not None:
                quote = _maybe_clob(client, quote, fetched_at, missing)
            quote["line"] = line
            parsed["total_ladder"].append(quote)
            if quote["mid"] is not None:
                parsed["total_survival"].append((line, quote["mid"]))
    parsed["spread_ladder"].sort(key=lambda row: (row["team"], row["line"]))
    parsed["total_ladder"].sort(key=lambda row: row["line"])
    if not (parsed["moneyline"] or parsed["spread_ladder"] or parsed["total_ladder"]):
        parsed["matched"] = False
        parsed["missing"].append({"what": "polymarket event", "reason": "event had no full-game markets"})
    return parsed


def fetch_polymarket_game(client, game, fetched_at):
    missing = []
    kickoff = game.get("kickoff")
    if parse_kickoff(kickoff) is None:
        return {
            "venue": "polymarket",
            "matched": False,
            "missing": [{"what": "polymarket match", "reason": "game has no kickoff"}],
            "fetched_at": fetched_at,
            "source_urls": {},
            "moneyline": {},
            "spread_ladder": [],
            "total_ladder": [],
            "home_survival": [],
            "total_survival": [],
        }
    home, away = game["home"], game["away"]
    tried = []
    for day in polymarket_date_candidates(kickoff):
        slug = polymarket_slug(away, home, day)
        url = polymarket_event_url(slug)
        tried.append(url)
        payload, source = _get_json(client, url, fetched_at, missing, slug)
        client.pause()
        if not payload:
            continue
        event = payload[0] if isinstance(payload, list) and payload else None
        if not isinstance(event, dict):
            continue
        parsed = parse_polymarket_event(game, event, source, fetched_at, client=client, missing=missing)
        parsed["tried_urls"] = tried
        return parsed
    return {
        "venue": "polymarket",
        "matched": False,
        "missing": missing + [{"what": "polymarket event", "reason": "no slug matched", "tried": tried}],
        "fetched_at": fetched_at,
        "source_urls": {},
        "tried_urls": tried,
        "moneyline": {},
        "spread_ladder": [],
        "total_ladder": [],
        "home_survival": [],
        "total_survival": [],
    }


def fetch_game_markets(client, game, fetched_at):
    return {
        "kalshi": fetch_kalshi_game(client, game, fetched_at),
        "polymarket": fetch_polymarket_game(client, game, fetched_at),
    }
