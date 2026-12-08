"""Password verification and revocable browser sessions scoped to staff identity."""

import hashlib
import hmac
import os
import secrets
from datetime import timedelta
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Response
from sqlalchemy import delete, select

from .db import Db, utcnow
from .models import LoginSession, Staff, Workspace


COOKIE_NAME = "servicepilot_session"
SESSION_DURATION = timedelta(hours=12)
DUMMY_SALT = bytes.fromhex("133a86128d0e9c5250c9a7afe04521cc")
SERVER_SECURE_COOKIE = os.getenv("PILOT_SECURE_COOKIE", "").lower() in {"1", "true"}


def configured_model_admin_emails() -> frozenset[str]:
    return frozenset(
        email.strip().casefold()
        for email in os.getenv("PILOT_MODEL_ADMIN_EMAILS", "").split(",")
        if email.strip()
    )


def password_digest(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=32768, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{password_digest(password, salt).hex()}"


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def staff_view(db: Db, staff: Staff) -> dict:
    workspace = db.get(Workspace, staff.workspace_id)
    return {
        "id": staff.id,
        "email": staff.email,
        "name": staff.name,
        "role": staff.role,
        "workspace": workspace.name,
    }


def authenticate(db: Db, email: str, password: str, response: Response) -> dict:
    staff = db.scalar(select(Staff).where(Staff.email == email.strip().lower()))
    if staff is not None:
        salt, expected = map(bytes.fromhex, staff.password_hash.split(":"))
    else:
        salt, expected = DUMMY_SALT, bytes(32)
    if not hmac.compare_digest(password_digest(password, salt), expected) or staff is None:
        raise HTTPException(401, "邮箱或密码有误")

    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.execute(delete(LoginSession).where(LoginSession.staff_id == staff.id, LoginSession.expires_at <= now))
    db.add(LoginSession(token_hash=token_digest(token), staff_id=staff.id, expires_at=now + SESSION_DURATION))
    result = staff_view(db, staff)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        COOKIE_NAME, token, max_age=int(SESSION_DURATION.total_seconds()), path="/",
        httponly=True, secure=SERVER_SECURE_COOKIE, samesite="strict",
    )
    return result


SessionToken = Annotated[str | None, Cookie(alias=COOKIE_NAME)]


def current_actor(db: Db, session_token: SessionToken = None) -> Staff:
    if session_token:
        staff = db.scalar(
            select(Staff)
            .join(LoginSession, LoginSession.staff_id == Staff.id)
            .where(LoginSession.token_hash == token_digest(session_token), LoginSession.expires_at > utcnow())
        )
        if staff:
            return staff
    raise HTTPException(401, "请登录工作台")


Actor = Annotated[Staff, Depends(current_actor)]


def revoke_session(db: Db, response: Response, session_token: SessionToken = None):
    if session_token:
        db.execute(delete(LoginSession).where(LoginSession.token_hash == token_digest(session_token)))
        db.commit()
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, secure=SERVER_SECURE_COOKIE, samesite="strict")
