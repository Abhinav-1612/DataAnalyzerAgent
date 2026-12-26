"""Account registration, signed sessions and cookie origin enforcement."""

import re
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database.session import get_db
from app.models import LoginSession, User

router = APIRouter(prefix="/auth", tags=["authentication"])
Database = Annotated[Session, Depends(get_db)]
COOKIE = "insightforge_session"
ISSUER = "insightforge"
SIGNING_KEY = settings.auth_jwt_secret.get_secret_value() or token_urlsafe(48)
PASSWORDS = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_HASH = PASSWORDS.hash(token_urlsafe(32))
_local_attempts: dict[str, list[float]] = {}
_attempts_lock = Lock()


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    email: str = Field(min_length=3, max_length=254)
    password: SecretStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[^@\s]{1,64}@[a-z0-9][a-z0-9.-]*\.[a-z0-9]{2,}", value):
            raise ValueError("Enter a valid email address.")
        return value

    @field_validator("password")
    @classmethod
    def bound_password(cls, value: SecretStr) -> SecretStr:
        if not 12 <= len(value.get_secret_value()) <= 128:
            raise ValueError("Use a password between 12 and 128 characters.")
        return value


class Account(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str


class SessionResponse(BaseModel):
    user: Account
    access_token: str | None = None
    token_type: Literal["bearer"] | None = None


def _origin(request: Request, *, required: bool = False) -> None:
    origin = request.headers.get("origin")
    if (required or origin is not None) and origin not in settings.cors_origins:
        raise HTTPException(403, "Request origin is not allowed.")


def _limit_attempts(request: Request) -> None:
    _origin(request)
    peer = request.client.host if request.client else "unknown"
    now = monotonic()
    with _attempts_lock:
        expired = [ip for ip, times in _local_attempts.items() if times[-1] <= now - 60]
        for ip in expired:
            del _local_attempts[ip]
        if len(_local_attempts) >= 2048 and peer not in _local_attempts:
            raise HTTPException(429, "Too many authentication requests.", headers={"Retry-After": "60"})
        attempts = [time for time in _local_attempts.get(peer, []) if time > now - 60]
        if len(attempts) >= 20:
            raise HTTPException(429, "Too many authentication attempts. Try again shortly.", headers={"Retry-After": "60"})
        _local_attempts[peer] = [*attempts, now]


def _issue(db: Session, user: User, response: Response, transport: Literal["cookie", "bearer"]) -> SessionResponse:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=settings.auth_session_minutes)
    sid = str(uuid4())
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id, LoginSession.expires_at <= now))
    db.add(LoginSession(id=sid, user_id=user.id, expires_at=expires))
    token = jwt.encode(
        {"sub": str(user.id), "jti": sid, "iat": now, "exp": expires, "iss": ISSUER, "aud": ISSUER},
        SIGNING_KEY, algorithm="HS256",
    )
    account = Account.model_validate(user)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    if transport == "bearer":
        return SessionResponse(user=account, access_token=token, token_type="bearer")
    response.set_cookie(COOKIE, token, max_age=settings.auth_session_minutes * 60, httponly=True,
                        secure=settings.auth_cookie_secure, samesite="strict", path="/api")
    return SessionResponse(user=account)


def _unauthorized() -> HTTPException:
    return HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})


def identity(request: Request, db: Database) -> tuple[User, LoginSession]:
    header = request.headers.get("authorization")
    if header:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer":
            raise _unauthorized()
    else:
        token = request.cookies.get(COOKIE, "")
        if token and request.method not in {"GET", "HEAD", "OPTIONS"}:
            _origin(request, required=True)
    if not token or len(token) > 4096:
        raise _unauthorized()
    try:
        claims = jwt.decode(token, SIGNING_KEY, algorithms=["HS256"], issuer=ISSUER, audience=ISSUER,
                            options={"require": ["sub", "jti", "iat", "exp"]})
        user_id = int(claims["sub"])
    except (jwt.InvalidTokenError, TypeError, ValueError):
        raise _unauthorized() from None
    session = db.execute(select(User, LoginSession).join(LoginSession, LoginSession.user_id == User.id).where(
        User.id == user_id, LoginSession.id == claims["jti"], LoginSession.expires_at > datetime.now(timezone.utc),
    )).first()
    if session is None:
        raise _unauthorized()
    return session[0], session[1]


Identity = Annotated[tuple[User, LoginSession], Depends(identity)]


def current_user(auth: Identity) -> User:
    return auth[0]


CurrentUser = Annotated[User, Depends(current_user)]


@router.post("/register", status_code=201, dependencies=[Depends(_limit_attempts)], response_model_exclude_none=True)
def register(payload: Credentials, response: Response, db: Database, transport: Literal["cookie", "bearer"] = "cookie") -> SessionResponse:
    if not settings.auth_allow_registration:
        raise HTTPException(403, "Registration is disabled.")
    user = User(email=payload.email, password_hash=PASSWORDS.hash(payload.password.get_secret_value()))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists.") from None
    return _issue(db, user, response, transport)


@router.post("/login", dependencies=[Depends(_limit_attempts)], response_model_exclude_none=True)
def login(payload: Credentials, response: Response, db: Database, transport: Literal["cookie", "bearer"] = "cookie") -> SessionResponse:
    user = db.scalar(select(User).where(User.email == payload.email))
    try:
        PASSWORDS.verify(user.password_hash if user else DUMMY_HASH, payload.password.get_secret_value())
    except (VerificationError, InvalidHashError):
        raise HTTPException(401, "Invalid email or password.") from None
    if user is None:
        raise HTTPException(401, "Invalid email or password.")
    if PASSWORDS.check_needs_rehash(user.password_hash):
        user.password_hash = PASSWORDS.hash(payload.password.get_secret_value())
    return _issue(db, user, response, transport)


@router.get("/me")
def me(user: CurrentUser, response: Response) -> Account:
    response.headers["Cache-Control"] = "no-store"
    return Account.model_validate(user)


@router.post("/logout", status_code=204)
def logout(auth: Identity, response: Response, db: Database) -> None:
    db.delete(auth[1])
    db.commit()
    response.delete_cookie(COOKIE, path="/api", httponly=True, secure=settings.auth_cookie_secure, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
