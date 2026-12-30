"""Trips, stops, route optimisation, expenses, collaborators and read-only sharing.

The owner and invited collaborators can edit a trip. Deleting it, sharing it and
managing collaborators are owner-only. Anyone else gets 404.
"""
import secrets
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from backend.auth import current_user
from backend.db import get_session
from backend.models import Expense, Trip, TripMember, TripStop, User, now
from backend.services import currency
from backend.services import expenses as expense_service
from backend.services import routing

router = APIRouter(prefix="/api", tags=["trips"])

CATEGORIES = ["stay", "food", "transport", "flights", "activities", "shopping", "other"]


# ---------- input models ----------
class TripIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    start_date: date | None = None
    travelers: int = Field(2, ge=1, le=20)
    budget_tier: str = Field("mid", pattern="^(budget|mid|luxury)$")
    currency: str = Field("USD", min_length=3, max_length=3)
    members: list[str] | None = None


class TripPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=120)
    start_date: date | None = None
    travelers: int | None = Field(None, ge=1, le=20)
    budget_tier: str | None = Field(None, pattern="^(budget|mid|luxury)$")
    notes: str | None = Field(None, max_length=10_000)
    currency: str | None = Field(None, pattern="^[A-Za-z]{3}$")
    members: list[str] | None = None


class StopIn(BaseModel):
    destination: dict
    nights: int = Field(2, ge=0, le=60)


class StopPatch(BaseModel):
    nights: int | None = Field(None, ge=0, le=60)
    position: int | None = Field(None, ge=0)
    itinerary: dict | None = None


class ExpenseIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    amount: float = Field(..., gt=0, le=1_000_000)
    category: str = "other"
    paid_by: str = Field(..., min_length=1, max_length=60)
    currency: str | None = Field(None, pattern="^[A-Za-z]{3}$")
    split_between: list[str] = []
    spent_on: date | None = None


class InviteIn(BaseModel):
    email: str = Field(..., min_length=3, max_length=200)


# ---------- helpers ----------
def is_collaborator(trip: Trip, user: User, session: Session) -> bool:
    return session.exec(select(TripMember).where(TripMember.trip_id == trip.id,
                                                 TripMember.user_id == user.id)).first() is not None


def load_trip(trip_id: int, user: User, session: Session, owner_only: bool = False) -> Trip:
    trip = session.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found.")
    if trip.owner_id == user.id:
        return trip
    if is_collaborator(trip, user, session):
        if owner_only:
            raise HTTPException(403, "Only the trip owner can do that.")
        return trip
    raise HTTPException(404, "Trip not found.")


def collaborators_of(trip: Trip, session: Session) -> list[User]:
    return list(session.exec(select(User).join(TripMember, TripMember.user_id == User.id)
                             .where(TripMember.trip_id == trip.id).order_by(TripMember.created_at)))


def stops_of(trip: Trip, session: Session) -> list[TripStop]:
    return list(session.exec(select(TripStop).where(TripStop.trip_id == trip.id).order_by(TripStop.position)))


def renumber(stops: list[TripStop], session: Session) -> None:
    for i, s in enumerate(stops):
        s.position = i
        session.add(s)


def planned_cost(trip: Trip, stops: list[TripStop]) -> float | None:
    """Daily-cost estimate x nights x travellers, summed over stops, in the trip currency.

    Destination costs are stored in USD. Returns None if the rate can't be fetched.
    """
    total = 0.0
    for s in stops:
        daily = (s.data.get("cost") or {}).get(trip.budget_tier) or 0
        total += daily * max(s.nights, 1) * trip.travelers
    if total and trip.currency != "USD":
        try:
            total *= currency.rate("USD", trip.currency)
        except currency.RateError:
            return None
    return total


