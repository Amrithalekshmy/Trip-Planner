"""Visa requirements by passport and government travel advisories.

- Visa rules: Passport Index open dataset (github.com/ilyankou/passport-index-dataset, MIT),
  downloaded once and cached in data/ for 30 days.
- Advisories: US State Department travel advisory feed, cached in memory for 6 hours.
  Levels are written for US citizens but are a useful general safety signal.
"""
import csv
import io
import re
import time

import httpx

from backend import config

PASSPORT_CSV_URL = ("https://raw.githubusercontent.com/ilyankou/passport-index-dataset/"
                    "master/passport-index-tidy-iso2.csv")
ADVISORY_URL = "https://cadataapi.state.gov/api/TravelAdvisories"
PASSPORT_CACHE = config.ROOT / "data" / "passport-index.csv"
PASSPORT_MAX_AGE = 30 * 24 * 60 * 60
ADVISORY_MAX_AGE = 6 * 60 * 60

COUNTRY_CODES = {
    "Albania": "AL", "Argentina": "AR", "Australia": "AU", "Austria": "AT", "Bangladesh": "BD",
    "Belgium": "BE", "Bhutan": "BT", "Bolivia": "BO", "Brazil": "BR", "Bulgaria": "BG", "Cambodia": "KH",
    "Canada": "CA", "Cape Verde": "CV", "Chile": "CL", "China": "CN", "Colombia": "CO", "Croatia": "HR",
    "Czechia": "CZ", "Denmark": "DK", "Egypt": "EG", "Estonia": "EE", "Ethiopia": "ET", "Fiji": "FJ",
    "Finland": "FI", "France": "FR", "Georgia": "GE", "Germany": "DE", "Ghana": "GH", "Greece": "GR",
    "Guatemala": "GT", "Hong Kong": "HK", "Hungary": "HU", "Iceland": "IS", "India": "IN",
    "Indonesia": "ID", "Iran": "IR", "Ireland": "IE", "Israel": "IL", "Italy": "IT", "Japan": "JP",
    "Jordan": "JO", "Kazakhstan": "KZ", "Kenya": "KE", "Kyrgyzstan": "KG", "Laos": "LA", "Latvia": "LV",
    "Lithuania": "LT", "Madagascar": "MG", "Malaysia": "MY", "Maldives": "MV", "Mexico": "MX",
    "Mongolia": "MN", "Montenegro": "ME", "Morocco": "MA", "Namibia": "NA", "Nepal": "NP",
    "Netherlands": "NL", "New Zealand": "NZ", "Nigeria": "NG", "Norway": "NO", "Oman": "OM",
    "Pakistan": "PK", "Peru": "PE", "Philippines": "PH", "Poland": "PL", "Portugal": "PT", "Qatar": "QA",
    "Romania": "RO", "Russia": "RU", "Rwanda": "RW", "São Tomé and Príncipe": "ST", "Saudi Arabia": "SA",
    "Serbia": "RS", "Singapore": "SG", "Slovenia": "SI", "South Africa": "ZA", "South Korea": "KR",
    "Spain": "ES", "Sri Lanka": "LK", "Sweden": "SE", "Switzerland": "CH", "Taiwan": "TW",
    "Tanzania": "TZ", "Thailand": "TH", "Turkey": "TR", "Uganda": "UG", "Ukraine": "UA",
    "United Arab Emirates": "AE", "United Kingdom": "GB", "United States": "US", "Uzbekistan": "UZ",
    "Vietnam": "VN",
}
CODE_TO_NAME = {v: k for k, v in COUNTRY_CODES.items()}

# advisory feed names that differ from ours
ADVISORY_ALIASES = {"Cabo Verde": "Cape Verde", "The Kyrgyz Republic": "Kyrgyzstan"}

ADVISORY_LEVELS = {1: "Exercise normal precautions", 2: "Exercise increased caution",
                   3: "Reconsider travel", 4: "Do not travel"}

_visa: dict[tuple[str, str], str] | None = None
_advisories: tuple[float, dict[str, dict]] | None = None


class SourceUnavailable(Exception):
    pass


