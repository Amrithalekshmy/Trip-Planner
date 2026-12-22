"""
Accounts and login sessions.

Passwords: never stored as-is. We store a salted scrypt hash (Python's standard
library). scrypt is deliberately slow, which makes guessing passwords expensive.

Sessions: after login we set an HttpOnly cookie containing the user id, signed
with SECRET_KEY by itsdangerous. JavaScript can't read it (HttpOnly), and nobody
can forge it without the secret. SameSite=Lax stops other sites from making
logged-in POST requests on your behalf (CSRF).
"""
import hashlib
import hmac
import secrets

from fastapi import Depends, HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlmodel import Session

from backend import config
from backend.db import get_session
from backend.models import User

COOKIE = "session"
MAX_AGE = 60 * 60 * 24 * 30  # 30 days
_signer = URLSafeTimedSerializer(config.SECRET_KEY, salt="session")

# scrypt cost settings (OWASP-recommended minimums)
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=_N, r=_R, p=_P)
    return hmac.compare_digest(digest.hex(), digest_hex)  # constant-time compare


def start_session(response: Response, user: User) -> None:
    token = _signer.dumps({"uid": user.id})
    response.set_cookie(COOKIE, token, max_age=MAX_AGE, httponly=True, samesite="lax",
                        secure=config.COOKIE_SECURE)


def end_session(response: Response) -> None:
    response.delete_cookie(COOKIE)


def optional_user(request: Request, session: Session = Depends(get_session)) -> User | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        data = _signer.loads(token, max_age=MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    return session.get(User, data.get("uid"))


def current_user(user: User | None = Depends(optional_user)) -> User:
    """Use as a dependency on routes that require login."""
    if user is None:
        raise HTTPException(401, "Please sign in first.")
    return user
