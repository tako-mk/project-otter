from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User
from app.security import verify_password


def email_change_deadline(user: User) -> datetime | None:
    expires = user.email_change_expires_at
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires


def profile_response(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "user_type": user.user_type,
        "pending_email": user.pending_email,
        "email_change_expires_at": email_change_deadline(user),
    }


def lock_account(db: Session, current_user: User) -> User:
    version = current_user.auth_version
    user = db.scalar(
        select(User).where(User.id == current_user.id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None or user.auth_version != version:
        raise HTTPException(
            status_code=401, detail="認証情報が更新されました。再ログインしてください。",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def reauthenticate_account(db: Session, current_user: User, password: str) -> User:
    user = lock_account(db, current_user)
    if not verify_password(password, user.password_hash):
        raise HTTPException(status_code=403, detail="現在のパスワードが正しくありません。")
    return user


def clear_email_change(user: User):
    user.pending_email = None
    user.email_change_token_hash = None
    user.email_change_expires_at = None
