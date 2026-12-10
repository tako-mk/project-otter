import os
import secrets
from passlib.context import CryptContext
from jose import jwt, JWTError
from datetime import datetime, timedelta, timezone
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User

# JWT認証用アクセストークン関係の定義
SECRET_KEY = os.getenv("JWT_SECRET_KEY") or secrets.token_urlsafe(48)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

# ヘッダからアクセストークンを取り出す
bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT")

# パスワード
pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto"
)

# パスワードハッシュ化関数
def hash_password(password: str) -> str:
    return pwd_context.hash(password)

# パスワード認証関数
def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(user_id: int, auth_version: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    return jwt.encode(
        {"sub": str(user_id), "exp": expire, "ver": auth_version},
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


def decode_access_token(token: str) -> dict | None:
    try:
        payload = jwt.decode(
            token, SECRET_KEY, algorithms=[ALGORITHM],
            options={"require_exp": True, "require_sub": True},
        )
        version = payload.get("ver", 0)
        if int(payload["sub"]) <= 0 or type(version) is not int or version < 0:
            return None
        return payload
    except (JWTError, ValueError, TypeError):
        return None


def verify_token(token: str):
    payload = decode_access_token(token)
    return int(payload["sub"]) if payload else None
