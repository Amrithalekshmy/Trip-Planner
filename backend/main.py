"""
Trip Planner API (FastAPI).

Run from the project root:
    uvicorn backend.main:app --reload
then open http://127.0.0.1:8000

Routes ("the menu of the restaurant"):
    GET  /api/health          is the server alive + which features are switched on
    GET  /api/config          public settings the browser needs (e.g. Maps key)
    POST /api/discover        vibe description -> ranked destinations
    POST /api/itinerary       destination -> day-by-day plan
    GET  /api/hotels          hotels near a place, grouped budget / mid / luxury
    GET  /api/flights         cheapest flights for a route + month
    GET  /api/guides          local guides & tour platforms near a place
    GET  /api/destinations    the curated hidden-gem database
    GET  /api/weather         climate for a month + short-range forecast

Phase 2 (routers/):
    /api/auth/...             sign up, log in, log out, who am I
    /api/trips/...            saved multi-stop trips, route optimisation, expenses, sharing
    /api/shared/{token}       read-only view of a shared trip
"""
from contextlib import asynccontextmanager
from datetime import date

from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import config
from backend.data.destinations import DESTINATIONS
from backend.db import create_db
from backend.routers import auth as auth_routes
from backend.routers import trips as trip_routes
from backend.services import ai, flights, itinerary, places, vibe_engine, weather


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db()  # creates the SQLite file and tables on first run
    yield


app = FastAPI(title="Trip Planner", version="0.2.0", lifespan=lifespan)
app.include_router(auth_routes.router)
app.include_router(trip_routes.router)
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


# ---------- request models (pydantic validates incoming JSON for us) ----------
class DiscoverRequest(BaseModel):
    description: str = Field(..., min_length=3, max_length=1000)
    month: int | None = Field(None, ge=1, le=12)
    budget: str = Field("mid", pattern="^(budget|mid|luxury)$")
    hidden_gem_level: int = Field(3, ge=1, le=5)
    origin: str | None = Field(None, max_length=80)
    days: int | None = Field(None, ge=1, le=60)
    use_ai: bool = True


class ItineraryRequest(BaseModel):
    destination: dict
    days: int = Field(5, ge=1, le=21)
    month: int | None = Field(None, ge=1, le=12)
    budget: str = Field("mid", pattern="^(budget|mid|luxury)$")
    description: str = ""
    travelers: int = Field(2, ge=1, le=20)
    use_ai: bool = True


# ---------- routes ----------
@app.get("/api/health")
def health():
    return {
        "message": "Welcome to Trip Planner",
        "features": {
            "ai": config.ai_available(),
            "google_maps": bool(config.GOOGLE_MAPS_API_KEY),
            "live_flights": bool(config.TRAVELPAYOUTS_TOKEN),
        },
        "curated_destinations": len(DESTINATIONS),
    }


@app.get("/api/config")
def public_config():
    # The Maps JavaScript key is used in the browser anyway, so it is public by nature.
    # Protect it in Google Cloud Console with an HTTP-referrer restriction.
    return {"google_maps_key": config.GOOGLE_MAPS_API_KEY or None, "ai": config.ai_available()}


@app.get("/api/destinations")
def list_destinations():
    return DESTINATIONS


@app.post("/api/discover")
async def discover(req: DiscoverRequest):
    offline = vibe_engine.rank_destinations(req.description, req.month, req.budget, req.hidden_gem_level)
    result = {"mode": "offline", "interpreted": offline["interpreted"],
              "destinations": offline["destinations"], "ai_error": None}

    if req.use_ai and config.ai_available():
        try:
            data = await ai.discover(req.description, req.month, req.budget, req.hidden_gem_level,
                                     req.origin, req.days)
            result["mode"] = "ai"
            result["interpreted"]["summary"] = data.get("vibe_summary") or result["interpreted"]["summary"]
            result["interpreted"]["vibes"] = data.get("vibe_tags") or result["interpreted"]["vibes"]
            # AI picks first, then our best curated matches as extra inspiration
            ai_names = {d["name"].lower() for d in data.get("destinations", [])}
            extra = [d for d in offline["destinations"] if d["name"].lower() not in ai_names][:3]
            result["destinations"] = data.get("destinations", []) + extra
        except ai.AIError as e:
            result["ai_error"] = str(e)
    return result


@app.post("/api/itinerary")
async def make_itinerary(req: ItineraryRequest):
    dest = req.destination
    if not dest.get("name"):
        raise HTTPException(400, "destination.name is required")
    if req.use_ai and config.ai_available():
        try:
            plan = await ai.plan_trip(dest, req.days, req.month, req.budget, req.description, req.travelers)
            plan["source"] = "ai"
            return plan
        except ai.AIError as e:
            plan = itinerary.build(dest, req.days, req.month, req.budget, req.travelers)
            plan["ai_error"] = str(e)
            return plan
    return itinerary.build(dest, req.days, req.month, req.budget, req.travelers)


@app.get("/api/hotels")
async def hotels(name: str, country: str = "", lat: float = Query(..., ge=-90, le=90),
                 lng: float = Query(..., ge=-180, le=180), checkin: str | None = None,
                 checkout: str | None = None, adults: int = Query(2, ge=1, le=20)):
    return await places.find_hotels(name, country, lat, lng, checkin, checkout, adults)


@app.get("/api/guides")
async def guides(name: str, country: str = "", lat: float = Query(..., ge=-90, le=90),
                 lng: float = Query(..., ge=-180, le=180)):
    return await places.find_guides(name, country, lat, lng)


@app.get("/api/flights")
async def flight_search(origin: str, destination: str = Query(..., min_length=3, max_length=3),
                        month: int | None = Query(None, ge=1, le=12), currency: str = "usd"):
    return await flights.search(origin, destination.upper(), month, currency)


@app.get("/api/weather")
async def weather_info(lat: float = Query(..., ge=-90, le=90), lng: float = Query(..., ge=-180, le=180),
                       month: int | None = Query(None, ge=1, le=12), start_date: date | None = None,
                       days: int = Query(7, ge=1, le=30)):
    out = {"climate": None, "forecast": [], "month": month, "note": None}
    try:
        if month:
            out["climate"] = await weather.climate(lat, lng, month)
        if start_date:
            out["forecast"] = await weather.forecast(lat, lng, start_date, days)
    except httpx.HTTPError as e:
        out["note"] = f"Weather service unavailable ({e.__class__.__name__})."
    return out


# Serve the website itself. Mounted last so /api/* routes win.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
