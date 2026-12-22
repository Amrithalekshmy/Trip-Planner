from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from backend.auth import current_user, end_session, hash_password, start_session, verify_password
from backend.db import get_session
from backend.models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignupIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    email: str = Field(..., pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(..., min_length=8, max_length=200)


class LoginIn(BaseModel):
    email: str
    password: str


def public(user: User) -> dict:
    return {"id": user.id, "name": user.name, "email": user.email}


@router.post("/signup")
def signup(body: SignupIn, response: Response, session: Session = Depends(get_session)):
    email = body.email.strip().lower()
    if session.exec(select(User).where(User.email == email)).first():
        raise HTTPException(409, "An account with this email already exists.")
    user = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password))
    session.add(user)
    session.commit()
    session.refresh(user)
    start_session(response, user)
    return public(user)


@router.post("/login")
def login(body: LoginIn, response: Response, session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.email == body.email.strip().lower())).first()
    # same message either way, so nobody can probe which emails have accounts
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password.")
    start_session(response, user)
    return public(user)


@router.post("/logout")
def logout(response: Response):
    end_session(response)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return public(user)
