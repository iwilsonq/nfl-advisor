"""QB-experience caveats for the board. These flags never change the number."""

from __future__ import annotations

import re

UNAVAILABLE_RE = re.compile(
    r"\b(ruled out|out for|out sun|out week|on ir|injured reserve|released|inactive)\b|\bout\b",
    re.IGNORECASE,
)
STARTS_RE = re.compile(
    r"\b(starts|will start|starting|filling in|in line to start)\b",
    re.IGNORECASE,
)
FILL_IN_RE = re.compile(r"\b(filling in|in line to start)\b", re.IGNORECASE)
FIRST_TIME_RE = re.compile(
    r"\b(rookie|first[- ]time|first start|first nfl start|nfl debut|"
    r"first career start|making (?:his|her|their) first start)\b",
    re.IGNORECASE,
)
BACKUP_WORD_RE = re.compile(r"\bbackup\b", re.IGNORECASE)
QB1_RE = re.compile(r"\bqb1\b", re.IGNORECASE)
QUESTIONABLE_STATUSES = {"questionable", "expected to play"}
KEY_INJURY_STATUSES = {
    "out",
    "doubtful",
    "questionable",
    "injured reserve",
    "ir",
    "pup",
    "nfi",
    "suspended",
}


def _text(value):
    return "" if value is None else str(value).strip()


def _norm(value):
    return re.sub(r"[^a-z0-9]+", " ", _text(value).lower()).strip()


def _last_name(name):
    parts = _norm(name).split()
    return parts[-1] if parts else ""


def _same_player(left, right):
    """Full-name identity. Shared last names such as Josh Allen and Kyle Allen are different players."""
    a, b = _norm(left), _norm(right)
    if not a or not b:
        return False
    return a == b or a in b or b in a


def _mentioned(name, text):
    blob = _norm(text)
    full = _norm(name)
    last = _last_name(name)
    if not blob or not full:
        return False
    if full in blob:
        return True
    return bool(last) and re.search(rf"\b{re.escape(last)}\b", blob) is not None


def _status_is_questionable(status):
    text = _norm(status)
    return text in QUESTIONABLE_STATUSES or text.startswith("questionable")


def _first_start_index(note, starting_qb):
    if not note or not starting_qb:
        return None
    lowered = note.lower()
    candidates = []
    full = starting_qb.lower()
    last = _last_name(starting_qb)
    for token in (full, last):
        if not token:
            continue
        start = 0
        while True:
            idx = lowered.find(token, start)
            if idx < 0:
                break
            window = note[idx:idx + len(token) + 40]
            match = STARTS_RE.search(window)
            if match:
                candidates.append(idx)
                break
            start = idx + len(token)
    if candidates:
        return min(candidates)
    match = STARTS_RE.search(note)
    return match.start() if match else None


def note_indicates_backup(note, starting_qb, backup_qb=None):
    """True when the note says a different QB is unavailable and this starter is in."""
    text = _text(note)
    if not text or not starting_qb:
        return False
    if FILL_IN_RE.search(text):
        return True
    if QB1_RE.search(text) and UNAVAILABLE_RE.search(text):
        return True
    start_at = _first_start_index(text, starting_qb)
    prefix = text if start_at is None else text[:start_at]
    if start_at is None:
        return False
    if not UNAVAILABLE_RE.search(prefix):
        return False
    if backup_qb and _mentioned(backup_qb, prefix) and not _other_unavailable_than_backup(
        prefix, starting_qb, backup_qb
    ):
        return False
    return True


def _other_unavailable_than_backup(prefix, starting_qb, backup_qb):
    """Whether the unavailable mention is someone other than the listed backup."""
    if not UNAVAILABLE_RE.search(prefix):
        return False
    if backup_qb and _mentioned(backup_qb, prefix) and not _prefix_names_other_qb(
        prefix, starting_qb, backup_qb
    ):
        return False
    return True


