# Phase 2: accounts, multi-stop trips, expenses and weather

Phase 1 helps you *find* places. Phase 2 turns them into a real trip you can save,
plan stop by stop, share, and track money on while travelling.

---

## 1. What's new at a glance

```
 Browser                                   Server                                   Storage / outside
 ┌───────────────────────┐   cookie +      ┌───────────────────────────┐            ┌───────────────────┐
 │ trips.js              │   JSON          │ routers/auth.py           │ ─────────► │ SQLite file       │
 │  sign in / sign up    │ ──────────────► │ routers/trips.py          │            │ data/tripplanner.db│
 │  my trips, editor     │                 │  ├ services/routing.py    │            └───────────────────┘
 │  expenses, sharing    │ ◄────────────── │  └ services/expenses.py   │            ┌───────────────────┐
 │ app.js: Weather tab   │                 │ main.py /api/weather ─────┼──────────► │ Open-Meteo (free) │
 └───────────────────────┘                 └───────────────────────────┘            └───────────────────┘
```

## 2. The database (`db.py`, `models.py`)

SQLite keeps the whole database in one file, so there's nothing extra to install.
**SQLModel** lets each table be a Python class:

```
User ──< Trip ──< TripStop     a trip visits several places, in order (position 0, 1, 2…)
              └─< Expense      money spent during the trip
```

- `Trip.members` is a list of names (e.g. `["Asha", "Ben"]`), used to split expenses.
  It's stored as a JSON column, which suits a small list better than a separate table.
- `TripStop.data` keeps the full destination record from Phase 1 (vibes, costs, highlights),
  so a saved stop can still show its daily cost and build an itinerary later.
- `TripStop.itinerary` stores the generated day-by-day plan, so it isn't regenerated every time.
- `create_db()` runs at startup (FastAPI `lifespan`) and creates the file and tables if missing.
- `get_session()` is a **dependency**: FastAPI opens a database session for each request and
  closes it afterwards. Routes just declare `session: Session = Depends(get_session)`.

## 3. Accounts and security (`auth.py`, `routers/auth.py`)

