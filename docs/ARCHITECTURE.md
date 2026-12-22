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
User ──< Trip ──< TripStop   (ordered by position; stores the destination record and itinerary as JSON)
              └─< Expense    (paid_by and split_between reference Trip.members)
```

SQLite via SQLModel; tables are created at startup.

## Auth

- Passwords: salted scrypt (`n=2^14, r=8, p=1`), compared in constant time.
- Sessions: a signed (itsdangerous) `HttpOnly`, `SameSite=Lax` cookie holding the user id.
- Every trip route resolves the trip through `own_trip()`, which returns 404 for anyone but the owner.
- Share links use a random `token_urlsafe(16)`; the public view omits notes and expenses.

## Route optimisation

Haversine distances, then nearest neighbour from the fixed first stop, improved with 2-opt until no
reversal shortens the path. This is near-optimal for typical trip sizes (under ~15 stops) and runs instantly.

## Expenses

Each expense is split equally across `split_between`. Balance = paid − share. Settle-up greedily
matches the largest debtor with the largest creditor, which needs at most *n − 1* payments.

## Weather

Climate is the mean of the same month over the last three years from the Open-Meteo archive
(fetched concurrently), summarised as average high/low, rainy days and rainfall. A daily forecast is
added when the trip starts within 16 days.

## Frontend

Plain JavaScript modules with no build step. `app.js` handles search, results and the destination
drawer; `trips.js` handles accounts and trips, routed by URL hash (`#trips`, `#trip/<id>`,
`?shared=<token>`). Every API response that modifies a trip returns the full trip, and the UI
re-renders from it. All external text is HTML-escaped before rendering.

## Testing

`tests/conftest.py` points the app at a temporary database and disables the LLM. Tests cover the
recommender, data integrity, auth, trip ownership, ordering, route optimisation, expenses and
settle-up, share links, and weather (with the HTTP call mocked).
