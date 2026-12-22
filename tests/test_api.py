"""
Run with:  python -m pytest -q
These tests use the offline engine only (no API keys / no internet needed).
"""
import os

os.environ["AI_ENABLED"] = "false"

from fastapi.testclient import TestClient  # noqa: E402

from backend.data.destinations import DESTINATIONS  # noqa: E402
from backend.main import app  # noqa: E402
from backend.services import itinerary, vibe_engine  # noqa: E402

client = TestClient(app)


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["curated_destinations"] == len(DESTINATIONS)


def test_frontend_served():
    r = client.get("/")
    assert r.status_code == 200
    assert "wander" in r.text.lower()


def test_destination_data_is_valid():
    ids = set()
    for d in DESTINATIONS:
        assert d["id"] not in ids, d["id"]
        ids.add(d["id"])
        assert -90 <= d["lat"] <= 90 and -180 <= d["lng"] <= 180
        assert len(d["airport"]) == 3 and d["airport"].isupper()
        assert all(1 <= m <= 12 for m in d["best_months"] + d["ok_months"])
        assert 1 <= d["crowd"] <= 5
        assert d["highlights"]


def test_extract_vibes_understands_plain_language():
    v = vibe_engine.extract_vibes("quiet misty mountains, cosy cafés and no crowds")
    assert {"mountains", "relaxing", "offbeat", "cafe"} <= set(v)
    # "sea" must not match inside "season"
    assert "beach" not in vibe_engine.extract_vibes("off season trip")


def test_twin_search_finds_quieter_alternative():
    res = vibe_engine.rank_destinations("like Santorini but quieter", month=6)
    assert res["destinations"][0]["twin_of"] == "Santorini"


def test_month_matters():
    res = vibe_engine.rank_destinations("northern lights and snow", month=1)
    top = res["destinations"][0]
    assert 1 in top["best_months"]
    assert "aurora" in top["vibes"]


def test_discover_endpoint_offline():
    r = client.post("/api/discover", json={"description": "beach and diving on a budget", "month": 3,
                                           "budget": "budget", "hidden_gem_level": 4})
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "offline"
    assert len(body["destinations"]) > 0
    assert body["interpreted"]["budget"] == "budget"


def test_discover_validates_input():
    assert client.post("/api/discover", json={"description": "x"}).status_code == 422
    assert client.post("/api/discover", json={"description": "beach", "month": 13}).status_code == 422


def test_itinerary_offline():
    dest = DESTINATIONS[0]
    plan = itinerary.build(dest, 7, dest["best_months"][0], "mid", 2)
    assert len(plan["days"]) == 7
    assert plan["days"][0]["title"].startswith("Arrive")
    r = client.post("/api/itinerary", json={"destination": dest, "days": 3})
    assert r.status_code == 200 and len(r.json()["days"]) == 3
