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

from nfl_advisor.errors import OpsError
from nfl_advisor.http_client import NWS_UA

NWS_ACCEPT = "application/geo+json"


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


def fetch_game_weather(client, venue, kickoff, now, fetched_at):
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
    try:
        points = client.get(points_url(venue["lat"], venue["lon"]), headers)
        client.pause()
        raw.append({"name": "nws-points", "url": points.url, "status": points.status, "body": points.body})
        body = json.loads(points.body)
        hourly_url = (body.get("properties") or {}).get("forecastHourly")
        if not hourly_url:
            notes.append("NWS points response has no forecastHourly")
        else:
            hourly = client.get(hourly_url, headers)
            client.pause()
            raw.append({"name": "nws-hourly", "url": hourly.url, "status": hourly.status, "body": hourly.body})
            nws_cache = cache_from_nws(json.loads(hourly.body), hour, hourly_url, fetched_at)
            if nws_cache is None:
                notes.append("NWS hourly forecast has no period at the kickoff hour")
    except (OpsError, json.JSONDecodeError, ValueError) as exc:
        notes.append(f"NWS failed: {exc}")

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

    if meteo_cache is not None:
        meteo_cache["open_meteo_status"] = meteo_status
        if hourly_url:
            meteo_cache["nws_source_url"] = hourly_url
        return meteo_cache, notes, raw
    if nws_cache is not None:
        nws_cache["open_meteo_status"] = meteo_status
        nws_cache["open_meteo_degraded"] = True
        nws_cache["degraded_to"] = "nws"
        nws_cache["open_meteo_url"] = meteo_url
        return nws_cache, notes, raw
    return None, notes, raw
