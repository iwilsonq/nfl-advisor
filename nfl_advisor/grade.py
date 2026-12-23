"""Grade the pick log from finals and closing lines. Ian's bets stay separate."""

from __future__ import annotations

import re

from nfl_advisor.errors import OpsError

SPREAD_RE = re.compile(r"([A-Z]{2,3})\s*([+-])\s*(\d+(?:\.\d+)?)")
TOTAL_RE = re.compile(r"(Over|Under)\s+(\d+(?:\.\d+)?)", re.I)
TEAM_RE = re.compile(r"\b([A-Z]{2,3})\b")


def _signed(line, team, home, away):
    """Points the bet team is getting. Plus is a dog price, minus is a favorite price."""
    match = SPREAD_RE.search(line or "")
    if not match:
        raise OpsError(f"no spread in {line!r}")
    abbr, sign, number = match.group(1), match.group(2), float(match.group(3))
    signed_for_abbr = number if sign == "+" else -number
    if abbr == team:
        return signed_for_abbr
    if abbr in (home, away):
        return -signed_for_abbr
    raise OpsError(f"spread {line!r} does not name {home} or {away}")


def _team_margin(final, team):
    if team == final["home"]:
        return final["hs"] - final["as"]
    if team == final["away"]:
        return final["as"] - final["hs"]
    raise OpsError(f"{team} is not in {final['away']} at {final['home']}")


def _result_word(margin):
    if margin > 0:
        return "W"
    if margin < 0:
        return "L"
    return "P"


def _spread_numbers(text):
    found = []
    for match in SPREAD_RE.finditer(text or ""):
        found.append((match.group(1), float(match.group(3))))
    return found


def close_mismatch(close):
    """An odds read that disagrees with the summary close is a mismatch, not a silent choice."""
    if not close:
        return None
    summary = close.get("summary_spread")
    reads = close.get("odds_reads") or []
    if not summary or not reads:
        return None
    summary_nums = {round(pts, 2) for _fav, pts in _spread_numbers(summary)}
    disagreements = []
    for read in reads:
        read_nums = {round(pts, 2) for _fav, pts in _spread_numbers(read.get("spread") or "")}
        if read_nums and summary_nums and read_nums != summary_nums:
            disagreements.append(read)
    if not disagreements:
        return None
    return {
        "summary_spread": summary,
        "odds_reads": disagreements,
        "note": "summary close and an odds read disagree; closing-line value is not chosen",
    }


def grade_pick(pick, final, close, record):
    kind = pick.get("type")
    if kind == "spread":
        side = pick.get("side") or pick.get("bet")
        if not side:
            raise OpsError(f"spread pick has no side: {pick.get('game')}")
        match = SPREAD_RE.search(side)
        if not match:
            raise OpsError(f"cannot read spread side {side!r}")
        team = match.group(1)
        logged = _signed(side, team, final["home"], final["away"])
        cover = _team_margin(final, team) + logged
        mismatch = close_mismatch(close)
        clv = None
        closing = None
        if close and close.get("summary_spread") and mismatch is None:
            closing_signed = _signed(close["summary_spread"], team, final["home"], final["away"])
            clv = round(logged - closing_signed, 2)
            closing = close["summary_spread"]
        elif close and close.get("summary_spread"):
            closing = close["summary_spread"]
        return {
            "espn_event_id": pick.get("espn_event_id"),
            "game": pick.get("game"),
            "record": record,
            "type": "spread",
            "side": side,
            "result": _result_word(cover),
            "margin_vs_line": round(cover, 2),
            "final_score": f"{final['home']} {final['hs']}, {final['away']} {final['as']}",
            "close": closing,
            "clv_pts": clv,
            "close_mismatch": mismatch,
        }
    if kind == "total":
        # Model leans store the wager in `side`. Ian's own bets store it in `bet`.
        side = pick.get("side") or pick.get("bet")
        if not side:
            raise OpsError(f"total pick has no side: {pick.get('game')}")
        match = TOTAL_RE.search(side)
        if not match:
            raise OpsError(f"cannot read total side {side!r}")
        side_name = match.group(1).lower()
        logged = float(match.group(2))
        actual = final["hs"] + final["as"]
        if side_name == "over":
            margin = actual - logged
        else:
            margin = logged - actual
        clv = None
        closing = None
        if close and close.get("summary_total") is not None:
            closing = float(close["summary_total"])
            # Sign matches the published Week 13 log: an Under whose close is
            # higher than the logged number is recorded as positive CLV.
            clv = round((closing - logged) if side_name == "under" else (logged - closing), 2)
        return {
            "espn_event_id": pick.get("espn_event_id"),
            "game": pick.get("game"),
            "record": record,
            "type": "total",
            "side": side,
            "result": _result_word(margin),
            "margin_vs_line": round(margin, 2),
            "final_score": f"total {actual}",
            "close": closing,
            "clv_pts": clv,
            "close_mismatch": None,
        }
    if kind == "moneyline":
        match = TEAM_RE.search(pick.get("bet") or pick.get("side") or "")
        if not match:
            raise OpsError(f"cannot read moneyline {pick!r}")
        team = match.group(1)
        margin = _team_margin(final, team)
        return {
            "espn_event_id": pick.get("espn_event_id"),
            "game": pick.get("game"),
            "record": record,
            "type": "moneyline",
            "side": pick.get("bet") or pick.get("side"),
            "result": _result_word(margin),
            "margin_vs_line": round(margin, 2),
            "final_score": f"{final['home']} {final['hs']}, {final['away']} {final['as']}",
            "close": (close or {}).get("summary_spread"),
            "clv_pts": None,
            "close_mismatch": None,
            "note": "no moneyline price was supplied, so closing-line value is empty",
        }
    raise OpsError(f"unknown pick type {kind!r}")


