import hashlib
import math
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.user import EmailChangeConfirm, EmailChangeRequest, PasswordChangeRequest
from app.security import create_access_token, hash_password, verify_password
from app.services.account import (
    clear_email_change, email_change_deadline, lock_account,
    profile_response, reauthenticate_account,
)
from app.services.auth_services import get_current_user
from app.services.mailer import SMTPMailer, get_mailer

router = APIRouter(prefix="/auth", tags=["settings"])
DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
Mailer = Annotated[SMTPMailer, Depends(get_mailer)]
EMAIL_CHANGE_LIFETIME = timedelta(minutes=30)


@router.post("/me/email-change")
def request_email_change(
    payload: EmailChangeRequest, db: DBSession, current_user: CurrentUser, mailer: Mailer,
):
    user = reauthenticate_account(db, current_user, payload.current_password.get_secret_value())
    address = str(payload.email)
    if address == user.email:
        raise HTTPException(status_code=400, detail="現在と異なるメールアドレスを入力してください。")
    if db.scalar(select(User.id).where(User.email == address, User.id != user.id)):
        raise HTTPException(status_code=409, detail="このメールアドレスは既に使われています。")
    now = datetime.now(timezone.utc)
    previous_deadline = email_change_deadline(user)
    if previous_deadline is not None:
        since_request = (now - (previous_deadline - EMAIL_CHANGE_LIFETIME)).total_seconds()
        if since_request < 60:
            retry_after = max(1, math.ceil(60 - since_request))
            raise HTTPException(
                status_code=429, detail="確認メールの再送は1分ほど待ってからお試しください。",
                headers={"Retry-After": str(retry_after)},
            )
    token = secrets.token_urlsafe(32)
    mailer.send_confirmation(address, token)
    user.pending_email = address
    user.email_change_token_hash = hashlib.sha256(token.encode()).hexdigest()
    user.email_change_expires_at = now + EMAIL_CHANGE_LIFETIME
    try:
        db.flush()
        response = {"user": profile_response(user), "message": "新しいメールアドレスへ確認メールを送りました。30分以内にリンクを開いてください。"}
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503, detail="確認メールの登録に失敗しました。再度お試しください。",
        ) from None
    return response


@router.delete("/me/email-change")
def cancel_email_change(db: DBSession, current_user: CurrentUser):
    user = lock_account(db, current_user)
    clear_email_change(user)
    db.flush()
    response = profile_response(user)
    db.commit()
    return response


@router.post("/email-change/confirm")
def confirm_email_change(payload: EmailChangeConfirm, db: DBSession):
    digest = hashlib.sha256(payload.token.get_secret_value().encode()).hexdigest()
    user = db.scalar(
        select(User).where(User.email_change_token_hash == digest).with_for_update()
    )
    if user is None or not user.pending_email:
        raise HTTPException(status_code=400, detail="確認リンクが無効か、既に使用されています。")
    deadline = email_change_deadline(user)
    if deadline is None or deadline <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="確認リンクの有効期限が切れています。設定画面から再送してください。")
    user.email = user.pending_email
    user.auth_version += 1
    clear_email_change(user)
    try:
        db.flush()
        response = {"email": user.email, "message": "メールアドレスを変更しました。新しいメールアドレスでログインしてください。"}
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="このメールアドレスは既に使われています。") from None
    return response


@router.patch("/me/password")
def change_password(payload: PasswordChangeRequest, db: DBSession, current_user: CurrentUser):
    user = reauthenticate_account(db, current_user, payload.current_password.get_secret_value())
    new_password = payload.new_password.get_secret_value()
    if verify_password(new_password, user.password_hash):
        raise HTTPException(status_code=400, detail="現在と異なるパスワードを入力してください。")
    user.password_hash = hash_password(new_password)
    user.auth_version += 1
    clear_email_change(user)
    db.flush()
    response = {
        "user": profile_response(user),
        "access_token": create_access_token(user.id, user.auth_version),
        "token_type": "bearer",
    }
    db.commit()
    return response
