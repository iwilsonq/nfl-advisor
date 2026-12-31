"""One entry point for the weekly ratings operation."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from nfl_advisor.alerts import compare_late
from nfl_advisor.board import build_board, load_lines
from nfl_advisor.errors import OpsError
from nfl_advisor.fetch import run_fetch
from nfl_advisor.gameday import DEFAULT_TZ
from nfl_advisor.page_update import update_page
from nfl_advisor.http_client import Client
from nfl_advisor.games import load_box, load_completed_games, read_json
from nfl_advisor.grade import grade_log
from nfl_advisor.logging_ops import parse_manual_adjust, parse_weather_adj, promote_draft, save_draft
from nfl_advisor.export_feed import export_feed
from nfl_advisor.fair_prob import DEFAULT_MARGIN_SD, DEFAULT_TOTAL_SD
from nfl_advisor.markets import build_markets, format_table
from nfl_advisor.model import HOME_PRIOR_N, qb_table, rerate, starters_from_ratings
from nfl_advisor.synccheck import check_sync
from nfl_advisor.verify import (
    DEFAULT_AUTO_ACCEPT,
    load_jsonish,
    refuse_protected_out,
    run_verify,
)
from nfl_advisor.verify_input import run_verify_input

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "data" / "fixtures"
PUBLISHED = ROOT / "data" / "published"


def _dump(payload, out):
    text = json.dumps(payload, indent=1)
    if out:
        Path(out).write_text(text + "\n")
    else:
        print(text)


def _cmd_rerate(args):
    games = load_completed_games(args.games, args.schedule, args.summaries)
    box = load_box(args.box, args.summaries)
    factors = read_json(args.factors)
    qvals = qb_table(read_json(args.qvals))
    teams = read_json(args.teams)
    ratings = read_json(args.starters)
    starters = starters_from_ratings(ratings)
    payload = rerate(
        games, box, factors, qvals, teams, starters,
        home_prior_n=0 if args.no_home_prior else HOME_PRIOR_N,
    )
    _dump(payload, args.out)
    return 0


def _cmd_board(args):
    ratings = read_json(args.ratings)
    lines = load_lines(args.lines)
    qvals = qb_table(read_json(args.qvals)) if args.qvals else {}
    injury_doc = read_json(args.injuries) if args.injuries else None
    changes = injury_doc.get("qb_changes") if injury_doc else None
    caveats = injury_doc.get("caveats") if injury_doc else None
    board = build_board(
        ratings, lines, qvals=qvals, seen_at=args.seen_at, qb_changes=changes, caveats=caveats,
        data_dir=None if args.data_dir == "" else args.data_dir, week=args.week,
        date=args.date, tz_name=args.tz, injury_doc=injury_doc,
    )
    board["week"] = args.week
    _dump(board, args.out)
    return 0


def _cmd_grade(args):
    finals = {}
    for path in args.finals:
        for key, value in read_json(path).items():
            finals[str(key)] = value
    payload = grade_log(read_json(args.picks), finals, read_json(args.closes) if args.closes else {})
    _dump(payload, args.out)
    return 0


def _read_sync_file(path):
    """Paths are relative to the process cwd. bin/nfl has already cd'd into the repo by then."""
    file = Path(path)
    try:
        return file.read_text()
    except FileNotFoundError as exc:
        raise OpsError(
            f"FileNotFoundError: {path} is resolved from the process working directory "
            f"({Path.cwd()}). bin/nfl cds into the repo before it runs, so a path that was "
            "relative to the caller's directory has to be made absolute before that cd."
        ) from exc


def _cmd_sync(args):
    page = _read_sync_file(args.page)
    ratings = json.loads(_read_sync_file(args.ratings))
    picks = json.loads(_read_sync_file(args.picks))
    teams = json.loads(_read_sync_file(args.teams))
    result = check_sync(page, ratings, picks, teams)
    _dump(result, args.out)
    return 0


