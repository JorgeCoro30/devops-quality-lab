from hmac import compare_digest, digest
from secrets import token_urlsafe
from time import time

from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from sqlalchemy import delete
from sqlalchemy.orm import Session

from .models import LoginSession

SESSION_COOKIE = "helpdesk_session"
LOGIN_COOKIE = "helpdesk_login"
SESSION_SECONDS = 8 * 60 * 60
PASSWORDS = PasswordHash.recommended()
DUMMY_HASH = PASSWORDS.hash(token_urlsafe(32))


def password_matches(password: str, stored_hash: str) -> bool:
    try:
        return PASSWORDS.verify(password, stored_hash)
    except (UnknownHashError, ValueError):
        return False


class SessionTokens:
    def __init__(self, secret: str):
        self.key = secret.encode()

    def session_key(self, token: str) -> str:
        return digest(self.key, ("session:" + token).encode(), "sha256").hex()

    def csrf_token(self, token: str) -> str:
        return digest(self.key, ("csrf:" + token).encode(), "sha256").hex()

    def valid_csrf(self, cookie: str | None, submitted: str) -> bool:
        return bool(cookie and len(submitted) == 64 and submitted.isascii()
                    and compare_digest(self.csrf_token(cookie), submitted))

    def start(self, db: Session, user_id: int, previous_token: str | None) -> str:
        now = int(time())
        db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
        if previous_token:
            db.execute(delete(LoginSession).where(LoginSession.token_hash == self.session_key(previous_token)))
        token = token_urlsafe(32)
        db.add(LoginSession(token_hash=self.session_key(token), user_id=user_id, expires_at=now + SESSION_SECONDS))
        db.commit()
        return token

    def current(self, db: Session, token: str | None) -> LoginSession | None:
        session = db.get(LoginSession, self.session_key(token)) if token else None
        return session if session and session.expires_at > time() else None
