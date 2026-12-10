import os
from urllib.parse import urlsplit


def validate_http_url(value, *, origin_only=False):
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ValueError("公開URLの形式を確認してください。") from None
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or (origin_only and parsed.path not in ("", "/"))
            or (parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"))):
        raise ValueError("公開URLにはHTTPSのURLを設定してください（localhostの開発用HTTPを除く）。")
    return value.rstrip("/")


def cors_origins():
    origins = [item.strip() for item in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if item.strip()]
    return [validate_http_url(item, origin_only=True) for item in origins]


def public_ui_url():
    configured = os.getenv("APP_UI_URL", "").strip()
    if configured:
        validate_http_url(configured)
        return configured
    return os.getenv("APP_BASE_URL", "http://127.0.0.1:8000").rstrip("/") + "/ui"


def validate_production():
    environment = os.getenv("APP_ENV", "development")
    if environment not in ("development", "production"):
        raise ValueError("APP_ENVにはdevelopmentまたはproductionを設定してください。")
    if environment == "production" and len(os.getenv("JWT_SECRET_KEY", "")) < 32:
        raise ValueError("公開環境では32文字以上のランダムなJWT_SECRET_KEYを設定してください。")
