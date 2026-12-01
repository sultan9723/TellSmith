import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import AuthSession, Membership, User

hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        return bool(hasher.verify(stored_hash, password))
    except (VerifyMismatchError, VerificationError, ValueError):
        return False


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def database():
    with SessionLocal() as db:
        yield db


Db = Annotated[Session, Depends(database)]


@dataclass
class SessionContext:
    user: User
    session: AuthSession


def create_session(db: Session, user: User) -> tuple[AuthSession, str, str]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    verifier = secrets.token_urlsafe(32)
    csrf_token = _sha256("csrf:" + verifier)
    session = AuthSession(
        id=uuid.uuid4(), user_id=user.id, verifier_hash=_sha256(verifier), csrf_hash=_sha256(csrf_token),
        last_seen_at=now, idle_expires_at=now + timedelta(minutes=settings.session_idle_minutes),
        absolute_expires_at=now + timedelta(days=settings.session_absolute_days),
    )
    db.add(session)
    return session, f"{session.id}.{verifier}", csrf_token


def set_session_cookie(response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(key=settings.session_cookie_name, value=token, httponly=True,
                        secure=settings.session_cookie_secure, samesite="lax", path="/",
                        max_age=settings.session_absolute_days * 86400)


def clear_session_cookie(response) -> None:
    response.delete_cookie(key=get_settings().session_cookie_name, path="/")


def current_session(request: Request, db: Db) -> SessionContext:
    raw_token = request.cookies.get(get_settings().session_cookie_name)
    if not raw_token or "." not in raw_token:
        raise HTTPException(status_code=401, detail="Authentication required")
    selector, verifier = raw_token.split(".", 1)
    try:
        session_id = uuid.UUID(selector)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid session") from None
    session = db.get(AuthSession, session_id)
    now = datetime.now(timezone.utc)
    if (session is None or session.revoked_at is not None or session.idle_expires_at <= now
            or session.absolute_expires_at <= now or not hmac.compare_digest(session.verifier_hash, _sha256(verifier))):
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    user = db.get(User, session.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid session")
    session.last_seen_at = now
    session.idle_expires_at = min(now + timedelta(minutes=get_settings().session_idle_minutes), session.absolute_expires_at)
    db.commit()
    return SessionContext(user=user, session=session)


CurrentSession = Annotated[SessionContext, Depends(current_session)]


def require_csrf(request: Request, context: CurrentSession) -> SessionContext:
    origin = request.headers.get("origin")
    # Generated previews are served by the API itself.  Permit that same
    # trusted origin in addition to the configured frontend origins; the
    # synchronizer token check below remains mandatory.
    api_origin = f"{request.url.scheme}://{request.url.netloc}"
    same_origin = origin == api_origin and request.url.hostname in get_settings().allowed_hosts
    if origin not in get_settings().allowed_origins and not same_origin:
        raise HTTPException(status_code=403, detail="Invalid request origin")
    token = request.headers.get("x-csrf-token")
    if not token or not hmac.compare_digest(context.session.csrf_hash, _sha256(token)):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    return context


CsrfProtectedSession = Annotated[SessionContext, Depends(require_csrf)]


def require_membership(db: Session, user: User, org_id: uuid.UUID, roles: set[str] | None = None) -> Membership:
    membership = db.scalar(select(Membership).where(Membership.organization_id == org_id, Membership.user_id == user.id))
    if membership is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    if roles is not None and membership.role not in roles:
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return membership
