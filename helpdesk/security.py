from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from time import time

from pwdlib import PasswordHash
from sqlalchemy import delete
from sqlalchemy.orm import Session

from .models import LoginSession

SESSION_COOKIE = "helpdesk_session"
LOGIN_COOKIE = "helpdesk_login"
SESSION_SECONDS = 8 * 60 * 60
PASSWORDS = PasswordHash.recommended()
DUMMY_HASH = PASSWORDS.hash(token_urlsafe(32))


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def csrf_token(value: str) -> str:
    return digest("csrf:" + value)


def valid_csrf(cookie: str | None, submitted: str) -> bool:
    return bool(cookie and submitted.isascii() and compare_digest(csrf_token(cookie), submitted))


def start_session(db: Session, user_id: int, previous_token: str | None) -> str:
    now = int(time())
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
    if previous_token:
        db.execute(delete(LoginSession).where(LoginSession.token_hash == digest(previous_token)))
    token = token_urlsafe(32)
    db.add(LoginSession(token_hash=digest(token), user_id=user_id, expires_at=now + SESSION_SECONDS))
    db.commit()
    return token


def current_session(db: Session, token: str | None) -> LoginSession | None:
    session = db.get(LoginSession, digest(token)) if token else None
    return session if session and session.expires_at > time() else None
