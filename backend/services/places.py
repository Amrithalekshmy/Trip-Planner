"""
Hotels and local guides near a destination.

Primary source: Google Places API (New) - Text Search. Needs GOOGLE_MAPS_API_KEY.
Fallback:       OpenStreetMap via the free Overpass API (no key needed).

We search in three price bands so the user always sees options from
hostels and guesthouses up to luxury resorts.
"""
from urllib.parse import quote_plus

import httpx

from backend import config

PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
# Public Overpass servers are free but sometimes slow, so we try several in turn.
OVERPASS_URLS = [
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
]
HEADERS = {"User-Agent": "trip-planner-app/0.1"}

FIELD_MASK = ",".join([
    "places.id", "places.displayName", "places.formattedAddress", "places.location",
    "places.rating", "places.userRatingCount", "places.priceLevel", "places.googleMapsUri",
    "places.websiteUri", "places.primaryTypeDisplayName",
])

PRICE_LEVEL_TIER = {
    "PRICE_LEVEL_FREE": "budget",
    "PRICE_LEVEL_INEXPENSIVE": "budget",
    "PRICE_LEVEL_MODERATE": "mid",
    "PRICE_LEVEL_EXPENSIVE": "luxury",
    "PRICE_LEVEL_VERY_EXPENSIVE": "luxury",
}

HOTEL_QUERIES = {
    "budget": "hostels guesthouses and budget hotels in {name}",
    "mid": "boutique and mid-range hotels in {name}",
    "luxury": "luxury hotels and resorts in {name}",
}


async def _google_text_search(query: str, lat: float, lng: float, included_type: str | None = None,
                              radius: float = 30000, limit: int = 8) -> list[dict]:
    body = {
        "textQuery": query,
        "pageSize": limit,
        "locationBias": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": radius}},
    }
    if included_type:
        body["includedType"] = included_type
    headers = {"X-Goog-Api-Key": config.GOOGLE_MAPS_API_KEY, "X-Goog-FieldMask": FIELD_MASK}
    async with httpx.AsyncClient(timeout=20) as http:
        r = await http.post(PLACES_URL, json=body, headers=headers)
        r.raise_for_status()
        return r.json().get("places", [])


def _from_google(p: dict, tier_hint: str) -> dict:
    return {
        "id": p.get("id"),
        "name": p.get("displayName", {}).get("text", "Unknown"),
        "address": p.get("formattedAddress", ""),
        "lat": p.get("location", {}).get("latitude"),
        "lng": p.get("location", {}).get("longitude"),
        "rating": p.get("rating"),
        "reviews": p.get("userRatingCount"),
        "type": p.get("primaryTypeDisplayName", {}).get("text", ""),
        "tier": PRICE_LEVEL_TIER.get(p.get("priceLevel", ""), tier_hint),
        "maps_url": p.get("googleMapsUri"),
        "website": p.get("websiteUri"),
        "source": "google",
    }


async def _overpass(lat: float, lng: float, tags: list[tuple[str, str]], radius: int = 15000, limit: int = 60) -> list[dict]:
    parts = "".join(f'nwr["{k}"="{v}"](around:{radius},{lat},{lng});' for k, v in tags)
    q = f"[out:json][timeout:20];({parts});out center {limit};"
    last_error: Exception = httpx.HTTPError("no Overpass server reachable")
    async with httpx.AsyncClient(timeout=15, headers=HEADERS) as http:
        for url in OVERPASS_URLS:
            try:
                r = await http.post(url, data={"data": q})
                r.raise_for_status()
                return r.json().get("elements", [])
            except (httpx.HTTPError, ValueError) as e:  # ValueError = server returned HTML, not JSON
                last_error = e if isinstance(e, httpx.HTTPError) else httpx.HTTPError(str(e))
    raise last_error


def _osm_point(el: dict) -> tuple[float | None, float | None]:
    if "lat" in el:
        return el["lat"], el["lon"]
    c = el.get("center", {})
    return c.get("lat"), c.get("lon")


def booking_links(name: str, country: str, checkin: str | None, checkout: str | None, adults: int) -> dict:
    q = quote_plus(f"{name}, {country}")
    dates = f"&checkin={checkin}&checkout={checkout}" if checkin and checkout else ""
    return {
        "Booking.com": f"https://www.booking.com/searchresults.html?ss={q}{dates}&group_adults={adults}",
        "Google Hotels": f"https://www.google.com/travel/search?q={quote_plus('hotels in ' + name + ' ' + country)}",
        "Airbnb": f"https://www.airbnb.com/s/{quote_plus(name + ', ' + country)}/homes?adults={adults}"
                  + (f"&checkin={checkin}&checkout={checkout}" if checkin and checkout else ""),
        "Hostelworld": f"https://www.google.com/search?q={quote_plus('hostelworld ' + name)}",
    }


