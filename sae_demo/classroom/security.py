from hashlib import sha256
from os import getenv
from secrets import token_urlsafe
from time import time
from typing import Annotated
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.responses import Response

from .db import Account, LoginSession, session

Db = Annotated[Session, Depends(session)]
COOKIE = "sae_session"
SESSION_SECONDS = 7 * 24 * 60 * 60
passwords = PasswordHasher(time_cost=2, memory_cost=32768, parallelism=1)
DUMMY_PASSWORD_HASH = passwords.hash(token_urlsafe(24))


def now() -> int:
    return int(time())


def same_origin(request: Request) -> None:
    source = request.headers.get("origin") or request.headers.get("referer", "")
    try:
        origin = urlsplit(source)
    except ValueError:
        raise HTTPException(403, "Open this page directly to make changes.") from None
    if origin.scheme not in {"http", "https"} or origin.netloc != request.headers.get("host"):
        raise HTTPException(403, "Open this page directly to make changes.")
    if secure_cookies() and origin.scheme != "https":
        raise HTTPException(403, "Use HTTPS to make changes.")


def secure_cookies() -> bool:
    return bool(getenv("VERCEL")) or getenv("SAE_COOKIE_SECURE") == "1"


def hash_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def check_password(password: str, password_hash: str) -> bool:
    try:
        return passwords.verify(password_hash, password)
    except VerificationError:
        return False


def authenticate(request: Request, database: Session) -> Account | None:
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 80:
        return None
    return database.scalar(
        select(Account)
        .join(LoginSession, LoginSession.account_id == Account.id)
        .where(LoginSession.token_hash == hash_token(token), LoginSession.expires_at > now())
    )


def current_account(request: Request, database: Db) -> Account:
    account = authenticate(request, database)
    if account is None:
        raise HTTPException(303, headers={"Location": "/login"})
    return account


def teacher_account(account: Annotated[Account, Depends(current_account)]) -> Account:
    if account.role != "teacher":
        raise HTTPException(403, "This page is available to teachers.")
    return account


def student_account(account: Annotated[Account, Depends(current_account)]) -> Account:
    if account.role != "student":
        raise HTTPException(403, "This page is available to students.")
    return account


def start_session(database: Session, response: Response, account_id: int) -> None:
    token = token_urlsafe(32)
    database.add(LoginSession(token_hash=hash_token(token), account_id=account_id, expires_at=now() + SESSION_SECONDS))
    database.commit()
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="lax", secure=secure_cookies())
