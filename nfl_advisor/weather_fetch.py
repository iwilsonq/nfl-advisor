"""Kickoff-hour weather for outdoor stadiums.

Open-Meteo supplies the cache numbers when it answers, because that is the
shape the existing weather files use (temperature, precip mm/h, snow, wind).
A 429, or any other Open-Meteo failure, is recorded and the cache is filled
from the NWS hourly forecast instead. Neither failure is fatal.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from nfl_advisor.errors import OpsError
from nfl_advisor.http_client import NWS_UA

NWS_ACCEPT = "application/geo+json"
# Six local hours starting one hour before kickoff. An 8:15 PM ET kickoff is 7 PM–1 AM ET.
QPF_WINDOW_HOURS = 6
# A gap of this many millimetres between the NWS window total and the Open-Meteo
# rate times that window is a disagreement, not a number to pick.
QPF_DISAGREE_MM = 2.0


def indoor(venue):
    return bool(venue.get("indoor") or venue.get("indoor_override"))


def points_url(lat, lon):
    return f"https://api.weather.gov/points/{float(lat):.4f},{float(lon):.4f}"


def open_meteo_url(lat, lon, kickoff, now):
    day = kickoff.astimezone(timezone.utc).date()
    params = urlencode({
        "latitude": f"{float(lat):.4f}",
        "longitude": f"{float(lon):.4f}",
        "start_date": str(day),
        "end_date": str(day + timedelta(days=1)),
        "hourly": "temperature_2m,precipitation,snowfall,wind_speed_10m,wind_gusts_10m",
        "temperature_unit": "fahrenheit",
        "wind_speed_unit": "mph",
        "timezone": "UTC",
    })
    base = "https://api.open-meteo.com/v1/forecast"
    if kickoff < now - timedelta(days=6):
        base = "https://archive-api.open-meteo.com/v1/archive"
    return base + "?" + params


def kickoff_hour(kickoff):
    moment = kickoff.astimezone(timezone.utc)
    return moment.replace(minute=0, second=0, microsecond=0)


def _mph(text):
    if not text:
        return None
    numbers = re.findall(r"\d+(?:\.\d+)?", str(text))
    if not numbers:
        return None
    return float(numbers[0])


def _nws_period(payload, hour):
    for period in ((payload.get("properties") or {}).get("periods") or []):
        start = period.get("startTime")
        if not start:
            continue
        moment = datetime.fromisoformat(start)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        moment = moment.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        if moment == hour:
            return period
    return None


def cache_from_nws(payload, hour, source_url, fetched_at):
    period = _nws_period(payload, hour)
    if period is None or period.get("temperature") is None:
        return None
    temp = float(period["temperature"])
    unit = str(period.get("temperatureUnit") or "F")
    if unit.upper().startswith("C"):
        temp = temp * 9.0 / 5.0 + 32.0
    return {
        "temp_f": temp,
        "precip_mm_h": None,
        "snow_cm": None,
        "wind_mph": _mph(period.get("windSpeed")),
        "gust_mph": _mph(period.get("windGust")),
        "source": source_url,
        "source_url": source_url,
        "kind": "forecast",
        "fetched_at": fetched_at,
    }


def cache_from_open_meteo(payload, hour, source_url, fetched_at):
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    stamp = hour.strftime("%Y-%m-%dT%H:%M")
    if stamp not in times:
        return None
    index = times.index(stamp)
    temps = hourly.get("temperature_2m") or []
    if index >= len(temps) or temps[index] is None:
        return None
    window = slice(index, index + 3)

    def _series(name, how):
        values = (hourly.get(name) or [])[window]
        if not values or any(value is None for value in values):
            return None
        if how == "mean":
            return sum(values) / len(values)
        return sum(values)

    winds = hourly.get("wind_speed_10m") or []
    gusts = hourly.get("wind_gusts_10m") or []
    return {
        "temp_f": temps[index],
        "precip_mm_h": _series("precipitation", "mean"),
        "snow_cm": _series("snowfall", "sum"),
        "wind_mph": None if index >= len(winds) else winds[index],
        "gust_mph": None if index >= len(gusts) else gusts[index],
        "source": source_url,
        "source_url": source_url,
        "kind": "forecast",
        "fetched_at": fetched_at,
    }


def qpf_window(kickoff, tz_name):
    """Local clock window: one hour before kickoff, floored, for six hours."""
    zone = ZoneInfo(tz_name) if tz_name else timezone.utc
    local = kickoff.astimezone(zone)
    start = (local - timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    return start, start + timedelta(hours=QPF_WINDOW_HOURS)


def _parse_valid_time(text):
    if not text or "/" not in str(text):
        return None
    start_text, duration = str(text).split("/", 1)
    start = datetime.fromisoformat(start_text)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?", duration)
    if not match:
        return None
    hours = int(match.group(1) or 0) + int(match.group(2) or 0) / 60.0
    if hours <= 0:
        hours = 1
    return start, start + timedelta(hours=hours)


def _qpf_scale(uom):
    unit = str(uom or "wmoUnit:mm")
    if unit.endswith(":mm"):
        return 1.0
    if unit.endswith(":m"):
        return 1000.0
    if "inch" in unit.lower():
        return 25.4
    return 1.0


def sum_qpf(payload, start, end):
    """Millimetres of quantitativePrecipitation overlapping [start, end)."""
    series = (payload.get("properties") or {}).get("quantitativePrecipitation") or {}
    scale = _qpf_scale(series.get("uom"))
    total = 0.0
    seen = False
    for item in series.get("values") or []:
        interval = _parse_valid_time(item.get("validTime"))
        if interval is None or item.get("value") is None:
            continue
        iv_start, iv_end = interval
        overlap_start = max(iv_start, start)
        overlap_end = min(iv_end, end)
        seconds = (overlap_end - overlap_start).total_seconds()
        duration = (iv_end - iv_start).total_seconds()
        if seconds <= 0 or duration <= 0:
            continue
        total += float(item["value"]) * scale * (seconds / duration)
        seen = True
    if not seen:
        return None
    return round(total, 2)


def precip_disagreement(open_meteo_mm_h, nws_qpf_mm, hours=QPF_WINDOW_HOURS):
    """Both numbers stay. A gap of QPF_DISAGREE_MM or more is flagged and not chosen."""
    if open_meteo_mm_h is None or nws_qpf_mm is None:
        return None
    open_meteo_window_mm = float(open_meteo_mm_h) * hours
    gap = abs(float(nws_qpf_mm) - open_meteo_window_mm)
    if gap < QPF_DISAGREE_MM:
        return None
    return {
        "open_meteo_mm_h": float(open_meteo_mm_h),
        "open_meteo_window_mm": round(open_meteo_window_mm, 2),
        "nws_qpf_mm": float(nws_qpf_mm),
        "window_hours": hours,
        "gap_mm": round(gap, 2),
        "note": "Open-Meteo rate and NWS gridpoint total disagree; neither number is dropped",
    }


def fetch_game_weather(client, venue, kickoff, now, fetched_at, prior_precip_mm_h=None):
    """Return (cache or None, notes). cache is what board reads for an outdoor game."""
    if indoor(venue):
        return {
            "indoor": True,
            "source": "venues.json",
            "source_url": None,
            "kind": "indoor",
            "fetched_at": fetched_at,
        }, [], []
    if "lat" not in venue or "lon" not in venue:
        return None, ["venue has no coordinates"], []
    hour = kickoff_hour(kickoff)
    notes = []
    raw = []
    headers = {"User-Agent": NWS_UA, "Accept": NWS_ACCEPT}
    nws_cache = None
    hourly_url = None
    grid_url = None
    points_body = {}
    try:
        points = client.get(points_url(venue["lat"], venue["lon"]), headers)
        client.pause()
        raw.append({"name": "nws-points", "url": points.url, "status": points.status, "body": points.body})
        points_body = json.loads(points.body)
        props = points_body.get("properties") or {}
        hourly_url = props.get("forecastHourly")
        grid_url = props.get("forecastGridData")
        if not hourly_url:
            notes.append("NWS points response has no forecastHourly")
        else:
            hourly = client.get(hourly_url, headers)
            client.pause()
            raw.append({"name": "nws-hourly", "url": hourly.url, "status": hourly.status, "body": hourly.body})
            nws_cache = cache_from_nws(json.loads(hourly.body), hour, hourly_url, fetched_at)
            if nws_cache is None:
                notes.append("NWS hourly forecast has no period at the kickoff hour")
        if not grid_url:
            notes.append("NWS points response has no forecastGridData")
    except (OpsError, json.JSONDecodeError, ValueError) as exc:
        notes.append(f"NWS failed: {exc}")

    qpf_mm = None
    window = None
    if grid_url:
        try:
            grid = client.get(grid_url, headers)
            client.pause()
            raw.append({"name": "nws-grid", "url": grid.url, "status": grid.status, "body": grid.body})
            window = qpf_window(kickoff, venue.get("tz"))
            qpf_mm = sum_qpf(json.loads(grid.body), *window)
            if qpf_mm is None:
                notes.append("NWS gridpoint has no quantitative precipitation in the game window")
        except (OpsError, json.JSONDecodeError, ValueError) as exc:
            notes.append(f"NWS gridpoint QPF failed: {exc}")

    meteo_url = open_meteo_url(venue["lat"], venue["lon"], kickoff, now)
    meteo_cache = None
    meteo_status = None
    try:
        meteo = client.get(meteo_url, {"User-Agent": NWS_UA, "Accept": "application/json"})
        client.pause()
        meteo_status = meteo.status
        raw.append({"name": "open-meteo", "url": meteo.url, "status": meteo.status, "body": meteo.body})
        if meteo.status == 429:
            notes.append("Open-Meteo returned 429; using NWS only")
        elif meteo.status >= 400:
            notes.append(f"Open-Meteo returned {meteo.status}; using NWS only")
        else:
            meteo_cache = cache_from_open_meteo(json.loads(meteo.body), hour, meteo_url, fetched_at)
            if meteo_cache is None:
                notes.append("Open-Meteo has no value at the kickoff hour")
    except (OpsError, json.JSONDecodeError, ValueError) as exc:
        notes.append(f"Open-Meteo failed: {exc}")

    open_meteo_rate = None
    open_meteo_rate_url = meteo_url
    open_meteo_from_cache = False
    if meteo_cache is not None and meteo_cache.get("precip_mm_h") is not None:
        open_meteo_rate = meteo_cache["precip_mm_h"]
    elif meteo_status == 429 and prior_precip_mm_h is not None:
        open_meteo_rate = prior_precip_mm_h
        open_meteo_rate_url = "cached weather file"
        open_meteo_from_cache = True
        notes.append(
            f"Open-Meteo returned 429; cached precip {prior_precip_mm_h} mm/h is kept for the comparison"
        )

    disagreement = precip_disagreement(open_meteo_rate, qpf_mm)
    if disagreement is not None:
        notes.append(disagreement["note"])

    if meteo_cache is not None:
        chosen = meteo_cache
        chosen["open_meteo_status"] = meteo_status
        if hourly_url:
            chosen["nws_source_url"] = hourly_url
    elif nws_cache is not None:
        chosen = nws_cache
        chosen["open_meteo_status"] = meteo_status
        chosen["open_meteo_degraded"] = True
        chosen["degraded_to"] = "nws"
        chosen["open_meteo_url"] = meteo_url
    elif qpf_mm is not None or open_meteo_rate is not None:
        chosen = {
            "temp_f": None,
            "precip_mm_h": open_meteo_rate,
            "snow_cm": None,
            "wind_mph": None,
            "gust_mph": None,
            "source": grid_url or open_meteo_rate_url,
            "source_url": grid_url or open_meteo_rate_url,
            "kind": "forecast",
            "fetched_at": fetched_at,
            "open_meteo_status": meteo_status,
            "open_meteo_degraded": meteo_status == 429,
        }
    else:
        chosen = None
    if chosen is not None:
        chosen["open_meteo_precip_mm_h"] = open_meteo_rate
        chosen["open_meteo_precip_source_url"] = None if open_meteo_rate is None else open_meteo_rate_url
        chosen["open_meteo_precip_from_cache"] = open_meteo_from_cache
        chosen["open_meteo_fetched_at"] = None if open_meteo_rate is None else fetched_at
        chosen["nws_qpf_mm"] = qpf_mm
        chosen["nws_qpf_source_url"] = None if qpf_mm is None else grid_url
        chosen["nws_qpf_fetched_at"] = None if qpf_mm is None else fetched_at
        if window is not None:
            chosen["nws_qpf_window"] = {"start": window[0].isoformat(), "end": window[1].isoformat()}
        chosen["precip_disagreement"] = disagreement
    return chosen, notes, raw
