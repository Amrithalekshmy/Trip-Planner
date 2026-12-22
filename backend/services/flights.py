"""
Flights: find the cheapest days to fly in a month, and compare months.

Live prices: Travelpayouts (Aviasales) Data API, free with a token. Prices
are cached from real searches made in the last few days, so they are
indicative. Always confirm on the booking site.
Without a token we still return deep links that open Google Flights,
Skyscanner and Aviasales already filled in for that route and month.
"""
from datetime import date
from urllib.parse import quote_plus

import httpx

from backend import config
from backend.data.destinations import MONTH_NAMES

TP_BASE = "https://api.travelpayouts.com/aviasales/v3"
AUTOCOMPLETE = "https://autocomplete.travelpayouts.com/places2"


async def resolve_iata(text: str) -> dict | None:
    """'New Delhi' -> {'code': 'DEL', 'name': 'New Delhi', ...}. Free endpoint, no token needed."""
    text = (text or "").strip()
    if not text:
        return None
    if len(text) == 3 and text.isalpha():
        return {"code": text.upper(), "name": text.upper(), "country": ""}
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.get(AUTOCOMPLETE, params={"term": text, "locale": "en", "types[]": ["city", "airport"]})
            r.raise_for_status()
            items = r.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not items:
        return None
    it = items[0]
    return {"code": it.get("code"), "name": it.get("name"), "country": it.get("country_name", "")}


def target_month_string(month: int) -> str:
    """Next occurrence of that month as YYYY-MM (this year if still ahead, else next year)."""
    today = date.today()
    year = today.year if month >= today.month else today.year + 1
    return f"{year}-{month:02d}"


def deep_links(origin: str, dest: str, month: int | None) -> dict:
    mname = MONTH_NAMES[month - 1] if month else ""
    gq = f"Flights from {origin} to {dest}" + (f" in {mname}" if mname else "")
    yymm = target_month_string(month)[2:].replace("-", "") if month else ""
    return {
        "Google Flights": f"https://www.google.com/travel/flights?q={quote_plus(gq)}",
        "Skyscanner (whole month)": f"https://www.skyscanner.net/transport/flights/{origin.lower()}/{dest.lower()}/{yymm}/",
    }


async def _tp_get(path: str, params: dict) -> dict:
    params = {**params, "token": config.TRAVELPAYOUTS_TOKEN}
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.get(f"{TP_BASE}/{path}", params=params)
        r.raise_for_status()
        return r.json()


def _ticket(t: dict) -> dict:
    link = t.get("link")
    if link and config.TRAVELPAYOUTS_MARKER:
        link += ("&" if "?" in link else "?") + f"marker={config.TRAVELPAYOUTS_MARKER}"
    return {
        "price": t.get("price"),
        "airline": t.get("airline"),
        "flight_number": t.get("flight_number"),
        "departure_at": t.get("departure_at"),
        "return_at": t.get("return_at"),
        "transfers": t.get("transfers"),
        "duration_min": t.get("duration") or t.get("duration_to"),
        "book_url": f"https://www.aviasales.com{link}" if link else None,
    }


async def search(origin_text: str, dest_iata: str, month: int | None, currency: str = "usd") -> dict:
    origin = await resolve_iata(origin_text)
    out = {
        "origin": origin,
        "destination": dest_iata,
        "month": MONTH_NAMES[month - 1] if month else None,
        "live": False,
        "cheapest": [],
        "by_month": [],
        "links": {},
        "note": None,
        "currency": currency.upper(),
    }
    if not origin or not origin.get("code"):
        out["note"] = "Couldn't recognise the departure city. Try an airport code like DEL, LHR or JFK."
        return out
    o = origin["code"]
    out["links"] = deep_links(o, dest_iata, month)

    if not config.TRAVELPAYOUTS_TOKEN:
        out["note"] = "Live fare data is off (no TRAVELPAYOUTS_TOKEN). The links open live searches for this route."
        return out

    try:
        params = {"origin": o, "destination": dest_iata, "sorting": "price", "currency": currency,
                  "limit": 10, "one_way": "false", "direct": "false"}
        if month:
            params["departure_at"] = target_month_string(month)
        data = await _tp_get("prices_for_dates", params)
        out["cheapest"] = [_ticket(t) for t in data.get("data", [])]
        out["live"] = True
    except httpx.HTTPError as e:
        out["note"] = f"Live fare lookup failed ({e.__class__.__name__}). Use the links below."

    # Month-by-month comparison: which month is cheapest to fly this route?
    try:
        data = await _tp_get("grouped_prices", {"origin": o, "destination": dest_iata,
                                                "currency": currency, "group_by": "month"})
        rows = data.get("data") or {}
        items = rows.items() if isinstance(rows, dict) else ((t.get("departure_at", "")[:7], t) for t in rows)
        for key, t in items:
            out["by_month"].append({"month": str(key)[:7], "price": t.get("price"), "airline": t.get("airline")})
        out["by_month"].sort(key=lambda x: x["month"])
    except (httpx.HTTPError, AttributeError):
        pass

    if out["live"] and not out["cheapest"]:
        out["note"] = "No cached fares for this exact route/month yet. Try the live search links, or a nearby airport."
    return out
