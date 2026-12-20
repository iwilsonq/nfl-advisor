"""Bye-week and off-MNF situational factors."""

import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from nfl_advisor.situational import Situational

ROOT = Path(__file__).resolve().parents[1]
MNF_IDS = {
    "off_mnf_home_home",
    "off_mnf_home_away",
    "off_mnf_away_home",
    "off_mnf_away_away",
}
RATINGS = {"DAL": 0.3, "LAR": 4.5, "SEA": 3.0, "NYG": -1.0, "JAX": 1.0, "HOU": 2.0, "PIT": 1.5, "BAL": 3.2, "WSH": -0.4, "PHI": 5.0, "GB": 2.0, "ARI": 0.5}


def items_for(factors, team):
    return [item for item in factors["items"] if item["team"] == team]


def ids_for(factors, team):
    return {item["id"] for item in items_for(factors, team)}


def engine():
    return Situational(data_dir=str(ROOT), fetch_weather=False)


def kick(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def test_dal_week15_after_mnf_and_bye_gets_bye_not_off_mnf():
    """Week 13 MNF at SEA, Week 14 bye, Week 15 Sunday at LAR. Span is under 13 days."""
    last = kick("2026-12-08T01:15Z")
    now = kick("2026-12-20T21:25Z")
    elapsed = now - last
    assert elapsed.days == 12
    assert elapsed.total_seconds() / 86400 < 13.0

    factors = engine().game_factors("401873136", use_weather=False, ratings=RATINGS)
    assert factors["game"] == "DAL at LAR"
    dal = ids_for(factors, "DAL")
    assert "off_bye" in dal
    assert dal.isdisjoint(MNF_IDS)
    bye = next(item for item in items_for(factors, "DAL") if item["id"] == "off_bye")
    assert bye["benefits"] == "away"
    assert bye["units"] == 6


def test_genuine_mnf_next_week_still_applies_off_mnf():
    jax = engine().game_factors("401873132", use_weather=False, ratings=RATINGS)
    assert jax["game"] == "JAX at HOU"
    jax_ids = ids_for(jax, "JAX")
    assert "off_mnf_home_away" in jax_ids
    assert "off_bye" not in jax_ids

    pit = engine().game_factors("401873128", use_weather=False, ratings=RATINGS)
    assert pit["game"] == "BAL at PIT"
    pit_ids = ids_for(pit, "PIT")
    assert "off_mnf_away_home" in pit_ids
    assert "off_bye" not in pit_ids


def test_wsh_mnf_then_bye_then_sunday_night_is_bye_without_off_mnf():
    factors = engine().game_factors("401873035", use_weather=False, ratings=RATINGS)
    assert factors["game"] == "PHI at WSH"
    wsh = ids_for(factors, "WSH")
    assert "off_bye" in wsh
    assert wsh.isdisjoint(MNF_IDS)
    # PHI played MNF the week before with no bye, so the short-rest penalty stays.
    assert "off_mnf_home_away" in ids_for(factors, "PHI")
    assert "off_bye" not in ids_for(factors, "PHI")


def test_thanksgiving_after_bye_gets_off_bye_despite_ten_day_span():
    last_lar = kick("2026-11-15T21:05Z")
    thanksgiving = kick("2026-11-26T01:00Z")
    assert (thanksgiving - last_lar).days == 10

    factors = engine().game_factors("401873079", use_weather=False, ratings=RATINGS)
    assert factors["game"] == "GB at LAR"
    assert "off_bye" in ids_for(factors, "LAR")
    assert "off_bye" in ids_for(factors, "GB")
    assert ids_for(factors, "LAR").isdisjoint(MNF_IDS)
    assert ids_for(factors, "GB").isdisjoint(MNF_IDS)


def test_sunday_bye_without_mnf_still_gets_off_bye():
    factors = engine().game_factors("401873135", use_weather=False, ratings=RATINGS)
    assert "off_bye" in ids_for(factors, "ARI")
    assert ids_for(factors, "ARI").isdisjoint(MNF_IDS)


def _event(eid, date, home, away, venue, home_score=24, away_score=17):
    return {
        "id": eid,
        "date": date,
        "status": {"type": {"name": "STATUS_FINAL", "detail": "Final"}},
        "competitions": [{
            "neutralSite": False,
            "venue": {"id": venue},
            "competitors": [
                {"homeAway": "home", "team": {"abbreviation": home}, "score": str(home_score)},
                {"homeAway": "away", "team": {"abbreviation": away}, "score": str(away_score)},
            ],
        }],
    }


def _write_week(path, events):
    path.write_text(json.dumps({
        "leagues": [{"season": {"type": {"type": 2}}}],
        "events": events,
    }))


@pytest.fixture
def mnf_bye_season(tmp_path):
    """DAL plays Week 2 MNF at LAR, sits Week 3, then returns in Week 4."""
    shutil.copy(ROOT / "venues.json", tmp_path / "venues.json")
    cfg = tmp_path / "data" / "config"
    cfg.mkdir(parents=True)
    shutil.copy(ROOT / "data" / "config" / "factors.json", cfg / "factors.json")
    _write_week(tmp_path / "wk1.json", [
        _event("w1-dal", "2026-09-13T17:00Z", "DAL", "NYG", "3687"),
        _event("w1-lar", "2026-09-13T20:25Z", "LAR", "SEA", "7065"),
    ])
    _write_week(tmp_path / "wk2.json", [
        _event("w2-mnf", "2026-09-22T00:15Z", "LAR", "DAL", "7065"),
        _event("w2-nyg", "2026-09-20T17:00Z", "NYG", "SEA", "3839"),
    ])
    _write_week(tmp_path / "wk3.json", [
        _event("w3-lar", "2026-09-27T20:25Z", "LAR", "NYG", "7065"),
        _event("w3-sea", "2026-09-27T17:00Z", "SEA", "NYG", "3673"),
    ])
    return tmp_path


@pytest.mark.parametrize("eid, date, label", [
    ("w4-early", "2026-10-04T17:00Z", "Sunday 1:00 PM ET"),
    ("w4-late", "2026-10-04T20:25Z", "Sunday 4:25 PM ET"),
    ("w4-snf", "2026-10-05T00:20Z", "Sunday night"),
    ("w4-sat", "2026-10-03T20:05Z", "Saturday"),
    ("w4-thu", "2026-10-02T00:15Z", "Thursday night"),
])
def test_mnf_bye_then_short_return_is_bye_not_off_mnf(mnf_bye_season, eid, date, label):
    _write_week(mnf_bye_season / "wk4.json", [
        _event(eid, date, "DAL", "NYG", "3687"),
        _event("w4-lar", "2026-10-04T20:25Z", "LAR", "SEA", "7065"),
    ])
    sit = Situational(data_dir=str(mnf_bye_season), fetch_weather=False)
    last = sit.by_id["w2-mnf"]["kick"]
    now = sit.by_id[eid]["kick"]
    # Early, late, Saturday, and Thursday returns are under 13 days.
    # Sunday night after a Monday game can clear 13 days; the bye still
    # has to suppress the off-MNF penalty.
    if label != "Sunday night":
        assert (now - last).total_seconds() / 86400 < 13.0, label

    factors = sit.game_factors(eid, use_weather=False, ratings=RATINGS)
    dal = ids_for(factors, "DAL")
    assert "off_bye" in dal, label
    assert dal.isdisjoint(MNF_IDS), label


def test_synthetic_mnf_then_next_sunday_still_off_mnf(mnf_bye_season):
    """Same MNF, but DAL plays the next week with no bye."""
    _write_week(mnf_bye_season / "wk3.json", [
        _event("w3-dal", "2026-09-27T17:00Z", "DAL", "NYG", "3687"),
        _event("w3-lar", "2026-09-27T20:25Z", "LAR", "SEA", "7065"),
    ])
    sit = Situational(data_dir=str(mnf_bye_season), fetch_weather=False)
    factors = sit.game_factors("w3-dal", use_weather=False, ratings=RATINGS)
    dal = ids_for(factors, "DAL")
    assert "off_mnf_away_home" in dal
    assert "off_bye" not in dal
