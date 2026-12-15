"""Compare the Page snapshot, ratings.json, and picks.json."""

from __future__ import annotations

import re

from nfl_advisor.errors import OpsError

TEAM_RE = re.compile(
    r'\{\s*name:\s*"([^"]+)",\s*rec:\s*"([^"]+)",\s*pd:\s*(-?\d+),\s*'
    r'ovr:\s*(-?\d+(?:\.\d+)?),\s*off:\s*(-?\d+(?:\.\d+)?),\s*def:\s*(-?\d+(?:\.\d+)?),\s*'
    r'qb:\s*"([^"]+)"\s*\}'
)
PICKS_RE = re.compile(r"const PICKS:\s*string\[\]\[\]\s*=\s*\[(.*?)\];", re.S)
ROW_RE = re.compile(r"\[[^\[]*?\]", re.S)
# One line, anywhere in the Page source. ATS and totals are read only from it.
# Pushes may be omitted: "ATS 0-4 totals 1-1" means 0-4-0 and 1-1-0.
MODEL_RECORD_MARKER = "nfl-advisor-model-record"
MODEL_RECORD_RE = re.compile(
    r"nfl-advisor-model-record:\s*ATS\s+(\d+)-(\d+)(?:-(\d+))?\s+totals\s+(\d+)-(\d+)(?:-(\d+))?",
    re.I,
)
# Shade and base home are read only from this marker. A pick row that says
# "shade −0.37" is not the current shade.
CURRENT_SHADE_MARKER = "nfl-advisor-current-shade"
CURRENT_SHADE_RE = re.compile(
    r"nfl-advisor-current-shade:\s*(-?\d+(?:\.\d+)?)\s+base-home:\s*(-?\d+(?:\.\d+)?)",
    re.I,
)


def _norm_minus(text):
    return text.replace("−", "-").replace("–", "-")


def _record(wins, losses, pushes):
    return {"w": int(wins), "l": int(losses), "p": int(pushes or 0)}


def parse_model_record(text):
    """ATS and totals come only from the marker. A missing marker is a failure, not a guess."""
    found = MODEL_RECORD_RE.findall(_norm_minus(text))
    if not found:
        raise OpsError(
            "page snapshot is missing the model record marker "
            f"{MODEL_RECORD_MARKER}: ATS W-L-P totals W-L-P; "
            "refusing to guess from another totals or ATS line"
        )
    parsed = []
    for wins, losses, pushes, total_w, total_l, total_p in found:
        parsed.append((
            _record(wins, losses, pushes),
            _record(total_w, total_l, total_p),
        ))
    distinct = {
        (ats["w"], ats["l"], ats["p"], totals["w"], totals["l"], totals["p"])
        for ats, totals in parsed
    }
    if len(distinct) != 1:
        raise OpsError(f"page snapshot has more than one {MODEL_RECORD_MARKER} marker")
    return parsed[0]


def parse_current_shade(text):
    """Shade and base home come only from the marker. A missing marker is a failure."""
    found = CURRENT_SHADE_RE.findall(_norm_minus(text))
    if not found:
        raise OpsError(
            "page snapshot is missing the shade marker "
            f"{CURRENT_SHADE_MARKER}: SHADE base-home: HOME; "
            "refusing to guess from another shade or base home line"
        )
    distinct = {(float(shade), float(base)) for shade, base in found}
    if len(distinct) != 1:
        raise OpsError(f"page snapshot has more than one {CURRENT_SHADE_MARKER} marker")
    shade, base = found[0]
    return float(shade), float(base)


def parse_page(text, teams_by_name):
    found = TEAM_RE.findall(text)
    if len(found) != 32:
        raise OpsError(f"page snapshot has {len(found)} team rows, expected 32")
    page_teams = {}
    for name, rec, pd, ovr, off, defense, qb in found:
        if name not in teams_by_name:
            raise OpsError(f"page team {name!r} is not in teams.json")
        abbr = teams_by_name[name]
        page_teams[abbr] = {
            "record": rec,
            "point_diff": int(pd),
            "overall": float(ovr),
            "offense": float(off),
            "defense": float(defense),
            "starting_qb": qb,
        }
    block = PICKS_RE.search(text)
    if not block:
        raise OpsError("page snapshot has no PICKS table")
    pick_rows = ROW_RE.findall(block.group(1))
    ats, totals = parse_model_record(text)
    shade, base_home = parse_current_shade(text)
    return {
        "teams": page_teams,
        "pick_count": len(pick_rows),
        "base_home": base_home,
        "shade": shade,
        "ats": ats,
        "totals": totals,
    }


def check_sync(page_text, ratings, picks, teams):
    by_name = {full: abbr for abbr, full in teams.items()}
    page = parse_page(page_text, by_name)
    problems = []
    if abs(float(ratings["base_home"]) - page["base_home"]) > 1e-9:
        problems.append(f"base home ratings {ratings['base_home']} != page {page['base_home']}")
    shade = ratings["totals_shade"]["pts"] if isinstance(ratings["totals_shade"], dict) else ratings["totals_shade"]
    if abs(float(shade) - page["shade"]) > 1e-9:
        problems.append(f"shade ratings {shade} != page {page['shade']}")
    rating_teams = {team["abbr"]: team for team in ratings["teams"]}
    if set(rating_teams) != set(page["teams"]):
        problems.append(
            f"team set differs missing {sorted(set(page['teams']) - set(rating_teams))} "
            f"extra {sorted(set(rating_teams) - set(page['teams']))}"
        )
    for abbr, page_team in page["teams"].items():
        card = rating_teams.get(abbr)
        if card is None:
            continue
        for field, page_key in (
            ("overall", "overall"),
            ("offense", "offense"),
            ("defense", "defense"),
        ):
            if abs(float(card[field]) - page_team[page_key]) > 1e-9:
                problems.append(f"{abbr} {field} ratings {card[field]} != page {page_team[page_key]}")
        if card["record"] != page_team["record"]:
            problems.append(f"{abbr} record ratings {card['record']} != page {page_team['record']}")
        if int(card["point_diff"]) != page_team["point_diff"]:
            problems.append(f"{abbr} point_diff ratings {card['point_diff']} != page {page_team['point_diff']}")
        if card["starting_qb"] != page_team["starting_qb"]:
            problems.append(f"{abbr} quarterback ratings {card['starting_qb']} != page {page_team['starting_qb']}")
    model_picks = [p for p in picks.get("picks") or [] if p.get("in_model_record") is not False]
    if len(model_picks) != page["pick_count"]:
        problems.append(f"pick count ratings log {len(model_picks)} != page {page['pick_count']}")
    record = picks.get("record") or {}
    for label, key in (("ATS", "ats"), ("totals", "totals")):
        logged = record.get(key) or {}
        page_rec = page[key]
        for part in ("w", "l", "p"):
            if int(logged.get(part, 0)) != int(page_rec[part]):
                problems.append(f"model {label} {part} log {logged.get(part)} != page {page_rec[part]}")
                break
    if problems:
        raise OpsError("sync check failed: " + "; ".join(problems))
    return {
        "ok": True,
        "teams": 32,
        "base_home": page["base_home"],
        "shade": page["shade"],
        "pick_count": page["pick_count"],
        "model_record": {"ats": page["ats"], "totals": page["totals"]},
    }