def _prefix_names_other_qb(prefix, starting_qb, backup_qb):
    words = re.findall(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+", prefix)
    for name in words:
        if _same_player(name, starting_qb) or _same_player(name, backup_qb):
            continue
        return True
    return bool(QB1_RE.search(prefix))


def note_indicates_first_time(note, status=None):
    blob = " ".join(part for part in (_text(note), _text(status)) if part)
    return bool(blob and FIRST_TIME_RE.search(blob))


def status_indicates_backup(status, starting_qb=None):
    text = _text(status)
    if not text or _status_is_questionable(text):
        return False
    if BACKUP_WORD_RE.search(text):
        return True
    lowered = text.lower()
    if lowered.startswith("starter:") and UNAVAILABLE_RE.search(text):
        return True
    if starting_qb and _mentioned(starting_qb, text) and UNAVAILABLE_RE.search(text):
        return True
    return False


def _override_for(team, injury_doc):
    if not injury_doc:
        return None
    for key in ("starters", "qb_overrides", "overrides"):
        block = injury_doc.get(key)
        if isinstance(block, dict) and team in block:
            row = block[team]
            return row if isinstance(row, dict) else {"starting_qb": row}
        if isinstance(block, list):
            for row in block:
                if isinstance(row, dict) and row.get("team") == team:
                    return row
    return None


def _swap_for(team, swap_notes):
    for note in swap_notes or []:
        if note.get("team") == team and note.get("applied"):
            return note
    return None


def _injury_rows_for_team(team, game_id, injury_doc):
    if not injury_doc:
        return []
    games = injury_doc.get("games")
    rows = []
    if isinstance(games, dict):
        game = games.get(str(game_id)) or games.get(game_id) or {}
        rows = game.get("injuries") or []
    elif isinstance(games, list):
        for game in games:
            if str(game.get("id") or game.get("game_id")) == str(game_id):
                rows = game.get("injuries") or []
                break
    matched = []
    for side in rows:
        abbr = ((side.get("team") or {}).get("abbreviation")) or side.get("team") or side.get("abbr")
        if abbr and abbr != team:
            continue
        for item in side.get("injuries") or ([side] if side.get("athlete") or side.get("player") else []):
            matched.append(item)
    return matched


def _athlete_name(item):
    athlete = item.get("athlete") or {}
    return (
        athlete.get("displayName")
        or athlete.get("fullName")
        or item.get("player")
        or item.get("name")
        or ""
    )


def _injury_status(item):
    return _text(item.get("status") or ((item.get("type") or {}).get("description")))


def listed_starter_unavailable(team, starting_qb, game_id, injury_doc):
    for item in _injury_rows_for_team(team, game_id, injury_doc):
        if not _same_player(_athlete_name(item), starting_qb):
            continue
        status = _norm(_injury_status(item))
        if status in {"out", "injured reserve", "ir", "doubtful"} or "out" in status:
            return item
    return None


def team_qb_caveat(team, card, active_starter=None, swap_notes=None, injury_doc=None, game_id=None):
    """Structured caveat for one team, or None when the starter looks like the usual QB1."""
    card = card or {}
    starter = active_starter or card.get("starting_qb")
    backup = card.get("backup_qb")
    status = card.get("qb_status")
    note = card.get("qb_note")
    override = _override_for(team, injury_doc)
    if override:
        starter = override.get("starting_qb") or override.get("to") or starter
        status = override.get("qb_status") or status
        note = override.get("qb_note") or override.get("note") or note
        backup = override.get("backup_qb") or backup

    kinds = []
    reasons = []
    questionable = _status_is_questionable(status) and not (override and override.get("backup"))

    if override and (override.get("backup") or override.get("role") == "backup"):
        kinds.append("backup")
        reasons.append("injury override marks the starter as a backup")
    if override and (
        override.get("first_start") or override.get("first_time") or override.get("rookie")
        or override.get("role") in {"rookie", "first_start", "first-time"}
    ):
        kinds.append("first_time" if not override.get("rookie") else "rookie")
        reasons.append("injury override marks a first-time or rookie starter")

    swap = _swap_for(team, swap_notes)
    if swap:
        kinds.append("backup")
        reasons.append(
            f"confirmed quarterback change from {swap.get('from')} to {swap.get('to')}"
        )

    if starter and backup and _same_player(starter, backup) and not str(backup).lower().startswith("not confirmed"):
        kinds.append("backup")
        reasons.append(f"starting_qb {starter} is the listed backup_qb")

    if not questionable:
        if status_indicates_backup(status, starter):
            kinds.append("backup")
            reasons.append(f"qb_status {status!r} indicates a replacement starter")
        if note_indicates_backup(note, starter, backup):
            kinds.append("backup")
            reasons.append(f"qb_note says a different quarterback is unavailable and {starter} starts")

    unavailable = listed_starter_unavailable(team, starter, game_id, injury_doc)
    if unavailable and not questionable:
        kinds.append("backup")
        reasons.append(
            f"injury list has {starter} as {_injury_status(unavailable) or 'unavailable'}"
        )

    if note_indicates_first_time(note, status) or (card.get("rookie") or card.get("first_start")):
        kind = "rookie" if (card.get("rookie") or (note and re.search(r"\brookie\b", note, re.I))) else "first_time"
        kinds.append(kind)
        reasons.append("ratings or notes mark a first-time or rookie starter")

    # Preserve order while dropping duplicate kinds.
    ordered = []
    for kind in kinds:
        if kind not in ordered:
            ordered.append(kind)
    if not ordered:
        return None
    return {
        "team": team,
        "starting_qb": starter,
        "backup_qb": backup,
        "qb_status": status,
        "qb_note": note or "",
        "kinds": ordered,
        "reasons": reasons,
    }


def game_qb_caveats(game, cards, active_starters=None, swap_notes=None, injury_doc=None):
    """Caveats for both teams in a game. Empty list when neither starter is flagged."""
    caveats = []
    active_starters = active_starters or {}
    for side, team in (("away", game.get("away")), ("home", game.get("home"))):
        if not team:
            continue
        caveat = team_qb_caveat(
            team,
            cards.get(team),
            active_starter=active_starters.get(team),
            swap_notes=swap_notes,
            injury_doc=injury_doc,
            game_id=game.get("id"),
        )
        if caveat:
            caveat["side"] = side
            caveats.append(caveat)
    return caveats


def attach_qb_caveats(row, caveats):
    """Write caveat metadata onto a board row. Decision and numbers stay untouched."""
    row["qb_caveats"] = list(caveats or [])
    row["qb_experience_warning"] = bool(caveats)
    total_lean = (row.get("decision") or {}).get("total")
    row["over_lean_qb_caveat"] = bool(caveats) and total_lean == "over"
    return row
