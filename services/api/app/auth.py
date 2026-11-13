import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.db import SessionLocal
from app.models import User, Membership

hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)

def hash_password(password: str) -> str:
    return hasher.hash(password)

def verify_password(password: str, stored_hash: str) -> bool:
    try:
        return bool(hasher.verify(stored_hash, password))
    except (VerifyMismatchError, VerificationError, ValueError):
        return False

def database():
    with SessionLocal() as db:
        yield db

Db = Annotated[Session, Depends(database)]

def token_secret() -> str:
    secret = get_settings().jwt_secret
    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return secret

def issue_access_token(user_id: uuid.UUID) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "iss": s.jwt_issuer, "aud": "tellsmith-api", "iat": now,
               "exp": now + timedelta(minutes=s.access_token_minutes), "jti": str(uuid.uuid4())}
    return jwt.encode(payload, token_secret(), algorithm="HS256")

def current_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)], db: Db) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required", headers={"WWW-Authenticate": "Bearer"})
    try:
        s = get_settings()
        claims = jwt.decode(credentials.credentials, token_secret(), algorithms=["HS256"],
                            audience="tellsmith-api", issuer=s.jwt_issuer, options={"require": ["sub", "exp", "iss", "aud"]})
        uid = uuid.UUID(claims["sub"])
    except (InvalidTokenError, ValueError, KeyError):
        raise HTTPException(status_code=401, detail="Invalid or expired token", headers={"WWW-Authenticate": "Bearer"}) from None
    user = db.get(User, uid)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid user session")
    return user

CurrentUser = Annotated[User, Depends(current_user)]

def require_membership(db: Session, user: User, org_id: uuid.UUID, roles: set[str] | None = None) -> Membership:
    membership = db.scalar(select(Membership).where(Membership.organization_id == org_id, Membership.user_id == user.id))
    if membership is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    if roles is not None and membership.role not in roles:
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return membership
