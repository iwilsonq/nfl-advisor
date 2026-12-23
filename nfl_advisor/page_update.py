"""Rebuild the data-driven parts of a Page snapshot.

Team rows, the model-record marker, the shade marker, and Pending pick
results come from ratings, the grade output, and the pick log. A result
cell that is exactly Pending, or that starts with Pending and continues,
is filled from the graded row. Prose and quarterback notes change only
when the caller passes them in. The command writes the new snapshot and
does not write ratings, picks, or the Page it read.
"""

from __future__ import annotations

import json
import re

from nfl_advisor.errors import OpsError
from nfl_advisor.synccheck import (
    CURRENT_SHADE_MARKER,
    MODEL_RECORD_MARKER,
    _norm_minus,
)

_TEAMS_START = "const TEAMS: Team[] = ["
_SHADE_BODY = re.compile(
    r"nfl-advisor-current-shade:\s*[−–-]?\d+(?:\.\d+)?\s+base-home:\s*[−–-]?\d+(?:\.\d+)?",
    re.I,
)
_RECORD_BODY = re.compile(
    r"nfl-advisor-model-record:\s*ATS\s+\d+-\d+(?:-\d+)?\s+totals\s+\d+-\d+(?:-\d+)?",
    re.I,
)
_SUMMARY = re.compile(r'summary="[^"]*"')
# Result cells are `"Pending"` or continue after Pending, e.g. `"Pending · logged …"`.
_PENDING_CELL = re.compile(r'"Pending[^"]*"')


def _marker_number(value):
    text = f"{float(value):.4f}".rstrip("0").rstrip(".")
    if text in ("-0", "+0"):
        return "0"
    return text


def _shade_value(ratings):
    shade = ratings["totals_shade"]
    if isinstance(shade, dict):
        shade = shade["pts"]
    return float(shade)


def shade_marker(ratings):
    return (
        f"{CURRENT_SHADE_MARKER}: {_marker_number(_shade_value(ratings))} "
        f"base-home: {_marker_number(ratings['base_home'])}"
    )


def record_marker(grade, picks):
    record = (grade or {}).get("model_record") or (picks or {}).get("record") or {}
    ats = record.get("ats") or {}
    totals = record.get("totals") or {}
    if "w" not in ats or "w" not in totals:
        raise OpsError("grade output or picks.json has no model ATS and totals record")
    return (
        f"{MODEL_RECORD_MARKER}: "
        f"ATS {int(ats.get('w', 0))}-{int(ats.get('l', 0))}-{int(ats.get('p', 0))} "
        f"totals {int(totals.get('w', 0))}-{int(totals.get('l', 0))}-{int(totals.get('p', 0))}"
    )


def render_teams(ratings):
    lines = [_TEAMS_START]
    for team in ratings["teams"]:
        lines.append(
            '  {{ name: "{name}", rec: "{rec}", pd: {pd}, ovr: {ovr}, off: {off}, def: {defense}, qb: "{qb}" }},'.format(
                name=team["team"],
                rec=team["record"],
                pd=int(team["point_diff"]),
                ovr=f"{float(team['overall']):.1f}",
                off=f"{float(team['offense']):.1f}",
                defense=f"{float(team['defense']):.1f}",
                qb=team["starting_qb"],
            )
        )
    lines.append("];")
    return "\n".join(lines)


def _replace_or_insert(text, pattern, canonical):
    match = pattern.search(text)
    if match:
        return text[:match.start()] + canonical + text[match.end():]
    record = re.search(r".*nfl-advisor-model-record:.*", text)
    line = "{/* " + canonical + " */}"
    if record and canonical.startswith(CURRENT_SHADE_MARKER):
        end = record.end()
        return text[:end] + "\n" + line + text[end:]
    if record and canonical.startswith(MODEL_RECORD_MARKER):
        end = record.end()
        return text[:end] + "\n" + line + text[end:]
    return line + "\n" + text


def _js_string(value):
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return '"' + escaped + '"'


def _result_cell(row):
    word = {"W": "Win", "L": "Loss", "P": "Push"}.get(row.get("result"), row.get("result"))
    parts = [f"{word} · {row.get('final_score')}"]
    if row.get("margin_vs_line") is not None:
        parts.append(f"margin {row['margin_vs_line']}")
    if row.get("close") is not None:
        parts.append(f"close {row['close']}")
    if row.get("clv_pts") is not None:
        parts.append(f"CLV {row['clv_pts']}")
    return "; ".join(parts)


def _fill_pending(text, grade):
    graded = []
    for row in list((grade or {}).get("model_picks") or []) + list((grade or {}).get("ian_own_bets") or []):
        if row.get("result") in ("W", "L", "P") and row.get("side"):
            graded.append((
                _norm_minus(str(row.get("game") or "")),
                _norm_minus(str(row["side"])),
                _result_cell(row),
            ))
    lines = []
    for line in text.split("\n"):
        pending = _PENDING_CELL.search(line)
        if not pending:
            lines.append(line)
            continue
        norm = _norm_minus(line)
        replacement = None
        for game, side, cell in graded:
            if side in norm and (not game or game in norm):
                replacement = cell
                break
        if replacement is None:
            lines.append(line)
        else:
            lines.append(line[:pending.start()] + _js_string(replacement) + line[pending.end():])
    return "\n".join(lines)


def _apply_summary(text, summary):
    if summary is None:
        return text
    match = _SUMMARY.search(text)
    if not match:
        raise OpsError("page snapshot has no summary attribute to replace")
    repl = "summary=" + json.dumps(summary)
    return text[:match.start()] + repl + text[match.end():]


def _apply_replacements(text, pairs):
    for pair in pairs or []:
        old, new = pair["old"], pair["new"]
        if old == new or old not in text:
            if old not in text and new in text:
                continue
            if old not in text:
                raise OpsError(f"replacement text not found: {old[:80]!r}")
        count = text.count(old)
        if count != 1:
            raise OpsError(f"replacement matched {count} times: {old[:80]!r}")
        text = text.replace(old, new, 1)
    return text


def update_page(page_text, ratings, picks, grade, summary=None, replacements=None):
    """Return the updated Page source. Does not write any file."""
    if _TEAMS_START not in page_text:
        raise OpsError("page snapshot has no TEAMS table")
    start = page_text.index(_TEAMS_START)
    end = page_text.index("];", start) + 2
    text = page_text[:start] + render_teams(ratings) + page_text[end:]
    text = _replace_or_insert(text, _RECORD_BODY, record_marker(grade, picks))
    text = _replace_or_insert(text, _SHADE_BODY, shade_marker(ratings))
    text = _fill_pending(text, grade)
    text = _apply_summary(text, summary)
    text = _apply_replacements(text, replacements)
    return text
