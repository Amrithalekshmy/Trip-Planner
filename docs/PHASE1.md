# Phase 1: what was built and how it works

A walkthrough of how the project works, file by file.
Think of it as a restaurant: `main.py` is the menu, uvicorn is the kitchen.

---

## 1. The big picture

```
 Browser (frontend/)                       Server (backend/)                      Outside world
 ┌──────────────────────┐   fetch()        ┌───────────────────────┐   HTTP     ┌──────────────────────┐
 │ index.html  (layout) │ ───────────────► │ main.py (routes)      │ ─────────► │ AI model + web search│
 │ styles.css  (looks)  │  JSON requests   │  ├ vibe_engine.py      │            │ Google Places        │
 │ app.js      (logic)  │ ◄─────────────── │  ├ ai.py               │ ◄───────── │ OpenStreetMap        │
 │ map (Google/Leaflet) │  JSON responses  │  ├ places.py           │            │ Travelpayouts fares  │
 └──────────────────────┘                  │  ├ flights.py          │            └──────────────────────┘
                                           │  └ itinerary.py        │
                                           └───────────────────────┘
```

1. You type a vibe in the browser and press **Find my places**.
2. `app.js` sends it as JSON to `POST /api/discover`.
3. FastAPI (in `main.py`) checks the input with **pydantic** (e.g. month must be 1–12), then:
   - always runs the **offline vibe engine** (fast, free, no internet);
   - if the AI is configured, also asks the **AI model + web search** for fresh ideas.
4. The server returns JSON; `app.js` draws cards and map pins.
5. Clicking a card opens the drawer. Each tab (Plan, Stays, Flights, Guides, Budget) calls its own API route only when you open it. This is called *lazy loading*, and it saves money and time.

### Why one server serves both the API and the website
At the bottom of `main.py`:
```python
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
```
This makes FastAPI hand out `index.html`, `styles.css` and `app.js` too. One command
(`uvicorn backend.main:app --reload`) runs everything. It's mounted *last* so that
`/api/...` routes are matched first.

### Why every key is optional (graceful fallbacks)
A beginner project dies when it needs 4 paid accounts before it runs at all. So every live feature has a free fallback:

| Feature | With key | Without key |
|---|---|---|
| Vibe search | AI model + live web search | Curated engine (74 places) |
| Map | Google Maps | Leaflet + OpenStreetMap tiles |
| Hotels / guides | Google Places (ratings, price level) | OpenStreetMap via Overpass API |
| Flights | Travelpayouts cached fares | Pre-filled Google Flights / Skyscanner links |
| Itinerary | AI model, with current events | Template plan from the highlights |

---

## 2. Backend, file by file

### `backend/config.py`: settings
Reads `.env` with `python-dotenv`. Secrets never go in code or on GitHub (`.env` is in `.gitignore`;
`.env.example` is the template you *do* commit). `ai_available()` returns True if an API key
or an `ant auth login` profile exists.

### `backend/data/destinations.py`: the curated database
A Python list of 74 destinations, each made with the helper `D(...)`. Each place has:
- `vibes`: tags like `mountains`, `offbeat`, `cafe`
- `best_months` / `ok_months`: numbers 1–12
- `crowd`: 1 (empty) to 5 (packed)
- `cost`: rough USD per person per day for budget / mid / luxury
- `twin_of`: the famous place it's a quieter alternative to (Milos is the twin of Santorini)

`VIBE_SYNONYMS` maps everyday words to tags: "chill", "cosy", "peaceful" all become `relaxing`.
This is how a normal sentence gets *understood* without AI.

### `backend/services/vibe_engine.py`: the offline brain
`extract_vibes()` uses **regular expressions** with word boundaries, so "sea" matches
"sea view" but not "season". Plurals are allowed ("cafés" → `cafe`). The `tests/` folder caught
that bug.

`rank_destinations()` gives each place a score out of ~115:
```
score = vibe match  × 50   (what fraction of your vibes this place has)
      + month fit   × 25   (best month = 1.0, shoulder = 0.55, bad = 0 and −15 penalty)
      + crowd fit   × 12   (compares crowd level with your hidden-gem slider)
      + budget fit  × 8
      + twin bonus  × 20   (you said "like Santorini" and this is its twin)
```
Then it sorts and returns the top 9, each with a human-readable `why`.

### `backend/services/ai.py`: the AI part
This is the "check the internet" part. Two ideas to understand:

1. **Server tool `web_search`.** Anthropic's API runs the searches for the model. We just list the tool:
   `{"type": "web_search_20260318", "name": "web_search", "max_uses": 5}`.
2. **A custom "submit" tool with `strict: True`.** We describe the exact JSON shape we want
   (name, lat, lng, airport, best_months…). The model researches, then "calls" `submit_destinations`
   with data that is *guaranteed* to match that schema. No fragile text parsing.

The **agent loop** in `_run()`:
```
send request → model searches the web (maybe several times)
  ├─ got a submit_* tool call?    → return its data ✅
  ├─ stop_reason == "pause_turn"? → long search turn; send it back so it continues
  ├─ stop_reason == "refusal"?    → raise a friendly error
  └─ otherwise                    → remind it to call submit_*, loop (max 8 times)
```
Other settings worth knowing:
- `model="claude-opus-5-5"`: the default model ID (change with `AI_MODEL` in `.env`).
- `thinking={"type": "adaptive"}`: the model decides how much to think.
- `output_config={"effort": "medium"}`: depth/cost dial (low → max).
- `fallbacks="default"` with the `server-side-fallback-2026-07-01` beta: if a safety
  filter declines, the request is retried on a fallback model automatically.
