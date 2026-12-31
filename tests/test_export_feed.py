"""Offline checks for football-feed/v1 export."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from nfl_advisor.cli import main
from nfl_advisor.errors import OpsError
from nfl_advisor.export_feed import (
    PICK_KEYS,
    PICKS_TOP_KEYS,
    PLAYER_KEYS,
    RATINGS_TOP_KEYS,
    TEAM_KEYS,
    export_feed,
    map_player_status,
)

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
NOW = "2026-12-31T12:00:00-08:00"
ISO_OFFSET = __import__("re").compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")


def load(path):
    return json.loads(Path(path).read_text())


def run_export(tmp_path, now=NOW):
    out = tmp_path / "feed"
    assert main([
        "export-feed",
        "--ratings", str(FIX / "ratings.json"),
        "--picks", str(FIX / "picks.json"),
        "--out-dir", str(out),
        "--now", now,
    ]) == 0
    return out, load(out / "ratings.json"), load(out / "picks.json")


def test_schema_shape_and_fixed_keys(tmp_path):
    _out, ratings, picks = run_export(tmp_path)
    assert list(ratings) == list(RATINGS_TOP_KEYS)
    assert list(picks) == list(PICKS_TOP_KEYS)
    assert ratings["schema"] == picks["schema"] == "football-feed/v1"
    assert ratings["league"] == picks["league"] == "nfl"
    assert ratings["updated_at"] == picks["updated_at"] == NOW
    assert ISO_OFFSET.match(ratings["updated_at"])
    forbidden = ("week13_board", "week14_board", "rerate_week14", "rerate_week15",
                 "rerate_week16", "notes", "prev_thu_dec3", "ian_own_bets")
    blob = json.dumps(ratings) + json.dumps(picks)
    for key in forbidden:
        assert f'"{key}"' not in blob
    assert len(ratings["teams"]) == 32
    keys = [team["key"] for team in ratings["teams"]]
    assert len(set(keys)) == 32
    sf = next(team for team in ratings["teams"] if team["key"] == "sf")
    assert list(sf) == list(TEAM_KEYS)
    assert sf["abbr"] == "SF"
    assert sf["group"] == "NFC West"
    assert sf["name"] == "San Francisco 49ers"
    assert isinstance(sf["overall"], float)
    assert isinstance(sf["offense"], float)
    assert isinstance(sf["defense"], float)
    assert sf["home_edge"] == 0.873
    assert ratings["players"]
    player = ratings["players"][0]
    assert list(player) == list(PLAYER_KEYS)
    assert player["status"] in {"active", "questionable", "out", "opted_out", "ir"}
    assert player["team"] in set(keys)
    assert isinstance(player["value"], float)
    for pick in picks["picks"]:
        assert list(pick) == list(PICK_KEYS)
        assert pick["market"] in {"spread", "total"}
        assert pick["status"] in {"open", "graded", "void"}
        assert pick["grade"] in {"W", "L", "P", None}
        assert isinstance(pick["reasons"], list)
        if pick["kickoff"]:
            assert ISO_OFFSET.match(pick["kickoff"])
        if pick["line_seen_at"]:
            assert ISO_OFFSET.match(pick["line_seen_at"])
        if pick["logged_at"]:
            assert ISO_OFFSET.match(pick["logged_at"])
        if pick["graded_at"]:
            assert ISO_OFFSET.match(pick["graded_at"])


def test_backfill_all_24_model_picks_and_record(tmp_path):
    _out, _ratings, picks = run_export(tmp_path)
    source = load(FIX / "picks.json")
    model = [row for row in source["picks"] if row.get("in_model_record") is not False]
    assert len(model) == 24
    assert len(picks["picks"]) == 24
    assert picks["record"] == {
        "ats": {"wins": 3, "losses": 8, "pushes": 1},
        "totals": {"wins": 8, "losses": 4, "pushes": 0},
        "open": 0,
    }
    ian_games = {row["game"] for row in source.get("ian_own_bets") or []}
    exported_games = {f"{row['away'].upper()} at {row['home'].upper()}" for row in picks["picks"]}
    # Ian's Week 13 SF at NYG is not a model lean.
    assert "sf at nyg" not in {row["game"].lower() for row in picks["picks"]}
    assert "SF at NYG" in ian_games
    mia = next(row for row in picks["picks"] if row["id"] == "2026-12-27-lac-mia-spread")
    assert mia["lean"] == "mia"
    assert mia["line"] == 4.5
    assert mia["rating_line"] == 1.1
    assert mia["gap"] == 3.4
    assert mia["result"] == "LAC 22, MIA 20"
    dog = next(row for row in picks["picks"] if row["id"] == "2026-12-06-mia-den-spread")
    assert dog["lean"] == "mia"
    assert dog["line"] == 16.5
    assert dog["rating_line"] == 13.0
    fav = next(row for row in picks["picks"] if row["id"] == "2026-12-06-wsh-ten-spread")
    assert fav["lean"] == "wsh"
    assert fav["line"] == -3.5
    total = next(row for row in picks["picks"] if row["id"] == "2026-12-06-det-atl-total")
    assert total["lean"] == "under"
    assert total["line"] == 53.5
    assert total["rating_line"] == 49.6
    both = [row for row in picks["picks"] if row["away"] == "nyg" and row["home"] == "sea"]
    assert {row["market"] for row in both} == {"spread", "total"}
    assert exported_games  # model games exported


def test_stable_ids_across_runs(tmp_path):
    first = tmp_path / "one"
    second = tmp_path / "two"
    for dest in (first, second):
        export_feed(FIX / "ratings.json", FIX / "picks.json", dest, now=NOW)
    ids_a = [row["id"] for row in load(first / "picks.json")["picks"]]
    ids_b = [row["id"] for row in load(second / "picks.json")["picks"]]
    assert ids_a == ids_b
    assert len(ids_a) == len(set(ids_a)) == 24
    export_feed(FIX / "ratings.json", FIX / "picks.json", first, now="2026-12-31T20:00:00Z")
    ids_c = [row["id"] for row in load(first / "picks.json")["picks"]]
    assert ids_c == ids_a
    assert load(first / "picks.json")["updated_at"] == "2026-12-31T12:00:00-08:00"


def test_atomic_write_replaces_from_same_folder(tmp_path, monkeypatch):
    out = tmp_path / "feed"
    export_feed(FIX / "ratings.json", FIX / "picks.json", out, now=NOW)
    original = (out / "picks.json").read_text()
    seen = {}

    real_replace = os.replace

    def tracking_replace(src, dst):
        seen["src"] = Path(src)
        seen["dst"] = Path(dst)
        assert Path(src).parent == Path(dst).parent
        assert Path(dst).read_text() == original or Path(dst).name == "ratings.json"
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", tracking_replace)
    export_feed(FIX / "ratings.json", FIX / "picks.json", out, now="2026-12-31T13:00:00-08:00")
    assert seen["src"].parent == out
    leftovers = list(out.glob("*.tmp")) + list(out.glob(".*.tmp"))
    assert leftovers == []
    assert load(out / "picks.json")["updated_at"] == "2026-12-31T13:00:00-08:00"

    def boom(src, dst):
        raise OSError("replace failed")

    before = (out / "ratings.json").read_text()
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        export_feed(FIX / "ratings.json", FIX / "picks.json", out, now="2026-12-31T14:00:00-08:00")
    assert (out / "ratings.json").read_text() == before


def test_written_files_are_readable_or_keep_existing_mode(tmp_path):
    out = tmp_path / "feed"
    export_feed(FIX / "ratings.json", FIX / "picks.json", out, now=NOW)
    for name in ("ratings.json", "picks.json"):
        mode = (out / name).stat().st_mode & 0o777
        assert mode == 0o644, f"{name} mode {oct(mode)} is not 0644"

    (out / "ratings.json").chmod(0o664)
    (out / "picks.json").chmod(0o640)
    export_feed(FIX / "ratings.json", FIX / "picks.json", out, now="2026-12-31T13:00:00-08:00")
    assert (out / "ratings.json").stat().st_mode & 0o777 == 0o664
    assert (out / "picks.json").stat().st_mode & 0o777 == 0o640


def test_refuses_out_dir_that_would_overwrite_sources(tmp_path):
    ratings = tmp_path / "ratings.json"
    picks = tmp_path / "picks.json"
    ratings.write_text((FIX / "ratings.json").read_text())
    picks.write_text((FIX / "picks.json").read_text())
    before_r = ratings.read_text()
    before_p = picks.read_text()
    assert main([
        "export-feed",
        "--ratings", str(ratings),
        "--picks", str(picks),
        "--out-dir", str(tmp_path),
        "--now", NOW,
    ]) == 1
    assert ratings.read_text() == before_r
    assert picks.read_text() == before_p


def test_record_mismatch_fails_loudly(tmp_path):
    picks = load(FIX / "picks.json")
    picks["record"]["ats"]["w"] = 99
    bad = tmp_path / "picks.json"
    bad.write_text(json.dumps(picks))
    with pytest.raises(OpsError) as caught:
        export_feed(FIX / "ratings.json", bad, tmp_path / "feed", now=NOW)
    assert "does not match" in str(caught.value)


def test_player_status_mapping_is_conservative():
    assert map_player_status("Active") == "active"
    assert map_player_status("Active; started Week 16 at DAL") == "active"
    assert map_player_status("Questionable (hamstring)") == "questionable"
    assert map_player_status("Out (fractured fibula); will not return Week 17") == "out"
    assert map_player_status("Injured Reserve (season)") == "ir"
    assert map_player_status("Doubtful") == "questionable"
    assert map_player_status("Not on ESPN injury list; status unconfirmed") == "questionable"
    assert map_player_status("something unexpected") == "questionable"
