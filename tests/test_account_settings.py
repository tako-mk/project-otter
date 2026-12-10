from datetime import datetime, timedelta, timezone
import hashlib
import os
import smtplib
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from jose import jwt
from sqlalchemy.orm import Session

from app.main import app
from app.models import User
from app.security import ALGORITHM, SECRET_KEY, hash_password, verify_password
from app.services.mailer import SMTPMailer, get_mailer


class AccountSettingsTests(unittest.TestCase):
    current_password = "Current-password-2026"
    new_password = "Updated-password-2026"

    @classmethod
    def setUpClass(cls):
        cls.password_hash = hash_password(cls.current_password)

    def setUp(self):
        from test_assignments import AssignmentAPITests

        self.fixture = AssignmentAPITests()
        self.fixture.setUp()
        self.client = self.fixture.client
        self.headers = self.fixture.student
        self.mailer = Mock(spec=SMTPMailer)
        app.dependency_overrides[get_mailer] = lambda: self.mailer
        with Session(self.fixture.engine) as session:
            session.get(User, 1).password_hash = self.password_hash
            session.get(User, 2).password_hash = self.password_hash
            session.get(User, 3).email = "taken@example.com"
            session.commit()

    def tearDown(self):
        self.fixture.tearDown()

    def request_change(self, email="updated@example.com", password=None):
        return self.client.post(
            "/auth/me/email-change", headers=self.headers,
            json={"email": email, "current_password": password or self.current_password},
        )

    def confirmation_token(self):
        return self.mailer.send_confirmation.call_args.args[1]

    def password_payload(self, new=None, current=None):
        value = new if new is not None else self.new_password
        return {
            "current_password": current if current is not None else self.current_password,
            "new_password": value, "confirm_password": value,
        }

    def test_email_change_is_pending_until_confirmation(self):
        response = self.request_change()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["user"]["email"], "user2@example.invalid")
        self.assertEqual(response.json()["user"]["pending_email"], "updated@example.com")
        self.assertNotIn("token", response.json())
        token = self.confirmation_token()
        with Session(self.fixture.engine) as session:
            user = session.get(User, 2)
            self.assertEqual(user.email, "user2@example.invalid")
            self.assertEqual(user.email_change_token_hash, hashlib.sha256(token.encode()).hexdigest())
            self.assertNotEqual(user.email_change_token_hash, token)
            self.assertEqual(user.auth_version, 0)

    def test_confirmation_changes_login_and_invalidates_existing_sessions(self):
        self.assertEqual(self.request_change().status_code, 200)
        token = self.confirmation_token()
        confirmed = self.client.post("/auth/email-change/confirm", json={"token": token})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertEqual(confirmed.json()["email"], "updated@example.com")
        self.assertEqual(self.client.get("/auth/me", headers=self.headers).status_code, 401)
        old_token = self.headers["Authorization"].removeprefix("Bearer ")
        self.assertIsNone(self.client.get("/auth/test-token", params={"token": old_token}).json())
        self.assertEqual(self.client.post("/auth/email-change/confirm", json={"token": token}).status_code, 400)
        old_login = self.client.post("/auth/login", json={
            "email": "user2@example.invalid", "password": self.current_password,
        })
        self.assertEqual(old_login.status_code, 400)
        login = self.client.post("/auth/login", json={
            "email": "updated@example.com", "password": self.current_password,
        })
        self.assertEqual(login.status_code, 200)
        profile = self.client.get("/auth/me", headers={
            "Authorization": "Bearer " + login.json()["access_token"],
        }).json()
        self.assertEqual(profile["user_type"], "student")
        self.assertIsNone(profile["pending_email"])

    def test_wrong_current_password_is_rejected_without_logging_out(self):
        response = self.request_change(password="wrong-password")
        self.assertEqual(response.status_code, 403)
        response = self.client.patch(
            "/auth/me/password", headers=self.headers,
            json=self.password_payload(current="wrong-password"),
        )
        self.assertEqual(response.status_code, 403)
        self.mailer.send_confirmation.assert_not_called()
        self.assertEqual(self.client.get("/auth/me", headers=self.headers).status_code, 200)

    def test_duplicate_email_and_invalid_format_are_rejected(self):
        self.assertEqual(self.request_change("taken@example.com").status_code, 409)
        self.assertEqual(self.request_change("not-an-email").status_code, 422)
        self.mailer.send_confirmation.assert_not_called()

    def test_email_conflict_at_confirmation_preserves_original_account(self):
        self.assertEqual(self.request_change().status_code, 200)
        token = self.confirmation_token()
        with Session(self.fixture.engine) as session:
            session.get(User, 3).email = "updated@example.com"
            session.commit()
        response = self.client.post("/auth/email-change/confirm", json={"token": token})
        self.assertEqual(response.status_code, 409)
        with Session(self.fixture.engine) as session:
            user = session.get(User, 2)
            self.assertEqual(user.email, "user2@example.invalid")
            self.assertEqual(user.auth_version, 0)
            self.assertIsNotNone(user.email_change_token_hash)

    def test_cooldown_and_cancellation(self):
        self.assertEqual(self.request_change().status_code, 200)
        token = self.confirmation_token()
        response = self.request_change()
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response.headers)
        self.assertEqual(self.mailer.send_confirmation.call_count, 1)
        response = self.client.delete("/auth/me/email-change", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["pending_email"])
        self.assertEqual(self.client.post("/auth/email-change/confirm", json={"token": token}).status_code, 400)

    def test_expired_link_and_resend_replace_the_previous_token(self):
        self.assertEqual(self.request_change().status_code, 200)
        old_token = self.confirmation_token()
        with Session(self.fixture.engine) as session:
            session.get(User, 2).email_change_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            session.commit()
        self.assertEqual(self.client.post("/auth/email-change/confirm", json={"token": old_token}).status_code, 400)
        self.assertEqual(self.request_change().status_code, 200)
        new_token = self.confirmation_token()
        self.assertNotEqual(old_token, new_token)
        self.assertEqual(self.client.post("/auth/email-change/confirm", json={"token": old_token}).status_code, 400)
        self.assertEqual(self.client.post("/auth/email-change/confirm", json={"token": new_token}).status_code, 200)

    def test_mail_failure_does_not_create_a_pending_change(self):
        self.mailer.send_confirmation.side_effect = HTTPException(status_code=502, detail="Delivery failed")
        self.assertEqual(self.request_change().status_code, 502)
        with Session(self.fixture.engine) as session:
            self.assertIsNone(session.get(User, 2).pending_email)

    def test_password_change_rotates_tokens_and_cancels_pending_email(self):
        self.assertEqual(self.request_change().status_code, 200)
        email_token = self.confirmation_token()
        response = self.client.patch(
            "/auth/me/password", headers=self.headers, json=self.password_payload(),
        )
        self.assertEqual(response.status_code, 200, response.text)
        token = response.json()["access_token"]
        self.assertEqual(self.client.get("/auth/me", headers=self.headers).status_code, 401)
        self.assertEqual(self.client.get("/auth/me", headers={"Authorization": "Bearer " + token}).status_code, 200)
        self.assertEqual(self.client.post("/auth/email-change/confirm", json={"token": email_token}).status_code, 400)
        with Session(self.fixture.engine) as session:
            user = session.get(User, 2)
            self.assertTrue(verify_password(self.new_password, user.password_hash))
            self.assertFalse(verify_password(self.current_password, user.password_hash))
            self.assertEqual(user.auth_version, 1)
            self.assertIsNone(user.pending_email)
        self.assertEqual(self.client.post("/auth/login", json={
            "email": "user2@example.invalid", "password": self.current_password,
        }).status_code, 401)
        login = self.client.post("/auth/login", json={
            "email": "user2@example.invalid", "password": self.new_password,
        })
        self.assertEqual(login.status_code, 200)
        self.assertEqual(self.client.get("/auth/me", headers={
            "Authorization": "Bearer " + login.json()["access_token"],
        }).status_code, 200)

    def test_password_validation_does_not_modify_the_hash(self):
        payloads = [
            self.password_payload("short-password"),
            self.password_payload("a" * 73),
            self.password_payload("あ" * 25),
            dict(self.password_payload(), confirm_password="does-not-match"),
            dict(self.password_payload(), user_type="teacher"),
        ]
        for payload in payloads:
            response = self.client.patch("/auth/me/password", headers=self.headers, json=payload)
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.patch(
            "/auth/me/password", headers=self.headers,
            json=self.password_payload(self.current_password),
        ).status_code, 400)
        with Session(self.fixture.engine) as session:
            user = session.get(User, 2)
            self.assertEqual(user.password_hash, self.password_hash)
            self.assertEqual(user.auth_version, 0)

    def test_legacy_tokens_work_only_before_a_credential_change(self):
        token = jwt.encode({
            "sub": "2", "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        }, SECRET_KEY, algorithm=ALGORITHM)
        headers = {"Authorization": "Bearer " + token}
        self.assertEqual(self.client.get("/auth/me", headers=headers).status_code, 200)
        response = self.client.patch("/auth/me/password", headers=headers, json=self.password_payload())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/auth/me", headers=headers).status_code, 401)

    def test_authentication_and_missing_smtp_configuration(self):
        for method, path, body in (
            ("POST", "/auth/me/email-change", {"email": "updated@example.com", "current_password": self.current_password}),
            ("DELETE", "/auth/me/email-change", None),
            ("PATCH", "/auth/me/password", self.password_payload()),
        ):
            response = self.client.request(method, path, json=body)
            self.assertEqual(response.status_code, 401)
        app.dependency_overrides.pop(get_mailer)
        with patch.dict(os.environ, {"SMTP_HOST": "", "SMTP_FROM": ""}):
            self.assertEqual(self.request_change().status_code, 503)


class MailerTests(unittest.TestCase):
    def test_confirmation_is_sent_over_tls_without_putting_token_in_query(self):
        mailer = SMTPMailer(
            "smtp.example.com", 587, "supportter@example.com",
            "smtp-user", "smtp-password", "starttls", "https://app.example.com",
        )
        with patch("app.services.mailer.smtplib.SMTP") as factory:
            client = factory.return_value.__enter__.return_value
            client.send_message.return_value = {}
            mailer.send_confirmation("updated@example.com", "test-confirmation-token")
        client.starttls.assert_called_once()
        client.login.assert_called_once_with("smtp-user", "smtp-password")
        message = client.send_message.call_args.args[0]
        self.assertEqual(message["To"], "updated@example.com")
        self.assertIn("/ui#email-change=test-confirmation-token", message.get_content())
        self.assertNotIn("?email-change=", message.get_content())

    def test_delivery_error_is_sanitized(self):
        mailer = SMTPMailer(
            "smtp.example.com", 465, "supportter@example.com",
            "smtp-user", "smtp-password", "ssl", "https://app.example.com",
        )
        with patch("app.services.mailer.smtplib.SMTP_SSL", side_effect=smtplib.SMTPAuthenticationError(535, b"private details")):
            with self.assertRaises(HTTPException) as error:
                mailer.send_confirmation("updated@example.com", "test-token")
        self.assertEqual(error.exception.status_code, 502)
        self.assertNotIn("private", error.exception.detail)