def _tally(rows, kind):
    record = {"w": 0, "l": 0, "p": 0}
    for row in rows:
        if row["type"] != kind:
            continue
        record[{"W": "w", "L": "l", "P": "p"}[row["result"]]] += 1
    return record


def _stored_result(pick):
    """A graded pick keeps its result when this run has no final for it.

    Model leans store that grade as a nested dict. Ian's bets store it as a
    top-level string, ``"result": "W"``, with the score and close beside it.
    """
    result = pick.get("result")
    if isinstance(result, dict) and result.get("result") in ("W", "L", "P"):
        return result
    if isinstance(result, str) and result in ("W", "L", "P"):
        return {
            "result": result,
            "final_score": pick.get("final_score"),
            "margin_vs_line": pick.get("margin_vs_line"),
            "close": pick.get("close", pick.get("closing_line")),
            "clv_pts": pick.get("clv_pts", pick.get("clv_pts_vs_close")),
            "close_mismatch": pick.get("close_mismatch"),
        }
    return None


def _kept_row(pick, stored, record):
    return {
        "espn_event_id": pick.get("espn_event_id"),
        "game": pick.get("game"),
        "record": record,
        "type": pick.get("type") or "spread",
        "side": pick.get("side") or pick.get("bet"),
        "result": stored["result"],
        "margin_vs_line": stored.get("margin_vs_line"),
        "final_score": stored.get("final_score"),
        "close": stored.get("close", stored.get("closing_line")),
        "clv_pts": stored.get("clv_pts"),
        "close_mismatch": stored.get("close_mismatch"),
        "kept_from_log": True,
    }


def _pending_row(pick, record):
    gid = pick.get("espn_event_id")
    return {
        "espn_event_id": gid,
        "game": pick.get("game"),
        "record": record,
        "type": pick.get("type"),
        "side": pick.get("side") or pick.get("bet"),
        "note": f"no final for {gid}; still pending",
    }


def _place(pick, finals, closes, bucket, pending, record):
    gid = str(pick["espn_event_id"])
    if gid in finals:
        bucket.append(grade_pick(pick, finals[gid], closes.get(gid), record))
        return
    stored = _stored_result(pick)
    if stored:
        bucket.append(_kept_row(pick, stored, record))
        return
    pending.append(_pending_row(pick, record))


def grade_log(picks_doc, finals, closes):
    finals = {str(k): v for k, v in finals.items()}
    closes = {str(k): v for k, v in (closes or {}).items()}
    model_rows = []
    ian_rows = []
    pending = []
    for pick in picks_doc.get("picks") or []:
        if pick.get("in_model_record") is False:
            _place(pick, finals, closes, ian_rows, pending, "ian")
        else:
            _place(pick, finals, closes, model_rows, pending, "model")
    for bet in picks_doc.get("ian_own_bets") or []:
        _place(bet, finals, closes, ian_rows, pending, "ian")
    mismatches = [row for row in model_rows + ian_rows if row.get("close_mismatch")]
    return {
        "model_record": {
            "ats": _tally(model_rows, "spread"),
            "totals": _tally(model_rows, "total"),
        },
        "ian_record": {
            "w": sum(1 for row in ian_rows if row["result"] == "W"),
            "l": sum(1 for row in ian_rows if row["result"] == "L"),
            "p": sum(1 for row in ian_rows if row["result"] == "P"),
        },
        "model_picks": model_rows,
        "ian_own_bets": ian_rows,
        "pending": pending,
        "close_mismatches": mismatches,
    }