def serialize(trip: Trip, session: Session, viewer: User | None = None, include_expenses: bool = True) -> dict:
    stops = stops_of(trip, session)
    pts = [(s.lat, s.lng) for s in stops]
    leg_km = routing.legs(pts)
    out = {
        "id": trip.id, "title": trip.title, "start_date": trip.start_date, "travelers": trip.travelers,
        "budget_tier": trip.budget_tier, "currency": trip.currency, "notes": trip.notes,
        "members": trip.members, "share_token": trip.share_token if include_expenses else None,
        "updated_at": trip.updated_at,
        "total_nights": sum(s.nights for s in stops),
        "total_km": round(sum(leg_km), 1),
        "planned_cost": round(planned, 2) if (planned := planned_cost(trip, stops)) is not None else None,
        "stops": [{
            "id": s.id, "position": s.position, "name": s.name, "country": s.country, "lat": s.lat, "lng": s.lng,
            "airport": s.airport, "nights": s.nights, "data": s.data, "itinerary": s.itinerary,
            "next_leg_km": leg_km[i] if i < len(leg_km) else None,
            "next_leg_hint": routing.travel_hint(leg_km[i]) if i < len(leg_km) else None,
        } for i, s in enumerate(stops)],
    }
    if include_expenses:
        owner = session.get(User, trip.owner_id)
        out["role"] = "owner" if viewer and viewer.id == trip.owner_id else "editor"
        out["owner"] = {"id": owner.id, "name": owner.name}
        out["collaborators"] = [{"id": u.id, "name": u.name, "email": u.email} for u in collaborators_of(trip, session)]
        exps = list(session.exec(select(Expense).where(Expense.trip_id == trip.id).order_by(Expense.created_at)))
        out["expenses"] = [{**e.model_dump(), "currency": e.currency or trip.currency,
                            "amount_converted": round(expense_service.in_trip_currency(e), 2)} for e in exps]
        out["expense_summary"] = expense_service.summarize(exps, trip.members, out["planned_cost"])
        out["categories"] = CATEGORIES
    return out


def conversion_rate(from_cur: str, to_cur: str) -> float:
    try:
        return currency.rate(from_cur, to_cur)
    except currency.RateError as e:
        raise HTTPException(503, str(e))


def touch(trip: Trip, session: Session) -> None:
    trip.updated_at = now()
    session.add(trip)