# ---------- visas ----------
def _load_passport_csv() -> str:
    fresh = PASSPORT_CACHE.exists() and time.time() - PASSPORT_CACHE.stat().st_mtime < PASSPORT_MAX_AGE
    if fresh:
        return PASSPORT_CACHE.read_text(encoding="utf-8")
    try:
        r = httpx.get(PASSPORT_CSV_URL, timeout=20)
        r.raise_for_status()
    except httpx.HTTPError as e:
        if PASSPORT_CACHE.exists():  # stale copy is better than nothing
            return PASSPORT_CACHE.read_text(encoding="utf-8")
        raise SourceUnavailable("Visa data is unavailable right now.") from e
    PASSPORT_CACHE.parent.mkdir(parents=True, exist_ok=True)
    PASSPORT_CACHE.write_text(r.text, encoding="utf-8")
    return r.text


def parse_visa_csv(text: str) -> dict[tuple[str, str], str]:
    return {(row["Passport"], row["Destination"]): row["Requirement"].strip().lower()
            for row in csv.DictReader(io.StringIO(text))}


def describe_requirement(req: str) -> dict:
    """Turn a dataset value ('90', 'e-visa', '-1', ...) into a label and a simple category."""
    if req == "-1":
        return {"label": "Your own country", "kind": "home"}
    if req.isdigit():
        return {"label": f"Visa-free for {req} days", "kind": "free", "days": int(req)}
    return {
        "visa free": {"label": "Visa-free", "kind": "free"},
        "visa on arrival": {"label": "Visa on arrival", "kind": "easy"},
        "e-visa": {"label": "e-Visa (apply online before you go)", "kind": "easy"},
        "eta": {"label": "Electronic travel authorisation (apply online)", "kind": "easy"},
        "visa required": {"label": "Visa required (apply at an embassy)", "kind": "required"},
        "no admission": {"label": "Entry not allowed", "kind": "blocked"},
    }.get(req, {"label": req.capitalize(), "kind": "unknown"})


def visa_for(passport: str, country: str) -> dict | None:
    global _visa
    code = COUNTRY_CODES.get(country)
    if not code:
        return None
    if _visa is None:
        _visa = parse_visa_csv(_load_passport_csv())
    req = _visa.get((passport.upper(), code))
    return describe_requirement(req) if req else None


# ---------- advisories ----------
def parse_advisories(items: list[dict]) -> dict[str, dict]:
    out = {}
    for x in items:
        title = x.get("Title", "")
        name = re.split(r"\s+-\s+Level", title)[0].replace(" Travel Advisory", "").strip()
        name = ADVISORY_ALIASES.get(name, name)
        level = re.search(r"Level (\d)", title)
        if not level:
            continue
        lvl = int(level.group(1))
        out[name] = {"level": lvl, "label": ADVISORY_LEVELS.get(lvl, ""), "link": x.get("Link"),
                     "updated": (x.get("Updated") or x.get("Published") or "")[:10]}
    return out


def advisory_for(country: str) -> dict | None:
    global _advisories
    if _advisories is None or time.time() - _advisories[0] > ADVISORY_MAX_AGE:
        try:
            r = httpx.get(ADVISORY_URL, timeout=20)
            r.raise_for_status()
            _advisories = (time.time(), parse_advisories(r.json()))
        except (httpx.HTTPError, ValueError) as e:
            if _advisories is None:
                raise SourceUnavailable("Travel advisories are unavailable right now.") from e
    return _advisories[1].get(country)


def lookup(passport: str, countries: list[str]) -> dict:
    """Visa + advisory for each country. A source that's down gives None plus a note."""
    notes, result = [], []
    for country in dict.fromkeys(c.strip() for c in countries if c.strip()):
        item = {"country": country, "visa": None, "advisory": None}
        try:
            item["visa"] = visa_for(passport, country)
        except SourceUnavailable as e:
            notes.append(str(e))
        try:
            item["advisory"] = advisory_for(country)
        except SourceUnavailable as e:
            notes.append(str(e))
        result.append(item)
    return {"passport": passport.upper(), "countries": result, "notes": sorted(set(notes))}


def passports() -> list[dict]:
    return [{"code": code, "name": name} for name, code in sorted(COUNTRY_CODES.items())]
