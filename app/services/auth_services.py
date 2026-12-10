from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.security import bearer_scheme, decode_access_token


def get_token_user(token: str, db: Session) -> User | None:
    payload = decode_access_token(token)
    if payload is None:
        return None
    user = db.get(User, int(payload["sub"]))
    if user is None or user.auth_version != payload.get("ver", 0):
        return None
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    user = get_token_user(credentials.credentials, db) if credentials else None
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="認証に失敗しました。もう一度ログインしてください。",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
