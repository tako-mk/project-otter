import os
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit

from fastapi import HTTPException
from app.services.deployment import public_ui_url


class SMTPMailer:
    def __init__(
        self, host: str, port: int, sender: str, username: str,
        password: str, security: str, app_url: str, ui_url: str | None = None,
    ):
        self.host = host
        self.port = port
        self.sender = sender
        self.username = username
        self.password = password
        self.security = security
        self.app_url = app_url
        self.ui_url = ui_url or app_url + "/ui"

    def send_confirmation(self, recipient: str, token: str):
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = recipient
        message["Subject"] = "supportter メールアドレス変更の確認"
        url = self.ui_url + "#email-change=" + token
        message.set_content(
            "supportterのメールアドレス変更を確認してください。\n\n"
            + url + "\n\nこのリンクは30分間有効で、一度だけ使用できます。"
            "\n変更を依頼していない場合、このメールを破棄してください。"
        )
        context = ssl.create_default_context()
        try:
            if self.security == "ssl":
                connection = smtplib.SMTP_SSL(
                    self.host, self.port, timeout=15, context=context,
                )
            else:
                connection = smtplib.SMTP(self.host, self.port, timeout=15)
            with connection as client:
                if self.security == "starttls":
                    client.starttls(context=context)
                if self.username:
                    client.login(self.username, self.password)
                rejected = client.send_message(message)
                if rejected:
                    raise smtplib.SMTPRecipientsRefused(rejected)
        except (OSError, smtplib.SMTPException):
            raise HTTPException(
                status_code=502, detail="確認メールを送信できませんでした。時間を置いて再度お試しください。",
            ) from None


def get_mailer() -> SMTPMailer:
    host = os.getenv("SMTP_HOST", "")
    sender = os.getenv("SMTP_FROM", "")
    username = os.getenv("SMTP_USER", "")
    password = os.getenv("SMTP_PASSWORD", "")
    security = os.getenv("SMTP_SECURITY", "starttls")
    app_url = os.getenv("APP_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    parsed = urlsplit(app_url)
    if (
        not host or not sender or security not in ("starttls", "ssl")
        or bool(username) != bool(password)
        or parsed.scheme not in ("https", "http") or not parsed.hostname
        or parsed.username or parsed.password or parsed.query or parsed.fragment
        or parsed.path
        or (parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"))
    ):
        raise HTTPException(
            status_code=503, detail="メール送信設定（SMTP）とAPP_BASE_URLを管理者が設定してください。",
        )
    try:
        port = int(os.getenv("SMTP_PORT", "465" if security == "ssl" else "587"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=503, detail="SMTP_PORTを正しく設定してください。") from None
    try:
        ui_url = public_ui_url()
    except ValueError:
        raise HTTPException(503, "APP_UI_URLの公開URLを確認してください。") from None
    return SMTPMailer(host, port, sender, username, password, security, app_url, ui_url)
