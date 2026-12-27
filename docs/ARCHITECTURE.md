# Architecture

## Overview

A single FastAPI app serves both the JSON API (`/api/*`) and the static frontend. Every external
integration sits behind a service module with a fallback, so the app runs end to end with no API keys.

| Concern | Primary | Fallback |
|---|---|---|
| Destination search | LLM with web search (`services/ai.py`) | Offline recommender (`services/vibe_engine.py`) |
| Itineraries | LLM | Template builder (`services/itinerary.py`) |
| Hotels / guides | Google Places API (New) | OpenStreetMap Overpass (several mirrors) |
| Fares | Travelpayouts Data API | Deep links to flight search sites |
| Map | Google Maps JS | Leaflet + OSM tiles |
| Weather | Open-Meteo | none needed (keyless) |
| Exchange rates | open.er-api.com | Frankfurter (ECB rates) |
| Visa rules | Passport Index dataset, cached in `data/` for 30 days | stale cached copy |
| Travel advisories | US State Department feed, cached 6 h | shown as unavailable |

## Destination search

**Offline recommender.** The description is mapped to tags with a synonym table and word-boundary
regexes (`"cafés"` → `cafe`, but `"season"` does not match `sea`). Each curated destination is scored:

```
vibe match × 50 + month fit × 25 + crowd fit × 12 + budget fit × 8 + quieter-twin bonus × 20
```

Off-season months get an extra penalty, so results stay seasonally sensible.

**LLM search.** The model is given a server-side web search tool and a `submit_destinations` tool
with a strict JSON schema. The loop runs until the model calls the submit tool, which guarantees
structured output. The system prompt requires a majority of lesser-known picks, respects month and
budget, and excludes places under travel advisories. API errors fall back to the offline results.

## Data model

```
User ──< Trip ──< TripStop    (ordered by position; stores the destination record and itinerary as JSON)
     │        ├─< Expense     (paid_by and split_between reference Trip.members)
     └──────< TripMember >──┘ (collaborators: user_id + trip_id, unique together)
```

SQLite via SQLModel. Tables are created at startup, and `add_missing_columns()` adds new nullable
columns to existing databases, so older local databases keep working without a migration tool.

## Auth

- Passwords: salted scrypt (`n=2^14, r=8, p=1`), compared in constant time.
- Sessions: a signed (itsdangerous) `HttpOnly`, `SameSite=Lax` cookie holding the user id.
- Every trip route resolves the trip through `load_trip()`. The owner and collaborators get the trip;
  anyone else gets 404, so trip ids can't be probed. Deleting, sharing and managing collaborators
  pass `owner_only=True` and return 403 for collaborators.
- Share links use a random `token_urlsafe(16)`; the public view omits notes and expenses.

## Route optimisation

Haversine distances, then nearest neighbour from the fixed first stop, improved with 2-opt until no
reversal shortens the path. This is near-optimal for typical trip sizes (under ~15 stops) and runs instantly.

## Expenses

Each expense is split equally across `split_between`. Balance = paid − share. Settle-up greedily
matches the largest debtor with the largest creditor, which needs at most *n − 1* payments.

## Currencies

Each expense stores its original amount and currency plus the `rate` used to convert it into the
trip currency at the time it was logged, so totals don't drift as markets move. Changing the trip
currency re-converts every expense from its original amount. Planned costs come from destination
data in USD and are converted when the trip is read.

## Visas and advisories

The Passport Index CSV maps (passport, destination) to a value such as `90` (visa-free days),
`e-visa`, `visa on arrival` or `visa required`, which `describe_requirement()` turns into a label and
a category for colour-coding. Advisory titles are parsed for the country name and level (1–4); a few
names are aliased to match the destination data.

## Offline / installable

`manifest.json` and `sw.js` make the site installable. The service worker is network-first for
static files and for `/api/trips*` and `/api/auth/me`, falling back to the cache when offline. Other
API responses are never cached, and the trip cache is deleted on sign-out.

## Weather

Climate is the mean of the same month over the last three years from the Open-Meteo archive
(fetched concurrently), summarised as average high/low, rainy days and rainfall. A daily forecast is
added when the trip starts within 16 days.

## Frontend

Plain JavaScript modules with no build step. `app.js` handles search, results and the destination
drawer; `trips.js` handles accounts, trips, collaborators and the visa tab, routed by URL hash (`#trips`, `#trip/<id>`,
`?shared=<token>`). Every API response that modifies a trip returns the full trip, and the UI
re-renders from it. All external text is HTML-escaped before rendering.

## Testing

`tests/conftest.py` points the app at a temporary database and disables the LLM. Tests cover the
recommender, data integrity, auth, trip ownership and collaborator permissions, ordering, route
optimisation, expenses, currency conversion and settle-up, schema upgrades, share links, visas and
advisories, and weather. External HTTP calls are replaced with fixed data.