def _cmd_draft(args):
    board = read_json(args.board)
    adjustments = [parse_manual_adjust(text) for text in args.manual_adjust]
    adjustments.extend(parse_weather_adj(text) for text in args.weather_adj)
    draft = save_draft(
        board, not_for_log=args.not_for_log, reason=args.reason, adjustments=adjustments,
        date=args.date, tz_name=args.tz,
    )
    _dump(draft, args.out)
    return 0


def _cmd_promote(args):
    draft = read_json(args.draft)
    picks = read_json(args.picks)
    updated, marked, added = promote_draft(
        draft, picks, now=args.now, logged_at=args.logged_at, date=args.date, tz_name=args.tz,
    )
    _dump({"picks": updated, "draft": marked, "added": added}, args.out)
    return 0


def _cmd_fetch(args):
    client = Client(timeout=args.timeout, attempts=args.attempts, polite_delay=0.25, sleep=time.sleep)
    manifest = run_fetch(
        args.week, args.out_dir, season=args.season, purpose=args.purpose,
        venues_path=args.venues, games_path=args.games, schedule_path=args.schedule,
        box_path=args.box, client=client, now=args.now, season_type=args.season_type,
        data_dir=args.data_dir, ratings_path=args.ratings_for_factors, factors_path=args.factors,
    )
    for warning in manifest.get("warnings") or []:
        print(warning, file=sys.stderr)
    _dump(manifest, args.out)
    return 0


def _refuse_page_out(path, page_path):
    name = Path(path).name
    if name in {"ratings.json", "picks.json"}:
        raise OpsError(f"refusing to write {name}")
    if Path(path).resolve() == Path(page_path).resolve():
        raise OpsError("refusing to write the Page snapshot in place; pass a different --out")


def _cmd_page(args):
    text = update_page(
        Path(args.page).read_text(),
        read_json(args.ratings),
        read_json(args.picks),
        read_json(args.grade),
        summary=args.summary,
        replacements=read_json(args.replacements) if args.replacements else None,
    )
    if args.out:
        _refuse_page_out(args.out, args.page)
        Path(args.out).write_text(text)
    else:
        print(text, end="" if text.endswith("\n") else "\n")
    return 0


def _cmd_alert(args):
    payload = compare_late(read_json(args.board), read_json(args.updates), qb_table(read_json(args.qvals)))
    _dump(payload, args.out)
    return 0


def _read_verify_input(args):
    if args.input:
        return load_jsonish(args.input, "input")
    claims_given = args.claims is not None
    evidence_given = args.evidence is not None
    if claims_given or evidence_given:
        return None
    if sys.stdin.isatty():
        raise OpsError("verify needs --input, --claims and --evidence, or JSON on stdin")
    text = sys.stdin.read()
    if not text.strip():
        raise OpsError("verify needs --input, --claims and --evidence, or JSON on stdin")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise OpsError("verify stdin is not JSON") from exc


def _cmd_markets(args):
    if args.out:
        refuse_protected_out(args.out)
    board = read_json(args.board)
    client = Client(timeout=args.timeout, attempts=args.attempts, polite_delay=0.2, sleep=time.sleep)
    payload = build_markets(
        board, client=client, date=args.date, tz_name=args.tz,
        margin_sd=args.margin_sd, total_sd=args.total_sd,
    )
    if args.text:
        print(format_table(payload), end="")
        if args.out:
            _dump(payload, args.out)
        return 0
    _dump(payload, args.out)
    print(format_table(payload), end="", file=sys.stderr)
    return 0


def _cmd_export_feed(args):
    export_feed(args.ratings, args.picks, args.out_dir, now=args.now)
    return 0


def _cmd_verify(args):
    if args.out:
        refuse_protected_out(args.out)
    input_payload = _read_verify_input(args)
    claims = load_jsonish(args.claims, "claims") if args.claims is not None else None
    evidence = load_jsonish(args.evidence, "evidence") if args.evidence is not None else None
    payload = run_verify(
        input_payload=input_payload,
        claims=claims,
        evidence=evidence,
        auto_accept=args.auto_accept,
        model=args.model,
        timeout=args.timeout,
        attempts=args.attempts,
    )
    _dump(payload, args.out)
    return 0


