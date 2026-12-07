import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from pwdlib import PasswordHash
from sqlalchemy import select

from app.models.auth import UserSession

password_hasher = PasswordHash.recommended()

SESSION_HOURS = 12
COOKIE_NAME = "marineguard_session"


def hash_password(password):
    return password_hasher.hash(password)


def verify_password(password, password_hash):
    return password_hasher.verify(password, password_hash)


def token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(db, user):
    token = secrets.token_urlsafe(48)

    session = UserSession(
        user_id=user.id,
        token_hash=token_digest(token),
        expires_at=datetime.now(timezone.utc)
        + timedelta(hours=SESSION_HOURS),
    )

    db.add(session)
    db.commit()

    return token


def find_session(db, token):
    if not token:
        return None

    session = db.scalar(
        select(UserSession).where(
            UserSession.token_hash == token_digest(token),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > datetime.now(timezone.utc),
        )
    )

    return session
