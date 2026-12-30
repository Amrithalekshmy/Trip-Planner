# Wanderwise

[![Tests](https://github.com/Amrithalekshmy/Trip-Planner/actions/workflows/tests.yml/badge.svg)](https://github.com/Amrithalekshmy/Trip-Planner/actions/workflows/tests.yml)

A travel planner that starts from how you want a trip to *feel* rather than from a destination.
Describe it in plain words ("misty mountains, cosy cafés, no crowds" or "like Santorini but quieter")
and it suggests places that fit, favouring lesser-known spots that are in season for your travel month.
From there you can check stays, flights, local guides and weather, then save everything as a multi-stop trip.

![Search](docs/screenshots/home.png)

## Features

**Discover**
- Free-text "vibe" search, backed by an LLM with live web search, or an offline recommender over 74 curated destinations when no API key is configured
- Hidden-gem slider (popular ↔ off the beaten path) and quieter alternatives to crowded places
- Month-aware ranking with a 12-month season strip on every result
- Map view (Google Maps, falls back to OpenStreetMap)

**Plan**
- Stays grouped by budget / mid-range / luxury with pre-filled booking links
- Cheapest fares for your month and a month-by-month price comparison
- Local guides and tour offices near each destination
- Day-by-day itineraries, budget estimator, typical weather and 16-day forecast
- Visa requirements for your passport and current travel-advisory levels for every country on the route

**Travel**
- Accounts and saved multi-stop trips with per-stop dates
- Invite friends by email to plan a trip together
- One-click route optimisation for the shortest order of stops
- Shared expenses in any currency, converted to the trip currency, with settle-up ("who owes whom")
- Read-only share links and private trip notes
- Installable on your phone, with saved trips available offline

![Results](docs/screenshots/results.png)
![Trip](docs/screenshots/trip.png)

## Tech stack

- **Backend:** Python, FastAPI, SQLModel (SQLite), httpx
- **Frontend:** HTML, CSS and vanilla JavaScript (no build step), Leaflet / Google Maps JS
- **APIs:** Anthropic (LLM + web search), Google Places (New), Travelpayouts, Open-Meteo, OpenStreetMap Overpass,
  ExchangeRate-API, US State Department travel advisories
- **Data:** [Passport Index dataset](https://github.com/ilyankou/passport-index-dataset) for visa rules
- **Tests:** pytest

## Getting started

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
cp .env.example .env                 # optional: add API keys
uvicorn backend.main:app --reload
```

Open http://127.0.0.1:8000. Interactive API docs are at `/docs`.

Run the tests with `python -m pytest -q`.

### Configuration

Every integration is optional. Without a key, the app falls back to a free alternative.

| Variable | Used for | Fallback |
|---|---|---|
| `ANTHROPIC_API_KEY` | LLM destination search and itineraries | Offline recommender and template itineraries |
| `GOOGLE_MAPS_API_KEY` | Map, hotels and guides (Maps JS + Places API New) | Leaflet + OpenStreetMap |
| `TRAVELPAYOUTS_TOKEN` | Cached fares by day and month | Pre-filled Google Flights / Skyscanner links |
| `SECRET_KEY` | Signing session cookies | Generated into `data/secret.key` |
| `COOKIE_SECURE` | Set to `true` when served over HTTPS | `false` |

Restrict the Google key by HTTP referrer, since the Maps JavaScript API runs in the browser.

## Deployment

`render.yaml` deploys the app to [Render](https://render.com) as a free web service:

1. Create a free PostgreSQL database (e.g. on [Neon](https://neon.tech)) and copy its connection string.
2. In Render, choose **New → Blueprint**, pick this repository and paste the connection string as `DATABASE_URL`.
3. Optional API keys can be added later under the service's **Environment** settings.

Free instances sleep when idle, so the first request after a while takes up to a minute.

## Project structure

```
backend/
  main.py            discovery, hotels, flights, guides and weather endpoints
  routers/           auth and trip endpoints
  services/          recommender, LLM client, places, flights, routing, expenses,
                     currency, visas & advisories, weather
  data/              curated destinations
  models.py, db.py   database tables and session
  auth.py            password hashing and sessions
frontend/            index.html, styles.css, app.js, trips.js, sw.js (offline), manifest.json
tests/
docs/ARCHITECTURE.md
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for design notes.

## License

MIT
