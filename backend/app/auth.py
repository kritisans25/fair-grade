"""Authentication (argon2 + signed httpOnly session cookie) and ownership checks."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlmodel import Session, select

from .config import settings
from .db import get_session
from .models import Question, User

SESSION_COOKIE = "fairgrade_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7  # 7 days
_SALT = "fairgrade-session-v1"

_pwd = PasswordHash((Argon2Hasher(),))
_DUMMY_HASH = _pwd.hash("not-a-real-password-padding")


def hash_password(password: str) -> str:
    return _pwd.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _pwd.verify(password, password_hash)


def verify_dummy(password: str) -> None:
    """Spend argon2 work on unknown emails so login timing stays uniform."""
    _pwd.verify(password, _DUMMY_HASH)


def require_session_secret() -> str:
    secret = settings.session_secret.strip()
    if not secret:
        raise RuntimeError("SESSION_SECRET must be set in environment or backend/.env")
    return secret


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(require_session_secret(), salt=_SALT)


def sign_session(user_id: int) -> str:
    return _serializer().dumps({"uid": user_id})


def unsign_session(token: str) -> int | None:
    try:
        data = _serializer().loads(token, max_age=SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    uid = data.get("uid") if isinstance(data, dict) else None
    return uid if isinstance(uid, int) else None


def set_session_cookie(response: Response, user_id: int) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=sign_session(user_id),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def get_current_user(
    request: Request,
    session: Session = Depends(get_session),
) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(401, "Authentication required")
    uid = unsign_session(token)
    if uid is None:
        raise HTTPException(401, "Authentication required")
    user = session.get(User, uid)
    if user is None:
        raise HTTPException(401, "Authentication required")
    return user


def get_owned_question(question_id: int, user: User, session: Session) -> Question:
    """Return a question only if it belongs to `user`; return 404 otherwise."""
    q = session.exec(
        select(Question).where(Question.id == question_id, Question.owner_id == user.id)
    ).first()
    if q is None:
        raise HTTPException(404, "Question not found")
    return q
