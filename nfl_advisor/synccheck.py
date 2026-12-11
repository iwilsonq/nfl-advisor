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


def _norm_minus(text):
    return text.replace("−", "-").replace("–", "-")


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
    flat = _norm_minus(text)
    base = re.search(r"base home\s+(-?\d+(?:\.\d+)?)", flat, re.I)
    shade = re.search(r"shade\s+(-?\d+(?:\.\d+)?)", flat, re.I)
    ats = re.search(r"ATS\s+(\d+)-(\d+)(?:-(\d+))?", flat)
    totals = re.search(r"totals\s+(\d+)-(\d+)(?:-(\d+))?", flat, re.I)
    if not (base and shade and ats and totals):
        raise OpsError("page snapshot is missing base home, shade, or the model record")
    return {
        "teams": page_teams,
        "pick_count": len(pick_rows),
        "base_home": float(base.group(1)),
        "shade": float(shade.group(1)),
        "ats": {"w": int(ats.group(1)), "l": int(ats.group(2)), "p": int(ats.group(3) or 0)},
        "totals": {"w": int(totals.group(1)), "l": int(totals.group(2)), "p": int(totals.group(3) or 0)},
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