- Errors are caught *specifically* (`AuthenticationError`, `RateLimitError`, …) so the user
  sees a useful message, and `main.py` falls back to the offline engine.

The system prompt gives the model the product's rule: **at least 4 of 6 picks must be
lesser-known**, avoid mass-tourism defaults, respect the month and budget, and skip places
under "do not travel" advisories.

### `backend/services/places.py`: hotels and guides
- **Google Places API (New) Text Search**: `POST https://places.googleapis.com/v1/places:searchText`.
  The `X-Goog-FieldMask` header lists only the fields we need (you pay per field tier).
  We search 3 times ("hostels…", "boutique…", "luxury…") so every price range shows up,
  then group by `priceLevel` (or by which search found it).
- **OpenStreetMap fallback**: the Overpass API with a query like
  `nwr["tourism"="hotel"](around:15000,lat,lng)`. Public Overpass servers can be slow,
  so the code tries 3 servers in turn. Hostels/guesthouses → budget, 4–5★ → luxury.
- **Booking**: every hotel gets a Booking.com link with your dates and guest count pre-filled.
  (Taking payments inside the app requires a commercial booking-API contract. See roadmap.)
- **Guides**: Google "licensed tour guide in X" / OSM tourist-info offices, plus links to
  GetYourGuide, Viator, Airbnb Experiences and the official tourism board, plus safety tips.

### `backend/services/flights.py`: fares
- `resolve_iata()` turns "Delhi" into `DEL` using the free Travelpayouts autocomplete.
- `prices_for_dates` (Aviasales Data API v3): cheapest round trips for that route and month.
- `grouped_prices` with `group_by=month`: lowest fare per month, which drives the
  "cheapest month to fly" bar chart.
- These are **cached** prices from real searches in the last few days, so they're indicative.
  The *View* button opens the live fare.
- Note: Amadeus closed its free self-service API in July 2026, which is why we use Travelpayouts.

### `backend/services/itinerary.py`: offline plan
Day 1 = arrive light, last day = depart, a free day in the middle of trips of 6+ days, and
one highlight per day in between.

### `backend/main.py`: the routes
| Method | Path | What it does |
|---|---|---|
| GET | `/api/health` | alive? which features are on? |
| GET | `/api/config` | Maps key for the browser (restrict it by referrer in Google Cloud!) |
| POST | `/api/discover` | vibe → destinations |
| POST | `/api/itinerary` | destination → day plan |
| GET | `/api/hotels` | stays grouped by price tier |
| GET | `/api/flights` | fares + links |
| GET | `/api/guides` | guides + platforms |
| GET | `/api/destinations` | the whole curated DB |

`async def` routes let one server wait on slow outside APIs (AI, Google) for many users at once,
instead of blocking. `httpx.AsyncClient` is the async way to call other APIs.

Try http://127.0.0.1:8000/docs. FastAPI builds an interactive API page for you automatically.

---

## 3. Frontend (`frontend/`)

- **index.html**: structure: top bar, hero with search form, results grid (cards + map), drawer with 5 tabs.
- **styles.css**: design tokens in `:root` (colours, radius, fonts), CSS grid layouts, responsive
  breakpoints for phones, and a `@media print` block so **Print** gives a clean itinerary PDF.
- **app.js**: no framework, just plain JS:
  - `api()`: small wrapper around `fetch` that sends and receives JSON and throws on errors.
  - `MapView` class: one interface, two engines. Uses Google Maps if the server returned a key,
    otherwise Leaflet + OSM. The rest of the code doesn't care which one it is.
  - `esc()`: **escapes HTML** before inserting any text from APIs/AI into the page. This blocks
    XSS attacks (someone naming a hotel `<script>…`).
  - `state.cache`: per-destination cache so switching tabs doesn't re-call the APIs.
  - Saved places use `localStorage` (stays in your browser, no account needed).

---

## 4. What makes it different from other planners

Compared with popular AI planners (Mindtrip, Layla, Wanderlog, Stippl…): most of them are itinerary
generators: you must already know *where* you're going. The gaps this project targets:

1. **Vibe-first discovery**: start from a feeling, not a city name.
2. **Hidden-gem dial + crowd meter**: you choose how off-the-beaten-path to go. Nobody else lets you dial this.
3. **"Quieter twin" suggestions**: a cheaper, calmer alternative to an over-touristed favourite.
4. **Month-fit first**: a 12-month season strip on every card, and a penalty for off-season picks.
5. **Cheapest-month flight chart**: not just cheapest day; which *month* is cheapest.
6. **Guide finder with safety tips**: licensed guides, not just ticketed tours.
7. **Works with zero keys**: useful from the first run, free fallbacks everywhere.

---

## 5. Things to try / learn next

1. Add your own favourite hidden places to `destinations.py` and watch them appear in results.
2. Add a new vibe word to `VIBE_SYNONYMS` and write a test for it in `tests/test_api.py`.
3. Open `/docs`, try `POST /api/discover` by hand, and read the JSON.
4. Get a free Travelpayouts token and see the cheapest-month chart come alive.
5. Phase 2 ideas: user accounts (database: SQLite + SQLModel), multi-city trips, expense tracker.
