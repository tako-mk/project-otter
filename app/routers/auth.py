from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.user import UserCreate, UserLogin, UserUpdate
from app.security import hash_password, verify_password, create_access_token
from app.services.auth_services import get_current_user, get_token_user
from app.services.account import profile_response

router = APIRouter(prefix="/auth", tags=["auth"])

@router.post("/register")
def register(user: UserCreate, db: Session = Depends(get_db)):

    db_user = User(
        username=user.username,
        email=user.email,
        password_hash=hash_password(user.password),
        user_type=user.user_type
    )

    db.add(db_user)
    db.commit()

    return {"message": "user created"}

@router.post("/login")
def login(user: UserLogin, db: Session = Depends(get_db)):

    db_user = db.query(User).filter(User.email == user.email).first()

    if db_user is None:
        raise HTTPException(status_code=400, detail="そのメールアドレスは登録されていません")

    if verify_password(user.password, db_user.password_hash):
        token = create_access_token(
            db_user.id, db_user.auth_version
        )

        return {
            "access_token": token,
            "token_type": "bearer"
        }
    else:
        raise HTTPException(status_code=401, detail="メールアドレスまたはパスワードが違います")

@router.get("/me")
def me(current_user: User = Depends(get_current_user)):
    return profile_response(current_user)

@router.patch("/me")
def update_me(
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_user.username = payload.username
    db.flush()
    response = me(current_user)
    db.commit()
    return response


@router.get("/test-token")
def test_token(token: str, db: Session = Depends(get_db)):
    user = get_token_user(token, db)
    return user.id if user else None