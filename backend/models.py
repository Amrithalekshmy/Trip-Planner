"""Database tables: User -> Trip -> TripStop / Expense / TripMember."""
from datetime import date, datetime, timezone

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now(timezone.utc)


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True)
    name: str
    password_hash: str
    created_at: datetime = Field(default_factory=now)


class Trip(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    title: str
    start_date: date | None = None
    travelers: int = 2
    budget_tier: str = "mid"
    currency: str = "USD"
    notes: str = ""
    # names of the people on the trip, used to split expenses
    members: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    share_token: str | None = Field(default=None, index=True, unique=True)
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class TripStop(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    trip_id: int = Field(foreign_key="trip.id", index=True)
    position: int = 0
    name: str
    country: str = ""
    lat: float
    lng: float
    airport: str = ""
    nights: int = 2
    # full destination record (vibes, costs, highlights...) as returned by /api/discover
    data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    itinerary: dict | None = Field(default=None, sa_column=Column(JSON))


class Expense(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    trip_id: int = Field(foreign_key="trip.id", index=True)
    title: str
    amount: float
    category: str = "other"
    paid_by: str
    # original currency and the rate used to convert into the trip currency
    # (None = already in trip currency). Stored so totals don't shift as rates move.
    currency: str | None = None
    rate: float | None = None
    split_between: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    spent_on: date | None = None
    created_at: datetime = Field(default_factory=now)


class TripMember(SQLModel, table=True):
    """Another account invited to edit a trip."""
    __table_args__ = (UniqueConstraint("trip_id", "user_id"),)

    id: int | None = Field(default=None, primary_key=True)
    trip_id: int = Field(foreign_key="trip.id", index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=now)
