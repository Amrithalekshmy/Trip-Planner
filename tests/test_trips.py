"""Accounts, trips, route optimisation, expenses, sharing, weather and visas."""
import asyncio
import uuid

from fastapi.testclient import TestClient

from backend.auth import hash_password, verify_password
from backend.data.destinations import DESTINATIONS
from backend.main import app
from backend.services import currency, expenses, routing, travel_info, weather


def new_user(name="Asha"):
    c = TestClient(app)
    email = f"{uuid.uuid4().hex[:8]}@example.com"
    r = c.post("/api/auth/signup", json={"name": name, "email": email, "password": "correct horse 1"})
    assert r.status_code == 200, r.text
    return c, email


def dest(name):
    return next(d for d in DESTINATIONS if d["name"].startswith(name))


# ---------- auth ----------
def test_password_hashing():
    h = hash_password("secret-pass")
    assert "secret-pass" not in h
    assert verify_password("secret-pass", h)
    assert not verify_password("wrong-pass", h)


def test_signup_login_logout():
    c, email = new_user()
    assert c.get("/api/auth/me").json()["email"] == email
    c.post("/api/auth/logout")
    c.cookies.clear()
    assert c.get("/api/auth/me").status_code == 401
    assert c.post("/api/auth/login", json={"email": email, "password": "nope-nope"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": email.upper(), "password": "correct horse 1"}).status_code == 200


def test_duplicate_email_and_weak_password_rejected():
    c, email = new_user()
    other = TestClient(app)
    assert other.post("/api/auth/signup", json={"name": "X", "email": email, "password": "abcdefgh"}).status_code == 409
    assert other.post("/api/auth/signup", json={"name": "X", "email": "y@example.com", "password": "short"}).status_code == 422


def test_trips_require_login():
    assert TestClient(app).get("/api/trips").status_code == 401


# ---------- trips ----------
def test_trip_lifecycle_and_ownership():
    c, _ = new_user()
    trip = c.post("/api/trips", json={"title": "Balkans summer", "travelers": 2,
                                      "members": ["Asha", "Ben"]}).json()
    tid = trip["id"]
    for name in ("Lake Bohinj", "Durmitor", "Albanian Riviera"):
        trip = c.post(f"/api/trips/{tid}/stops", json={"destination": dest(name), "nights": 3}).json()
    assert [s["name"] for s in trip["stops"]] == ["Lake Bohinj", "Durmitor", "Albanian Riviera"]
    assert trip["total_nights"] == 9
    assert trip["planned_cost"] > 0
    assert trip["stops"][0]["next_leg_km"] > 0

    # move last stop to the front
    last = trip["stops"][-1]["id"]
    trip = c.patch(f"/api/trips/{tid}/stops/{last}", json={"position": 0}).json()
    assert trip["stops"][0]["name"] == "Albanian Riviera"

    # another user cannot see it
    intruder, _ = new_user("Eve")
    assert intruder.get(f"/api/trips/{tid}").status_code == 404
    assert intruder.delete(f"/api/trips/{tid}").status_code == 404

    assert c.delete(f"/api/trips/{tid}").status_code == 200
    assert c.get(f"/api/trips/{tid}").status_code == 404


def test_optimize_route_never_gets_longer():
    c, _ = new_user()
    tid = c.post("/api/trips", json={"title": "Zig-zag"}).json()["id"]
    # deliberately bad order: Slovenia -> Albania -> Montenegro -> Romania -> Italy
    for name in ("Lake Bohinj", "Albanian Riviera", "Durmitor", "Transylvania", "Val di Funes"):
        c.post(f"/api/trips/{tid}/stops", json={"destination": dest(name)})
    r = c.post(f"/api/trips/{tid}/optimize").json()
    assert r["optimized"]["after_km"] <= r["optimized"]["before_km"]
    assert r["optimized"]["saved_km"] > 0
    assert r["stops"][0]["name"] == "Lake Bohinj"  # start stays fixed


def test_routing_helpers():
    # Delhi -> Mumbai is roughly 1,150 km in a straight line
    assert 1100 < routing.haversine_km((28.61, 77.21), (19.08, 72.88)) < 1200
    pts = [(0, 0), (0, 3), (0, 1), (0, 2)]
    assert routing.optimize_order(pts) == [0, 2, 3, 1]


# ---------- expenses ----------
def test_expenses_and_settle_up():
    c, _ = new_user()
    tid = c.post("/api/trips", json={"title": "Group trip", "members": ["Asha", "Ben", "Chen"]}).json()["id"]
    c.post(f"/api/trips/{tid}/expenses", json={"title": "Guesthouse", "amount": 90, "category": "stay", "paid_by": "Asha"})
    trip = c.post(f"/api/trips/{tid}/expenses", json={"title": "Dinner", "amount": 30, "category": "food",
                                                      "paid_by": "Ben", "split_between": ["Ben", "Chen"]}).json()
    s = trip["expense_summary"]
    assert s["total"] == 120
    assert s["by_category"] == {"stay": 90, "food": 30}
    # Asha paid 90, owes 30 -> +60. Ben paid 30, owes 30+15 -> -15. Chen owes 30+15 -> -45
    assert s["balances"] == {"Asha": 60, "Ben": -15, "Chen": -45}
    assert sorted((p["from"], p["to"], p["amount"]) for p in s["settle_up"]) == [("Ben", "Asha", 15), ("Chen", "Asha", 45)]

    bad = c.post(f"/api/trips/{tid}/expenses", json={"title": "x", "amount": 5, "paid_by": "Stranger"})
    assert bad.status_code == 400
    exp_id = trip["expenses"][0]["id"]
    assert c.delete(f"/api/trips/{tid}/expenses/{exp_id}").json()["expense_summary"]["total"] == 30


def test_settle_up_balances_to_zero():
    pays = expenses.settle_up({"a": 50, "b": -20, "c": -30})
    assert sum(p["amount"] for p in pays) == 50


FAKE_RATES = {"USD": {"USD": 1.0, "EUR": 0.9, "INR": 90.0},
              "EUR": {"EUR": 1.0, "USD": 1.1, "INR": 100.0},
              "INR": {"INR": 1.0, "USD": 0.011, "EUR": 0.01}}


def fake_rates(base):
    if base.upper() not in FAKE_RATES:
        raise currency.RateError(f"No rates for {base}")
    return FAKE_RATES[base.upper()]


def test_expenses_in_other_currencies(monkeypatch):
    monkeypatch.setattr(currency, "rates", fake_rates)
    c, _ = new_user()
    tid = c.post("/api/trips", json={"title": "Euro trip", "currency": "USD", "members": ["Asha", "Ben"]}).json()["id"]
    c.post(f"/api/trips/{tid}/expenses", json={"title": "Hostel", "amount": 100, "paid_by": "Asha", "currency": "eur"})
    trip = c.post(f"/api/trips/{tid}/expenses", json={"title": "Snacks", "amount": 900, "paid_by": "Ben",
                                                      "currency": "INR"}).json()
    hostel, snacks = trip["expenses"]
    assert hostel["currency"] == "EUR" and hostel["amount"] == 100 and hostel["amount_converted"] == 110
    assert snacks["amount_converted"] == 9.9
    s = trip["expense_summary"]
    assert s["total"] == 119.9
    assert s["balances"] == {"Asha": 50.05, "Ben": -50.05}

    # switching the trip to EUR re-converts everything from the original amounts
    trip = c.patch(f"/api/trips/{tid}", json={"currency": "EUR"}).json()
    assert trip["currency"] == "EUR"
    assert [e["amount_converted"] for e in trip["expenses"]] == [100, 9]
    assert trip["expense_summary"]["total"] == 109


def test_planned_cost_follows_trip_currency(monkeypatch):
    monkeypatch.setattr(currency, "rates", fake_rates)
    c, _ = new_user()
    tid = c.post("/api/trips", json={"title": "Plan", "travelers": 1}).json()["id"]
    usd = c.post(f"/api/trips/{tid}/stops", json={"destination": dest("Lake Bohinj"), "nights": 2}).json()["planned_cost"]
    inr = c.patch(f"/api/trips/{tid}", json={"currency": "INR"}).json()["planned_cost"]
    assert usd > 0 and inr == round(usd * 90, 2)


def test_unknown_currency_is_rejected(monkeypatch):
    monkeypatch.setattr(currency, "rates", fake_rates)
    c, _ = new_user()
    tid = c.post("/api/trips", json={"title": "Odd money"}).json()["id"]
    r = c.post(f"/api/trips/{tid}/expenses", json={"title": "x", "amount": 5, "paid_by": "Asha", "currency": "XYZ"})
    assert r.status_code == 503
    assert currency.rate("USD", "usd") == 1.0


def test_new_columns_added_to_old_database(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from backend import db
    old = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with old.begin() as conn:
        conn.execute(text('CREATE TABLE expense (id INTEGER PRIMARY KEY, trip_id INTEGER, title VARCHAR, '
                          'amount FLOAT, category VARCHAR, paid_by VARCHAR, split_between JSON, '
                          'spent_on DATE, created_at DATETIME)'))
    real = db.engine
    db.engine = old
    try:
        db.SQLModel.metadata.create_all(old)
        db.add_missing_columns()
    finally:
        db.engine = real
    cols = {c["name"] for c in inspect(old).get_columns("expense")}
    assert {"currency", "rate"} <= cols


# ---------- collaborators ----------
def test_invited_friend_can_edit_but_not_delete():
    owner, _ = new_user("Asha")
    friend, friend_email = new_user("Ben")
    stranger, _ = new_user("Eve")
    tid = owner.post("/api/trips", json={"title": "Together"}).json()["id"]

    assert owner.post(f"/api/trips/{tid}/collaborators", json={"email": "nobody@example.com"}).status_code == 404
    trip = owner.post(f"/api/trips/{tid}/collaborators", json={"email": friend_email.upper()}).json()
    assert [c["name"] for c in trip["collaborators"]] == ["Ben"]
    assert trip["members"] == ["Asha", "Ben"] and trip["role"] == "owner"

    # the friend sees it in their list and can add stops and expenses
    listed = friend.get("/api/trips").json()
    assert listed[0]["id"] == tid and listed[0]["role"] == "editor" and listed[0]["owner_name"] == "Asha"
    friend.post(f"/api/trips/{tid}/stops", json={"destination": dest("Durmitor")})
    trip = friend.post(f"/api/trips/{tid}/expenses", json={"title": "Fuel", "amount": 40, "paid_by": "Ben"}).json()
    assert trip["role"] == "editor" and len(trip["stops"]) == 1 and trip["expense_summary"]["total"] == 40

    # owner-only actions
    assert friend.delete(f"/api/trips/{tid}").status_code == 403
    assert friend.post(f"/api/trips/{tid}/share").status_code == 403
    assert friend.post(f"/api/trips/{tid}/collaborators", json={"email": "x@example.com"}).status_code == 403
    assert stranger.get(f"/api/trips/{tid}").status_code == 404

    # inviting twice is harmless; leaving removes access
    owner.post(f"/api/trips/{tid}/collaborators", json={"email": friend_email})
    friend_id = owner.get(f"/api/trips/{tid}").json()["collaborators"][0]["id"]
    assert len(owner.get(f"/api/trips/{tid}").json()["collaborators"]) == 1
    assert friend.delete(f"/api/trips/{tid}/collaborators/{friend_id}").json() == {"ok": True}
    assert friend.get(f"/api/trips/{tid}").status_code == 404
    assert friend.get("/api/trips").json() == []


def test_owner_can_remove_collaborator_and_delete_trip():
    owner, _ = new_user("Asha")
    friend, friend_email = new_user("Ben")
    tid = owner.post("/api/trips", json={"title": "Short-lived"}).json()["id"]
    trip = owner.post(f"/api/trips/{tid}/collaborators", json={"email": friend_email}).json()
    trip = owner.delete(f"/api/trips/{tid}/collaborators/{trip['collaborators'][0]['id']}").json()
    assert trip["collaborators"] == []
    assert friend.get(f"/api/trips/{tid}").status_code == 404
    owner.post(f"/api/trips/{tid}/collaborators", json={"email": friend_email})
    assert owner.delete(f"/api/trips/{tid}").status_code == 200
    assert friend.get("/api/trips").json() == []


# ---------- sharing ----------
def test_share_link_is_read_only_and_revocable():
    c, _ = new_user()
    tid = c.post("/api/trips", json={"title": "Share me"}).json()["id"]
    c.patch(f"/api/trips/{tid}", json={"notes": "private notes"})
    c.post(f"/api/trips/{tid}/expenses", json={"title": "Taxi", "amount": 12, "paid_by": "Asha"})
    token = c.post(f"/api/trips/{tid}/share").json()["share_token"]

    public = TestClient(app).get(f"/api/shared/{token}").json()
    assert public["title"] == "Share me" and public["read_only"]
    assert "expenses" not in public and "notes" not in public

    c.delete(f"/api/trips/{tid}/share")
    assert TestClient(app).get(f"/api/shared/{token}").status_code == 404


# ---------- weather ----------
def test_climate_summary_and_verdict():
    month = {"temperature_2m_max": [30, 32, None], "temperature_2m_min": [20, 22, None],
             "precipitation_sum": [0, 12, None]}
    c = weather.summarize_climate([month, month])
    assert c["avg_high_c"] == 31 and c["avg_low_c"] == 21 and c["rainy_days"] == 1
    assert c["verdict"].startswith("Hot")
    assert weather.summarize_climate([]) is None


def test_weather_endpoint_with_mocked_api(monkeypatch):
    async def fake_get(url, params):
        return {"daily": {"temperature_2m_max": [5.0] * 28, "temperature_2m_min": [-3.0] * 28,
                          "precipitation_sum": [2.0] * 10 + [0.0] * 18}}
    monkeypatch.setattr(weather, "_get", fake_get)
    r = TestClient(app).get("/api/weather", params={"lat": 68.9, "lng": 27.0, "month": 1}).json()
    assert r["climate"]["avg_high_c"] == 5.0
    assert r["climate"]["rainy_days"] == 10
    assert "Cold" in r["climate"]["verdict"]


def test_forecast_skipped_for_far_future():
    from datetime import date, timedelta
    far = date.today() + timedelta(days=60)
    assert asyncio.run(weather.forecast(0, 0, far, 5)) == []


# ---------- visas and advisories ----------
VISA_CSV = """Passport,Destination,Requirement
IN,AL,e-visa
IN,ME,visa required
IN,LK,visa on arrival
IN,IN,-1
GB,ME,90
"""
ADVISORY_FEED = [
    {"Title": "Albania - Level 2: Exercise Increased Caution", "Link": "https://example.org/al", "Updated": "2026-08-25T20:00:00-04:00"},
    {"Title": "Mexico Travel Advisory - Level 2: Exercise Increased Caution", "Link": "https://example.org/mx"},
    {"Title": "Cabo Verde - Level 1: Exercise Normal Precautions", "Link": "https://example.org/cv"},
    {"Title": "Some notice without a level"},
]


def test_visa_requirement_labels():
    assert travel_info.describe_requirement("90") == {"label": "Visa-free for 90 days", "kind": "free", "days": 90}
    assert travel_info.describe_requirement("e-visa")["kind"] == "easy"
    assert travel_info.describe_requirement("visa required")["kind"] == "required"
    assert travel_info.describe_requirement("-1")["kind"] == "home"


def test_advisory_names_are_normalised():
    adv = travel_info.parse_advisories(ADVISORY_FEED)
    assert adv["Albania"]["level"] == 2 and adv["Albania"]["updated"] == "2026-08-25"
    assert adv["Mexico"]["level"] == 2
    assert adv["Cape Verde"]["label"] == "Exercise normal precautions"
    assert len(adv) == 3


def test_travel_info_endpoint(monkeypatch):
    monkeypatch.setattr(travel_info, "_visa", travel_info.parse_visa_csv(VISA_CSV))
    monkeypatch.setattr(travel_info, "_advisories", (10**12, travel_info.parse_advisories(ADVISORY_FEED)))
    r = TestClient(app).get("/api/travel-info", params=[("passport", "in"), ("countries", "Albania"),
                                                         ("countries", "Montenegro"), ("countries", "Atlantis")]).json()
    assert r["passport"] == "IN"
    al, me, atlantis = r["countries"]
    assert al["visa"]["kind"] == "easy" and al["advisory"]["level"] == 2
    assert me["visa"]["kind"] == "required" and me["advisory"] is None
    assert atlantis["visa"] is None
    assert TestClient(app).get("/api/travel-info", params={"passport": "IND", "countries": "Albania"}).status_code == 422


def test_travel_info_reports_unavailable_sources(monkeypatch):
    def down(*a, **k):
        raise travel_info.SourceUnavailable("Visa data is unavailable right now.")
    monkeypatch.setattr(travel_info, "_visa", None)
    monkeypatch.setattr(travel_info, "_load_passport_csv", down)
    monkeypatch.setattr(travel_info, "_advisories", (10**12, {}))
    r = travel_info.lookup("IN", ["Albania"])
    assert r["countries"][0]["visa"] is None
    assert r["notes"] == ["Visa data is unavailable right now."]
