"""Parse the VegasInsider NFL odds page.

Spread, total, and moneyline are three tbodies on
https://www.vegasinsider.com/nfl/odds/las-vegas/. That path has no query
string. A shape we do not recognize raises VegasParseError so the caller can
fall back to ESPN instead of guessing.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

VI_LINES_URL = "https://www.vegasinsider.com/nfl/odds/las-vegas/"

# VegasInsider abbreviations that are not the ESPN abbreviations.
VI_TO_ESPN = {
    "WAS": "WSH",
    "LA": "LAR",
    "JAC": "JAX",
}

NOT_A_BOOK = {"open", "consensus"}
LIVE_WORDS = ("final", "live", "half", "delay", "postponed", "suspended")


class VegasParseError(Exception):
    """The odds HTML is not the table this command knows how to read."""


class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tbodies = []
        self.tbody = None
        self.row = None
        self.cell = None
        self.stack = []

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        classes = set((ad.get("class") or "").split())
        if tag == "tbody":
            kind = _kind(classes)
            if kind:
                self.tbody = {"kind": kind, "rows": []}
                self.tbodies.append(self.tbody)
                return
        if self.tbody is None:
            return
        if tag == "tr":
            self.row = {"cells": []}
            return
        if tag in ("td", "th") and self.row is not None:
            self.cell = {
                "text": "", "value": "", "odds": "", "moneyline": "",
                "abbr": None, "alts": [], "time": None,
            }
        if self.cell is None:
            return
        if "data-value" in classes:
            self.stack.append((tag, "value"))
        elif "data-odds" in classes:
            self.stack.append((tag, "odds"))
        elif "data-moneyline" in classes:
            self.stack.append((tag, "moneyline"))
        if ad.get("data-abbr"):
            self.cell["abbr"] = ad["data-abbr"].strip().upper()
        if tag == "img" and ad.get("alt"):
            self.cell["alts"].append(ad["alt"].strip())
        if ad.get("data-format") == "date" and ad.get("data-value"):
            self.cell["time"] = ad["data-value"].strip()

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row["cells"].append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None and self.tbody is not None:
            if self.row["cells"]:
                self.tbody["rows"].append(self.row)
            self.row = None
        elif tag == "tbody":
            self.tbody = None

    def handle_data(self, data):
        if self.cell is None:
            return
        if self.stack:
            _tag, field = self.stack[-1]
            self.cell[field] += data
        else:
            self.cell["text"] += data


def _kind(classes):
    for name in classes:
        if name.startswith("odds-table-spread"):
            return "spread"
        if name.startswith("odds-table-total"):
            return "total"
        if name.startswith("odds-table-moneyline"):
            return "moneyline"
    return None


def _column_name(cell):
    if cell["alts"]:
        return cell["alts"][0].strip().lower()
    text = " ".join(cell["text"].split()).lower()
    if text == "open":
        return "open"
    if "consensus" in text:
        return "consensus"
    return ""


def _blank(raw):
    return raw in ("", "n/a", "na", "-", "—")


def _signed(text):
    raw = " ".join(str(text).split()).lower()
    if _blank(raw):
        return None
    if raw in ("pk", "pick", "even", "0"):
        return 0.0
    try:
        return float(raw)
    except ValueError as exc:
        raise VegasParseError(f"cannot read odds number {text!r}") from exc


def _price(text):
    raw = " ".join(str(text).split()).lower()
    if _blank(raw):
        return None
    if raw == "even":
        return 100
    try:
        return int(raw)
    except ValueError as exc:
        raise VegasParseError(f"cannot read a price {text!r}") from exc


def _total_number(text):
    raw = " ".join(str(text).split()).lower()
    if _blank(raw):
        return None
    match = re.fullmatch(r"[ou](\d+(?:\.\d+)?)", raw)
    if not match:
        raise VegasParseError(f"cannot read a total {text!r}")
    return float(match.group(1))


def _rotation(cell):
    match = re.search(r"\d+", cell["text"])
    if not match:
        raise VegasParseError("a team row has no rotation number")
    return int(match.group(0))


def _status(header_cell):
    text = " ".join(header_cell["text"].split()).lower()
    if any(word in text for word in LIVE_WORDS) or re.search(r"\bq[1-4]\b", text):
        return "final" if "final" in text else "live", None
    if header_cell["time"]:
        return "pregame", header_cell["time"]
    raise VegasParseError(f"cannot tell whether a game is pregame from {text!r}")


def _pair_columns(header, team):
    if len(team["cells"]) < len(header["cells"]):
        raise VegasParseError("a team row has fewer columns than the book header")
    paired = []
    for head, cell in zip(header["cells"][1:], team["cells"][1:]):
        name = _column_name(head)
        if not name:
            continue
        paired.append((name, cell))
    if not any(name == "open" for name, _cell in paired):
        raise VegasParseError("the odds table has no Open column")
    if not any(name not in NOT_A_BOOK for name, _cell in paired):
        raise VegasParseError("the odds table has no book columns")
    return paired


def _games_from_rows(rows, kind):
    games = []
    index = 0
    while index < len(rows):
        row = rows[index]
        names = [_column_name(cell) for cell in row["cells"]]
        if "open" not in names:
            index += 1
            continue
        if index + 2 >= len(rows):
            raise VegasParseError("a book header is not followed by two team rows")
        away, home = rows[index + 1], rows[index + 2]
        if not away["cells"] or not away["cells"][0].get("abbr") or not home["cells"][0].get("abbr"):
            raise VegasParseError("a book header is not followed by two team rows")
        state, kickoff = _status(row["cells"][0])
        columns = _pair_columns(row, away)
        home_columns = dict(_pair_columns(row, home))
        books = []
        open_line = None
        consensus = None
        for name, cell in columns:
            home_cell = home_columns.get(name)
            if home_cell is None:
                raise VegasParseError(f"{name} is missing from the home row")
            entry = _book_entry(kind, name, cell, home_cell)
            if name == "open":
                open_line = entry
            elif name == "consensus":
                consensus = entry
            else:
                books.append(entry)
        games.append({
            "away": VI_TO_ESPN.get(away["cells"][0]["abbr"], away["cells"][0]["abbr"]),
            "home": VI_TO_ESPN.get(home["cells"][0]["abbr"], home["cells"][0]["abbr"]),
            "away_rotation": _rotation(away["cells"][0]),
            "home_rotation": _rotation(home["cells"][0]),
            "state": state,
            "kickoff": kickoff,
            "open": open_line,
            "consensus": consensus,
            "books": books,
        })
        index += 3
    if not games:
        raise VegasParseError(f"the {kind} table has no games")
    return games


def _book_entry(kind, name, away_cell, home_cell):
    entry = {"book": name}
    if kind == "moneyline":
        entry["away_moneyline"] = _price(away_cell["moneyline"] or away_cell["value"])
        entry["home_moneyline"] = _price(home_cell["moneyline"] or home_cell["value"])
        return entry
    if kind == "total":
        over = _total_number(away_cell["value"])
        under = _total_number(home_cell["value"])
        entry["total"] = over
        entry["under_total"] = under
        entry["over_price"] = _price(away_cell["odds"])
        entry["under_price"] = _price(home_cell["odds"])
        return entry
    entry["away_spread"] = _signed(away_cell["value"])
    entry["away_price"] = _price(away_cell["odds"])
    entry["home_spread"] = _signed(home_cell["value"])
    entry["home_price"] = _price(home_cell["odds"])
    return entry


def parse_vegas_html(html):
    """Return games keyed by (away, home) with spread, total, and moneyline books."""
    parser = _TableParser()
    try:
        parser.feed(html)
    except VegasParseError:
        raise
    except Exception as exc:
        raise VegasParseError(f"odds HTML could not be read: {exc}") from exc
    by_kind = {}
    for tbody in parser.tbodies:
        by_kind.setdefault(tbody["kind"], []).extend(tbody["rows"])
    missing = [kind for kind in ("spread", "total", "moneyline") if kind not in by_kind]
    if missing:
        raise VegasParseError("odds HTML is missing the " + ", ".join(missing) + " table")
    spreads = _games_from_rows(by_kind["spread"], "spread")
    totals = {(g["away"], g["home"]): g for g in _games_from_rows(by_kind["total"], "total")}
    moneylines = {(g["away"], g["home"]): g for g in _games_from_rows(by_kind["moneyline"], "moneyline")}
    merged = []
    for game in spreads:
        key = (game["away"], game["home"])
        if key not in totals or key not in moneylines:
            raise VegasParseError(f"{game['away']} at {game['home']} is missing a total or moneyline")
        total_game = totals[key]
        money_game = moneylines[key]
        if total_game["state"] != game["state"] or money_game["state"] != game["state"]:
            raise VegasParseError(f"{game['away']} at {game['home']} disagrees about pregame status across tables")
        books = []
        totals_by_book = {row["book"]: row for row in total_game["books"]}
        money_by_book = {row["book"]: row for row in money_game["books"]}
        for spread in game["books"]:
            total = totals_by_book.get(spread["book"])
            money = money_by_book.get(spread["book"])
            if total is None or money is None:
                raise VegasParseError(f"{spread['book']} is not on every odds table")
            books.append({**spread, **{k: v for k, v in total.items() if k != "book"}, **{k: v for k, v in money.items() if k != "book"}})
        merged.append({
            "away": game["away"],
            "home": game["home"],
            "away_rotation": game["away_rotation"],
            "home_rotation": game["home_rotation"],
            "pregame": game["state"] == "pregame",
            "state": game["state"],
            "kickoff": game["kickoff"],
            "open": {**(game["open"] or {}), **{k: v for k, v in (total_game["open"] or {}).items() if k != "book"}},
            "consensus": {**(game["consensus"] or {}), **{k: v for k, v in (total_game["consensus"] or {}).items() if k != "book"}},
            "books": books,
        })
    return {
        "source_url": VI_LINES_URL,
        "books": sorted({book["book"] for game in merged for book in game["books"]}),
        "games": merged,
    }