def _cmd_verify_input(args):
    payload = run_verify_input(
        args.board, args.lines, injuries_path=args.injuries, weather_path=args.weather,
        date=args.date, tz_name=args.tz, out=args.out,
    )
    if not args.out:
        _dump(payload, None)
    return 0


def _add_game_date_flags(parser):
    parser.add_argument(
        "--date", default=None,
        help="Keep only games whose kickoff falls on this YYYY-MM-DD in --tz. Omit to leave every game.",
    )
    parser.add_argument(
        "--tz", default=DEFAULT_TZ,
        help=f"Timezone for --date. Default {DEFAULT_TZ}.",
    )


def build_parser():
    parser = argparse.ArgumentParser(prog="nfl-advisor", description="Weekly NFL ratings operations.")
    sub = parser.add_subparsers(dest="command", required=True)

    rerate = sub.add_parser("rerate", help="Refit team ratings, base home, and the totals shade.")
    rerate.add_argument("--games", default=str(FIXTURES / "completed_games.json"))
    rerate.add_argument("--schedule", default=str(FIXTURES / "completed_schedule.json"))
    rerate.add_argument("--summaries", default=None, help="Directory of ESPN summaries for finals missing from --games.")
    rerate.add_argument("--box", default=str(FIXTURES / "box_pass.json"))
    rerate.add_argument("--factors", default=str(FIXTURES / "factors_by_game.json"))
    rerate.add_argument("--qvals", default=str(FIXTURES / "qvals.json"))
    rerate.add_argument("--teams", default=str(ROOT / "teams.json"))
    rerate.add_argument("--starters", default=str(PUBLISHED / "ratings.json"))
    rerate.add_argument("--no-home-prior", action="store_true")
    rerate.add_argument("--out")
    rerate.set_defaults(func=_cmd_rerate)

    board = sub.add_parser("board", help="Build one slate board from the lines supplied for this run.")
    board.add_argument("--week", type=int, required=True)
    board.add_argument("--lines", required=True)
    board.add_argument("--seen-at", default=None, help="Required when --lines is an undated scoreboard snapshot.")
    board.add_argument("--ratings", default=str(PUBLISHED / "ratings.json"))
    board.add_argument("--qvals", default=str(FIXTURES / "qvals.json"))
    board.add_argument("--injuries", default=None)
    board.add_argument("--data-dir", default=str(ROOT), help="Season files used when a line does not include sit_home_pts. Weather is read from the cache only.")
    _add_game_date_flags(board)
    board.add_argument("--out")
    board.set_defaults(func=_cmd_board)

    grade = sub.add_parser("grade", help="Grade the pick log from finals and closing lines.")
    grade.add_argument("--picks", default=str(PUBLISHED / "picks.json"))
    grade.add_argument(
        "--finals", action="append", required=True,
        help="Finals JSON. Repeat to merge weeks; a later file wins on the same event id. "
             "Already-graded picks with no final keep their recorded result.",
    )
    grade.add_argument("--closes", default=None)
    grade.add_argument("--out")
    grade.set_defaults(func=_cmd_grade)

    sync = sub.add_parser("sync-check", help="Fail if the page, ratings, and pick log disagree.")
    sync.add_argument(
        "--page", default=str(PUBLISHED / "page_after.tsx"),
        help="Page source. A relative path is resolved from the process working directory. "
             "bin/nfl cds into the repo first, so pass an absolute path when the caller used another directory.",
    )
    sync.add_argument("--ratings", default=str(PUBLISHED / "ratings.json"))
    sync.add_argument("--picks", default=str(PUBLISHED / "picks.json"))
    sync.add_argument("--teams", default=str(ROOT / "teams.json"))
    sync.add_argument("--out")
    sync.set_defaults(func=_cmd_sync)

    draft = sub.add_parser("draft", help="Save a board as a draft. Does not write the pick log.")
    draft.add_argument("--board", required=True)
    draft.add_argument(
        "--manual-adjust", action="append", default=[], metavar="ID:spread|total:PTS:REASON",
        help="Judgment-call change. Example: 401873111:total:-1:16 mph wind, gusts to 27",
    )
    draft.add_argument(
        "--weather-adj", action="append", default=[], metavar="ID:PTS:REASON",
        help="Weather total cut, a sub-case of --manual-adjust. Example: 401873123:-1.5:NWS rain",
    )
    draft.add_argument("--not-for-log", action="store_true")
    draft.add_argument("--reason", default=None)
    _add_game_date_flags(draft)
    draft.add_argument("--out")
    draft.set_defaults(func=_cmd_draft)

    promote = sub.add_parser("promote", help="Write a draft's leans into the pick log, only before kickoff.")
    promote.add_argument("--draft", required=True)
    promote.add_argument("--picks", default=str(PUBLISHED / "picks.json"))
    promote.add_argument("--now", required=True, help="ISO timestamp the promote is running at.")
    promote.add_argument("--logged-at", default=None)
    _add_game_date_flags(promote)
    promote.add_argument("--out")
    promote.set_defaults(func=_cmd_promote)

    fetch = sub.add_parser("fetch", help="Fetch lines, results, weather, and injuries for one week.")
    fetch.add_argument("--week", type=int, required=True)
    fetch.add_argument("--for", dest="purpose", required=True, choices=["board", "results", "all"],
                       help="board: lines, weather, injuries. results: finals, closes, games, boxes. all: both.")
    fetch.add_argument("--out-dir", required=True, help="Season-data directory. Paths inside it are fixed.")
    fetch.add_argument("--season", type=int, default=2026)
    fetch.add_argument("--season-type", type=int, default=2)
    fetch.add_argument("--venues", default=str(ROOT / "venues.json"))
    fetch.add_argument("--data-dir", default=None, help="Season directory with wk files, venues.json, and data/config/factors.json.")
    fetch.add_argument("--ratings-for-factors", default=None, help="Ratings whose overalls and starters feed the new week's situational factors.")
    fetch.add_argument("--factors", default=None, help="Season factors file to update. Only this week's event ids are replaced.")
    fetch.add_argument("--games", default=None, help="Existing rerate games file to update by id. results/all only.")
    fetch.add_argument("--schedule", default=None, help="Existing rerate schedule file to update by id.")
    fetch.add_argument("--box", default=None, help="Existing passing-box file to update by id.")
    fetch.add_argument("--now", default=None, help="ISO timestamp. Defaults to the current time.")
    fetch.add_argument("--timeout", type=float, default=20)
    fetch.add_argument("--attempts", type=int, default=3)
    fetch.add_argument("--out", help="Also write the manifest JSON here. The files always go to --out-dir.")
    fetch.set_defaults(func=_cmd_fetch)

    page = sub.add_parser("page-update", help="Print an updated Page snapshot. Does not write ratings, picks, or the input Page.")
    page.add_argument("--page", required=True)
    page.add_argument("--ratings", required=True)
    page.add_argument("--picks", required=True)
    page.add_argument("--grade", required=True, help="grade output JSON. Its model_record sets the record marker; its rows fill Pending cells.")
    page.add_argument("--summary", default=None, help="Optional replacement for the Page summary attribute.")
    page.add_argument("--replacements", default=None, help="Optional JSON list of {old, new} exact prose edits.")
    page.add_argument("--out", help="Write the snapshot here instead of stdout. Refuses ratings.json, picks.json, and the input --page path.")
    page.set_defaults(func=_cmd_page)

    alert = sub.add_parser("late-alert", help="Flag implied-number moves of 1.0 point or more.")
    alert.add_argument("--board", required=True)
    alert.add_argument("--updates", required=True)
    alert.add_argument("--qvals", default=str(FIXTURES / "qvals.json"))
    alert.add_argument("--out")
    alert.set_defaults(func=_cmd_alert)

    verify = sub.add_parser(
        "verify",
        help="Check claims against evidence with TypeSafe Jev. Does not use the MCP connector.",
    )
    verify.add_argument("--input", help="JSON file with claims and evidence. Reads stdin when omitted.")
    verify.add_argument("--claims", help="Claims JSON file, JSON string, or one claim. Overrides --input claims.")
    verify.add_argument("--evidence", help="Evidence JSON file, JSON string, or one evidence document.")
    verify.add_argument(
        "--auto-accept", type=float, default=None,
        help=f"Confidence at or above this stands as auto. Default {DEFAULT_AUTO_ACCEPT}.",
    )
    verify.add_argument("--model", default="jev-latest")
    verify.add_argument("--timeout", type=float, default=60)
    verify.add_argument("--attempts", type=int, default=3)
    verify.add_argument(
        "--out",
        help="Write the JSON here instead of stdout. Refuses ratings.json, picks.json, and Page snapshots.",
    )
    verify.set_defaults(func=_cmd_verify)

    verify_input = sub.add_parser(
        "verify-input",
        help="Build verify --input JSON from board, lines, injuries, and weather. Offline.",
    )
    verify_input.add_argument("--board", required=True, help="Board JSON from nfl board.")
    verify_input.add_argument("--lines", required=True, help="Stamped lines JSON from fetch.")
    verify_input.add_argument("--injuries", default=None, help="Fetched injuries JSON. Optional.")
    verify_input.add_argument(
        "--weather", default=None,
        help="Weather directory of <espn id>.json files, or one JSON object keyed by event id.",
    )
    _add_game_date_flags(verify_input)
    verify_input.add_argument(
        "--out",
        help="Write the JSON here instead of stdout. Refuses ratings.json, picks.json, and Page snapshots.",
    )
    verify_input.set_defaults(func=_cmd_verify_input)

    markets = sub.add_parser(
        "markets",
        help="Compare board numbers to public Kalshi and Polymarket prices. Read-only.",
    )
    markets.add_argument("--board", required=True, help="Board JSON from nfl board.")
    _add_game_date_flags(markets)
    markets.add_argument("--margin-sd", type=float, default=DEFAULT_MARGIN_SD,
                         help="Normal fallback SD for margins when a ladder is thinner than 3 rungs.")
    markets.add_argument("--total-sd", type=float, default=DEFAULT_TOTAL_SD,
                         help="Normal fallback SD for totals when a ladder is thinner than 3 rungs.")
    markets.add_argument("--timeout", type=float, default=20)
    markets.add_argument("--attempts", type=int, default=3)
    markets.add_argument(
        "--text", action="store_true",
        help="Print the compact comparison table. JSON still goes to --out or stdout when --text is omitted.",
    )
    markets.add_argument(
        "--out",
        help="Write the markets JSON here instead of stdout. Refuses ratings.json, picks.json, and Page snapshots.",
    )
    markets.set_defaults(func=_cmd_markets)

    export = sub.add_parser(
        "export-feed",
        help="Write ratings.json and picks.json in the football-feed/v1 dashboard format.",
    )
    export.add_argument("--ratings", required=True, help="Source ratings.json.")
    export.add_argument("--picks", required=True, help="Source pick log picks.json.")
    export.add_argument("--out-dir", required=True, help="Directory for the feed ratings.json and picks.json.")
    export.add_argument(
        "--now", default=None,
        help="ISO timestamp for updated_at. Naive and Z times convert to America/Los_Angeles. "
             "Defaults to the current Pacific time.",
    )
    export.set_defaults(func=_cmd_export_feed)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "board" and args.week is None:
            raise OpsError("board needs --week")
        return args.func(args)
    except OpsError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
