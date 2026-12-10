import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException
import httpx

from app.services.storage import SupabaseStorage, get_storage


class StorageClientTests(unittest.TestCase):
    def test_storage_rest_contract_and_unicode_download_name(self):
        requests = []

        def handler(request):
            requests.append(request)
            if "/bucket/" in request.url.path:
                return httpx.Response(200, json={"public": False})
            if "/object/sign/" in request.url.path:
                self.assertEqual(json.loads(request.content), {"expiresIn": 60})
                return httpx.Response(200, json={"signedURL": "/object/sign/attachments/2/id?token=signed"})
            if request.method == "DELETE":
                self.assertEqual(json.loads(request.content), {"prefixes": ["2/id"]})
            return httpx.Response(200, json={})

        with httpx.Client(
            base_url="https://example.supabase.co/storage/v1/",
            headers={"apikey": "private-key", "Authorization": "Bearer private-key"},
            transport=httpx.MockTransport(handler),
        ) as client:
            storage = SupabaseStorage(client, "attachments")
            storage.ensure_private_bucket("attachments")
            storage.upload("attachments/2/id", b"report")
            storage.remove("attachments/2/id")
            url = storage.signed_download_url("attachments/2/id", "レポート.pdf")
        self.assertEqual(requests[1].url.path, "/storage/v1/object/attachments/2/id")
        self.assertEqual(requests[1].headers["x-upsert"], "false")
        self.assertEqual(requests[1].content, b"report")
        self.assertEqual(parse_qs(urlsplit(url).query)["download"], ["レポート.pdf"])
        self.assertEqual(urlsplit(url).netloc, "example.supabase.co")
        self.assertNotIn("private-key", url)

    def test_public_bucket_is_rejected(self):
        with httpx.Client(
            base_url="https://example.supabase.co/storage/v1/",
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"public": True})),
        ) as client:
            with self.assertRaises(HTTPException) as error:
                SupabaseStorage(client, "attachments").ensure_private_bucket("attachments")
        self.assertEqual(error.exception.status_code, 503)

    def test_storage_failure_hides_provider_response(self):
        with httpx.Client(
            base_url="https://example.supabase.co/storage/v1/",
            transport=httpx.MockTransport(lambda request: httpx.Response(403, text="sensitive provider response")),
        ) as client:
            with self.assertRaises(HTTPException) as error:
                SupabaseStorage(client, "attachments").upload("attachments/2/id", b"report")
        self.assertEqual(error.exception.status_code, 502)
        self.assertNotIn("sensitive", error.exception.detail)

    def test_missing_configuration_does_not_break_other_routes(self):
        with patch.dict(os.environ, {"SUPABASE_URL": "", "SUPABASE_SECRET_KEY": "", "SUPABASE_SERVICE_ROLE_KEY": ""}):
            with self.assertRaises(HTTPException) as error:
                next(get_storage())
        self.assertEqual(error.exception.status_code, 503)

    def test_malformed_signed_url_is_rejected(self):
        def handler(request):
            if "/bucket/" in request.url.path:
                return httpx.Response(200, json={"public": False})
            return httpx.Response(200, json={"signedURL": "https://other.invalid/file"})

        with httpx.Client(
            base_url="https://example.supabase.co/storage/v1/",
            transport=httpx.MockTransport(handler),
        ) as client:
            with self.assertRaises(HTTPException) as error:
                SupabaseStorage(client, "attachments").signed_download_url("attachments/2/id", "report.pdf")
        self.assertEqual(error.exception.status_code, 502)

    def test_secret_key_uses_apikey_header(self):
        with patch.dict(os.environ, {
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_test",
            "SUPABASE_SERVICE_ROLE_KEY": "",
        }):
            with patch("app.services.storage.httpx.Client") as client:
                generator = get_storage()
                next(generator)
                generator.close()
        self.assertEqual(client.call_args.kwargs["headers"], {"apikey": "sb_secret_test"})

    def test_legacy_service_role_uses_bearer_header(self):
        with patch.dict(os.environ, {
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_SECRET_KEY": "",
            "SUPABASE_SERVICE_ROLE_KEY": "legacy-jwt",
        }):
            with patch("app.services.storage.httpx.Client") as client:
                generator = get_storage()
                next(generator)
                generator.close()
        self.assertEqual(client.call_args.kwargs["headers"]["Authorization"], "Bearer legacy-jwt")