# ---------- trips ----------
@router.get("/trips")
def list_trips(user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Trips the user owns or was invited to, most recently changed first."""
    shared_ids = select(TripMember.trip_id).where(TripMember.user_id == user.id)
    trips = session.exec(select(Trip).where((Trip.owner_id == user.id) | Trip.id.in_(shared_ids))
                         .order_by(Trip.updated_at.desc()))
    result = []
    for t in trips:
        stops = stops_of(t, session)
        owner = user if t.owner_id == user.id else session.get(User, t.owner_id)
        result.append({"id": t.id, "title": t.title, "start_date": t.start_date, "travelers": t.travelers,
                       "role": "owner" if owner.id == user.id else "editor", "owner_name": owner.name,
                       "stops": [s.name for s in stops], "total_nights": sum(s.nights for s in stops),
                       "cover": stops[0].data.get("blurb", "") if stops else "", "updated_at": t.updated_at})
    return result


@router.post("/trips", status_code=201)
def create_trip(body: TripIn, user: User = Depends(current_user), session: Session = Depends(get_session)):
    members = [m.strip() for m in (body.members or []) if m.strip()] or [user.name]
    trip = Trip(owner_id=user.id, title=body.title.strip(), start_date=body.start_date, travelers=body.travelers,
                budget_tier=body.budget_tier, currency=body.currency.upper(), members=members)
    session.add(trip)
    session.commit()
    session.refresh(trip)
    return serialize(trip, session, user)


@router.get("/trips/{trip_id}")
def get_trip(trip_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    return serialize(load_trip(trip_id, user, session), session, user)


@router.patch("/trips/{trip_id}")
def update_trip(trip_id: int, body: TripPatch, user: User = Depends(current_user),
                session: Session = Depends(get_session)):
    trip = load_trip(trip_id, user, session)
    changes = body.model_dump(exclude_unset=True)
    if "members" in changes:
        changes["members"] = [m.strip() for m in changes["members"] or [] if m.strip()] or [user.name]
    if changes.get("currency"):
        changes["currency"] = changes["currency"].upper()
        if changes["currency"] != trip.currency:
            reprice_expenses(trip, changes["currency"], session)
    else:
        changes.pop("currency", None)
    for k, v in changes.items():
        setattr(trip, k, v)
    touch(trip, session)
    session.commit()
    return serialize(trip, session, user)


def reprice_expenses(trip: Trip, new_currency: str, session: Session) -> None:
    """Re-convert every expense when the trip's currency changes."""
    for e in session.exec(select(Expense).where(Expense.trip_id == trip.id)):
        original = e.currency or trip.currency
        e.currency = original
        e.rate = 1.0 if original == new_currency else conversion_rate(original, new_currency)
        session.add(e)


@router.delete("/trips/{trip_id}")
def delete_trip(trip_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    trip = load_trip(trip_id, user, session, owner_only=True)
    for model in (TripStop, Expense, TripMember):
        for row in session.exec(select(model).where(model.trip_id == trip.id)):
            session.delete(row)
    session.flush()  # remove rows that reference the trip before the trip itself
    session.delete(trip)
    session.commit()
    return {"ok": True}


# ---------- stops ----------
@router.post("/trips/{trip_id}/stops", status_code=201)
def add_stop(trip_id: int, body: StopIn, user: User = Depends(current_user), session: Session = Depends(get_session)):
    trip = load_trip(trip_id, user, session)
    d = body.destination
    try:
        lat, lng = float(d["lat"]), float(d["lng"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "destination needs name, lat and lng")
    if not d.get("name"):
        raise HTTPException(400, "destination needs a name")
    stop = TripStop(trip_id=trip.id, position=len(stops_of(trip, session)), name=str(d["name"])[:120],
                    country=str(d.get("country", ""))[:80], lat=lat, lng=lng, airport=str(d.get("airport", ""))[:3],
                    nights=body.nights, data=d)
    session.add(stop)
    touch(trip, session)
    session.commit()
    return serialize(trip, session, user)


@router.patch("/trips/{trip_id}/stops/{stop_id}")
def update_stop(trip_id: int, stop_id: int, body: StopPatch, user: User = Depends(current_user),
                session: Session = Depends(get_session)):
    trip = load_trip(trip_id, user, session)
    stops = stops_of(trip, session)
    stop = next((s for s in stops if s.id == stop_id), None)
    if not stop:
        raise HTTPException(404, "Stop not found.")
    if body.nights is not None:
        stop.nights = body.nights
    if body.itinerary is not None:
        stop.itinerary = body.itinerary
    if body.position is not None:
        stops.remove(stop)
        stops.insert(min(body.position, len(stops)), stop)
        renumber(stops, session)
    session.add(stop)
    touch(trip, session)
    session.commit()
    return serialize(trip, session, user)


@router.delete("/trips/{trip_id}/stops/{stop_id}")
def delete_stop(trip_id: int, stop_id: int, user: User = Depends(current_user),
                session: Session = Depends(get_session)):
    trip = load_trip(trip_id, user, session)
    stops = stops_of(trip, session)
    stop = next((s for s in stops if s.id == stop_id), None)
    if not stop:
        raise HTTPException(404, "Stop not found.")
    stops.remove(stop)
    session.delete(stop)
    renumber(stops, session)
    touch(trip, session)
    session.commit()
    return serialize(trip, session, user)


@router.post("/trips/{trip_id}/optimize")
def optimize_route(trip_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Reorder stops (keeping the first one) to minimise total travel distance."""
    trip = load_trip(trip_id, user, session)
    stops = stops_of(trip, session)
    pts = [(s.lat, s.lng) for s in stops]
    before = routing.route_length(pts, list(range(len(pts))))
    order = routing.optimize_order(pts)
    after = routing.route_length(pts, order)
    renumber([stops[i] for i in order], session)
    touch(trip, session)
    session.commit()
    result = serialize(trip, session, user)
    result["optimized"] = {"before_km": round(before, 1), "after_km": round(after, 1),
                           "saved_km": round(before - after, 1)}
    return result


# ---------- expenses ----------
@router.post("/trips/{trip_id}/expenses", status_code=201)
def add_expense(trip_id: int, body: ExpenseIn, user: User = Depends(current_user),
                session: Session = Depends(get_session)):
    trip = load_trip(trip_id, user, session)
    if body.category not in CATEGORIES:
        raise HTTPException(400, f"category must be one of {CATEGORIES}")
    split = [p for p in body.split_between if p in trip.members] or trip.members
    if body.paid_by not in trip.members:
        raise HTTPException(400, "paid_by must be one of the trip members")
    cur = (body.currency or trip.currency).upper()
    rate = None if cur == trip.currency else conversion_rate(cur, trip.currency)
    session.add(Expense(trip_id=trip.id, title=body.title.strip(), amount=round(body.amount, 2),
                        category=body.category, paid_by=body.paid_by, currency=cur, rate=rate,
                        split_between=split, spent_on=body.spent_on))
    touch(trip, session)
    session.commit()
    return serialize(trip, session, user)


@router.delete("/trips/{trip_id}/expenses/{expense_id}")
def delete_expense(trip_id: int, expense_id: int, user: User = Depends(current_user),
                   session: Session = Depends(get_session)):
    trip = load_trip(trip_id, user, session)
    exp = session.get(Expense, expense_id)
    if not exp or exp.trip_id != trip.id:
        raise HTTPException(404, "Expense not found.")
    session.delete(exp)
    touch(trip, session)
    session.commit()
    return serialize(trip, session, user)


# ---------- collaborators ----------
@router.post("/trips/{trip_id}/collaborators", status_code=201)
def invite_collaborator(trip_id: int, body: InviteIn, user: User = Depends(current_user),
                        session: Session = Depends(get_session)):
    """Give another account edit access. They must have signed up already."""
    trip = load_trip(trip_id, user, session, owner_only=True)
    invitee = session.exec(select(User).where(User.email == body.email.strip().lower())).first()
    if not invitee:
        raise HTTPException(404, "No account uses that email yet. Ask them to sign up first.")
    if invitee.id == trip.owner_id:
        raise HTTPException(400, "You already own this trip.")
    if not is_collaborator(trip, invitee, session):
        session.add(TripMember(trip_id=trip.id, user_id=invitee.id))
        if invitee.name not in trip.members:
            trip.members = [*trip.members, invitee.name]  # new list so the JSON column is saved
        touch(trip, session)
        session.commit()
    return serialize(trip, session, user)


@router.delete("/trips/{trip_id}/collaborators/{user_id}")
def remove_collaborator(trip_id: int, user_id: int, user: User = Depends(current_user),
                        session: Session = Depends(get_session)):
    """The owner can remove anyone; a collaborator can remove themselves (leave the trip)."""
    trip = load_trip(trip_id, user, session, owner_only=user_id != user.id)
    row = session.exec(select(TripMember).where(TripMember.trip_id == trip.id,
                                                TripMember.user_id == user_id)).first()
    if not row:
        raise HTTPException(404, "That person isn't a collaborator on this trip.")
    session.delete(row)
    touch(trip, session)
    session.commit()
    return {"ok": True} if user_id == user.id else serialize(trip, session, user)


@router.get("/currencies")
def list_currencies():
    return currency.supported()


# ---------- sharing ----------
@router.post("/trips/{trip_id}/share")
def share_trip(trip_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    trip = load_trip(trip_id, user, session, owner_only=True)
    if not trip.share_token:
        trip.share_token = secrets.token_urlsafe(16)  # unguessable
        session.add(trip)
        session.commit()
    return {"share_token": trip.share_token}


@router.delete("/trips/{trip_id}/share")
def unshare_trip(trip_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    trip = load_trip(trip_id, user, session, owner_only=True)
    trip.share_token = None
    session.add(trip)
    session.commit()
    return {"ok": True}


@router.get("/shared/{token}")
def view_shared(token: str, session: Session = Depends(get_session)):
    """Public, read-only view. Expenses and notes stay private."""
    trip = session.exec(select(Trip).where(Trip.share_token == token)).first()
    if not trip:
        raise HTTPException(404, "This share link is invalid or was turned off.")
    data = serialize(trip, session, include_expenses=False)
    data.pop("notes", None)
    data["read_only"] = True
    return data
