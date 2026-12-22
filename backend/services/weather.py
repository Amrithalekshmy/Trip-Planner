"""
Weather from Open-Meteo (free, no API key).

- climate(): what a given month is *usually* like, averaged over the last 3 years
  of real measurements (historical weather archive). Good for planning months ahead.
- forecast(): day-by-day forecast, only possible up to 16 days ahead.
"""
import asyncio
import calendar
from datetime import date, timedelta

import httpx

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
DAILY = "temperature_2m_max,temperature_2m_min,precipitation_sum"

# WMO weather codes -> short text + emoji (subset that covers all main groups)
WMO = {0: ("Clear", "☀️"), 1: ("Mostly clear", "🌤"), 2: ("Partly cloudy", "⛅"), 3: ("Cloudy", "☁️"),
       45: ("Fog", "🌫"), 48: ("Fog", "🌫"), 51: ("Drizzle", "🌦"), 53: ("Drizzle", "🌦"), 55: ("Drizzle", "🌦"),
       61: ("Rain", "🌧"), 63: ("Rain", "🌧"), 65: ("Heavy rain", "🌧"), 71: ("Snow", "🌨"), 73: ("Snow", "🌨"),
       75: ("Heavy snow", "❄️"), 80: ("Showers", "🌦"), 81: ("Showers", "🌧"), 82: ("Heavy showers", "⛈"),
       95: ("Thunderstorm", "⛈"), 96: ("Thunderstorm", "⛈"), 99: ("Thunderstorm", "⛈")}


async def _get(url: str, params: dict) -> dict:
    async with httpx.AsyncClient(timeout=20) as http:
        r = await http.get(url, params=params)
        r.raise_for_status()
        return r.json()


def _month_range(year: int, month: int) -> tuple[str, str]:
    last = calendar.monthrange(year, month)[1]
    return f"{year}-{month:02d}-01", f"{year}-{month:02d}-{last}"


def summarize_climate(daily_sets: list[dict]) -> dict | None:
    highs, lows, rain, rainy_days, months = [], [], [], 0, 0
    for d in daily_sets:
        tmax = [x for x in d.get("temperature_2m_max", []) if x is not None]
        tmin = [x for x in d.get("temperature_2m_min", []) if x is not None]
        prcp = [x for x in d.get("precipitation_sum", []) if x is not None]
        if not tmax:
            continue
        months += 1
        highs += tmax
        lows += tmin
        rain += prcp
        rainy_days += sum(1 for x in prcp if x >= 1.0)
    if not months:
        return None
    avg_high = sum(highs) / len(highs)
    avg_low = sum(lows) / len(lows) if lows else None
    rainy = rainy_days / months
    return {
        "avg_high_c": round(avg_high, 1),
        "avg_low_c": round(avg_low, 1) if avg_low is not None else None,
        "rainy_days": round(rainy, 1),
        "rain_mm_month": round(sum(rain) / months, 0),
        "verdict": verdict(avg_high, rainy),
        "years": months,
    }


def verdict(avg_high: float, rainy_days: float) -> str:
    if avg_high < 0:
        feel = "Freezing: proper winter gear"
    elif avg_high < 10:
        feel = "Cold: warm layers needed"
    elif avg_high < 18:
        feel = "Cool and fresh"
    elif avg_high < 26:
        feel = "Pleasantly warm"
    elif avg_high < 32:
        feel = "Hot"
    else:
        feel = "Very hot: plan around midday heat"
    if rainy_days >= 15:
        wet = "very rainy (monsoon/wet season likely)"
    elif rainy_days >= 8:
        wet = "showers fairly often"
    elif rainy_days >= 3:
        wet = "occasional rain"
    else:
        wet = "mostly dry"
    return f"{feel}, {wet}."


async def climate(lat: float, lng: float, month: int) -> dict | None:
    today = date.today()
    # the last 3 complete occurrences of this month
    years = []
    y = today.year if (month < today.month) else today.year - 1
    while len(years) < 3:
        years.append(y)
        y -= 1
    tasks = []
    for yr in years:
        start, end = _month_range(yr, month)
        tasks.append(_get(ARCHIVE_URL, {"latitude": lat, "longitude": lng, "start_date": start,
                                        "end_date": end, "daily": DAILY, "timezone": "auto"}))
    results = await asyncio.gather(*tasks, return_exceptions=True)
    daily_sets = [r.get("daily", {}) for r in results if isinstance(r, dict)]
    return summarize_climate(daily_sets)


async def forecast(lat: float, lng: float, start: date, days: int) -> list[dict]:
    today = date.today()
    if start > today + timedelta(days=15):
        return []
    data = await _get(FORECAST_URL, {"latitude": lat, "longitude": lng, "timezone": "auto",
                                     "daily": DAILY + ",weather_code,precipitation_probability_max",
                                     "forecast_days": 16})
    d = data.get("daily", {})
    out = []
    for i, day in enumerate(d.get("time", [])):
        dd = date.fromisoformat(day)
        if start <= dd < start + timedelta(days=days):
            code = (d.get("weather_code") or [None] * 99)[i]
            text, icon = WMO.get(code, ("", "🌡"))
            out.append({"date": day, "high_c": d["temperature_2m_max"][i], "low_c": d["temperature_2m_min"][i],
                        "rain_mm": d["precipitation_sum"][i],
                        "rain_chance": (d.get("precipitation_probability_max") or [None] * 99)[i],
                        "summary": text, "icon": icon})
    return out