**Passwords are never stored.** On sign-up:
```
salt   = 16 random bytes                      (different for every user)
digest = scrypt(password, salt, n=2^14, r=8)  (deliberately slow to compute)
stored = "scrypt$<salt hex>$<digest hex>"
```
On login we recompute with the same salt and compare using `hmac.compare_digest`
(constant time, so response timing doesn't leak how many characters matched).
A wrong email and a wrong password give the *same* error, so nobody can find out
which emails have accounts.

**Sessions** use a cookie that holds `{"uid": 7}` signed with `SECRET_KEY` (library: itsdangerous).
- `HttpOnly`: JavaScript can't read it, so an XSS bug can't steal it.
- `SameSite=Lax`: the browser won't send it on POSTs from other websites (CSRF protection).
- Signed: changing `uid` to someone else's id breaks the signature, so it's rejected.
- `SECRET_KEY` comes from `.env`, or is generated once into `data/secret.key` (git-ignored).

`current_user` is a dependency that returns the logged-in user or responds **401**. Every trip route
also checks `trip.owner_id == user.id` and answers **404** otherwise. It's 404 rather than 403
so outsiders can't even confirm that a trip id exists.

## 4. Trips API (`routers/trips.py`)

| Method | Path | Purpose |
|---|---|---|
| GET / POST | `/api/trips` | list my trips / create one |
| GET / PATCH / DELETE | `/api/trips/{id}` | read, edit (title, dates, travellers, style, members, notes), delete |
| POST | `/api/trips/{id}/stops` | add a destination (from search results) |
| PATCH / DELETE | `/api/trips/{id}/stops/{stop_id}` | change nights, move position, save itinerary / remove |
| POST | `/api/trips/{id}/optimize` | reorder stops for the shortest route |
| POST / DELETE | `/api/trips/{id}/expenses[/{eid}]` | add / delete an expense |
| POST / DELETE | `/api/trips/{id}/share` | create / revoke the share link |
| GET | `/api/shared/{token}` | public read-only view (no notes, no expenses) |

Every change returns the **whole updated trip** (`serialize()`), so the frontend just redraws
from the response and never gets out of sync. `serialize()` also computes:
- `total_nights`, `total_km`, and for each stop `next_leg_km` + a travel hint;
- `planned_cost` = daily cost for the trip's style × nights × travellers, summed over stops;
- `expense_summary` (see below).

Share tokens come from `secrets.token_urlsafe(16)`: 128 random bits, impossible to guess.

## 5. Route optimiser (`services/routing.py`)

Distances use the **haversine formula** (straight-line distance over the Earth's surface).
Ordering stops to minimise travel is the *travelling salesman problem*. Trying every order is
impossible past ~10 stops (10! = 3.6 million), so we use two classic steps:

1. **Nearest neighbour**: from the first stop, always hop to the closest unvisited one.
2. **2-opt**: take any section of the route and reverse it; keep the change if the route got
   shorter; repeat until nothing improves. This removes the "crossing lines" nearest neighbour leaves.

The first stop stays fixed because it's where you start. In the test trip
(Slovenia → Albania → Montenegro → Romania → Italy) this cut **773 km** from the route.

`travel_hint()` suggests how to cover each leg: under 150 km a short drive or bus, up to 600 km
train/bus/drive, up to 1,200 km an overnight train or short flight, beyond that a flight.

## 6. Expenses and settle-up (`services/expenses.py`)

Each expense is split equally between the people ticked in "Split between".
```
balance[person] = what they paid − their share of everything
```
Example: Asha pays a 90 guesthouse for 3 people, Ben pays a 30 dinner for Ben and Chen.
Asha +60, Ben −15, Chen −45 → **Ben pays Asha 15, Chen pays Asha 45.**

Settle-up is **greedy**: the biggest debtor pays the biggest creditor as much as possible, and
repeat. This keeps the number of payments small (at most people − 1).
The summary also gives totals by category and spent vs. planned, with a progress bar that turns
red when you go over.

## 7. Weather (`services/weather.py`, `GET /api/weather`)

Open-Meteo is free and needs no key.
- **Climate** (planning months ahead): we download the real daily measurements for your month
  in each of the last 3 years (in parallel, with `asyncio.gather`) and average them: highs, lows,
  rainy days (≥ 1 mm), total rain. `verdict()` turns that into plain words such as
  "Pleasantly warm, showers fairly often."
- **Forecast** (trips starting within 16 days): day-by-day highs/lows, chance of rain and an icon
  from the WMO weather code.

## 8. Frontend (`frontend/trips.js`)

- **Views by URL hash**: `#trips` (list), `#trip/12` (editor), `?shared=TOKEN` (read-only).
  Using the hash means the browser's back button works and you can bookmark a trip.
- **`requireLogin(fn)`**: runs `fn` straight away if signed in, otherwise opens the sign-in
  dialog and runs `fn` after a successful sign-in.
- **`tripCall()`**: sends one change to the API and redraws the trip from the response.
- **Route map**: `MapView.drawRoute()` (added to `app.js`) draws the numbered stops joined by a
  line, using Google Maps or Leaflet.
- **Weather tab** in the destination drawer (`app.js`).
- **Print**: a trip prints as a clean itinerary (controls and map hidden).

## 9. Tests (`tests/test_phase2.py`, `tests/conftest.py`)

`conftest.py` points `DATABASE_URL` at a temporary file before the app is imported, so tests never
touch your real data. They cover password hashing, sign-up/login/logout, duplicate emails, login
being required, trip ownership (another user gets 404), reordering, route optimisation,
expense splitting and settle-up, share links (read-only, private data hidden, revocable), and
weather maths (with the Open-Meteo call **mocked**, so no internet is needed).

Run them all: `python -m pytest -q`.

## 10. Ideas for Phase 3

- Invite friends to *edit* a trip (a `TripMember` table with roles)
- Expenses in several currencies with live exchange rates
- Visa and safety info per stop
- Installable mobile app (PWA) that works offline during the trip