async def find_hotels(name: str, country: str, lat: float, lng: float,
                      checkin: str | None = None, checkout: str | None = None, adults: int = 2) -> dict:
    hotels: list[dict] = []
    source = "none"
    note = None

    if config.GOOGLE_MAPS_API_KEY:
        try:
            seen = set()
            for tier, tmpl in HOTEL_QUERIES.items():
                for p in await _google_text_search(tmpl.format(name=f"{name}, {country}"), lat, lng, "lodging"):
                    if p.get("id") in seen:
                        continue
                    seen.add(p.get("id"))
                    hotels.append(_from_google(p, tier))
            source = "google"
        except httpx.HTTPError as e:
            note = f"Google Places failed ({e.__class__.__name__}); showing OpenStreetMap data instead."

    if not hotels:
        try:
            els = await _overpass(lat, lng, [("tourism", "hotel"), ("tourism", "hostel"),
                                             ("tourism", "guest_house"), ("tourism", "motel"),
                                             ("tourism", "chalet"), ("tourism", "apartment")])
            for el in els:
                t = el.get("tags", {})
                if not t.get("name"):
                    continue
                kind = t.get("tourism", "")
                stars = t.get("stars", "")
                if kind in ("hostel", "guest_house", "motel"):
                    tier = "budget"
                elif stars[:1].isdigit() and int(stars[:1]) >= 4:
                    tier = "luxury"
                else:
                    tier = "mid"
                plat, plng = _osm_point(el)
                hotels.append({
                    "id": f"osm-{el['type']}-{el['id']}",
                    "name": t["name"],
                    "address": ", ".join(x for x in [t.get("addr:street"), t.get("addr:city")] if x),
                    "lat": plat, "lng": plng,
                    "rating": None, "reviews": None,
                    "type": kind.replace("_", " ").title() + (f" · {stars}★" if stars else ""),
                    "tier": tier,
                    "maps_url": f"https://www.google.com/maps/search/?api=1&query={quote_plus(t['name'] + ' ' + name)}",
                    "website": t.get("website"),
                    "source": "openstreetmap",
                })
            source = "openstreetmap"
        except httpx.HTTPError as e:
            note = (note or "") + f" OpenStreetMap lookup failed ({e.__class__.__name__})."

    links = booking_links(name, country, checkin, checkout, adults)
    for h in hotels:
        h["book_url"] = (f"https://www.booking.com/searchresults.html?ss={quote_plus(h['name'] + ', ' + name)}"
                         + (f"&checkin={checkin}&checkout={checkout}" if checkin and checkout else "")
                         + f"&group_adults={adults}")

    by_tier = {t: [h for h in hotels if h["tier"] == t] for t in ("budget", "mid", "luxury")}
    for t in by_tier:
        by_tier[t].sort(key=lambda h: (h["rating"] or 0, h["reviews"] or 0), reverse=True)
    return {"source": source, "note": note, "tiers": by_tier, "search_links": links}


async def find_guides(name: str, country: str, lat: float, lng: float) -> dict:
    guides: list[dict] = []
    source = "none"
    if config.GOOGLE_MAPS_API_KEY:
        try:
            seen = set()
            for q in (f"licensed tour guide in {name}, {country}", f"local tour operator in {name}, {country}"):
                for p in await _google_text_search(q, lat, lng, limit=6):
                    if p.get("id") not in seen:
                        seen.add(p.get("id"))
                        guides.append(_from_google(p, "mid"))
            source = "google"
        except httpx.HTTPError:
            guides = []
    if not guides:
        try:
            els = await _overpass(lat, lng, [("tourism", "information"), ("office", "guide"),
                                             ("office", "travel_agent"), ("shop", "travel_agency")], radius=20000, limit=25)
            for el in els:
                t = el.get("tags", {})
                if not t.get("name"):
                    continue
                plat, plng = _osm_point(el)
                guides.append({
                    "id": f"osm-{el['type']}-{el['id']}",
                    "name": t["name"],
                    "address": t.get("addr:street", ""),
                    "lat": plat, "lng": plng, "rating": None, "reviews": None,
                    "type": (t.get("information") or t.get("office") or t.get("shop") or "info").replace("_", " ").title(),
                    "maps_url": f"https://www.google.com/maps/search/?api=1&query={quote_plus(t['name'] + ' ' + name)}",
                    "website": t.get("website"), "phone": t.get("phone"),
                    "source": "openstreetmap",
                })
            source = "openstreetmap"
        except httpx.HTTPError:
            pass

    q = quote_plus(f"{name} {country}")
    platforms = {
        "GetYourGuide": f"https://www.getyourguide.com/s/?q={q}",
        "Viator": f"https://www.viator.com/searchResults/all?text={q}",
        "Airbnb Experiences": f"https://www.airbnb.com/s/{quote_plus(name + ', ' + country)}/experiences",
        "Tour guides on Google Maps": f"https://www.google.com/maps/search/tour+guide+near+{q}",
        "Official tourism board": f"https://www.google.com/search?q={quote_plus('official tourism board licensed guides ' + name + ' ' + country)}",
    }
    tips = [
        "Prefer guides licensed by the national or regional tourism board. Ask to see the licence card.",
        "For treks, wildlife parks, caves and border areas, a registered guide or permit is often mandatory.",
        "Book through your guesthouse or the local tourist information office for fair local rates.",
        "Agree on price, duration, what's included and group size before you start.",
    ]
    return {"source": source, "guides": guides[:12], "platforms": platforms, "tips": tips}
