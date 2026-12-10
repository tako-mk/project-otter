import struct
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app


class PWATests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()

    def test_manifest_scope_and_actual_icon_dimensions(self):
        response = self.client.get("/ui/manifest.webmanifest")
        self.assertEqual(response.status_code, 200)
        self.assertIn("application/manifest+json", response.headers["content-type"])
        manifest = response.json()
        self.assertEqual((manifest["start_url"], manifest["scope"], manifest["display"]), ("/ui", "/ui", "standalone"))
        self.assertIn("supportter", manifest["name"])
        for icon in manifest["icons"]:
            image = self.client.get(icon["src"])
            self.assertEqual(image.status_code, 200)
            width, height = struct.unpack(">II", image.content[16:24])
            self.assertEqual(icon["sizes"], f"{width}x{height}")
        self.assertEqual({icon["sizes"] for icon in manifest["icons"]}, {"192x192", "512x512"})

    def test_worker_permission_and_revalidation_headers(self):
        response = self.client.get("/ui/sw.js")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["service-worker-allowed"], "/ui")
        self.assertEqual(response.headers["cache-control"], "no-cache")
        self.assertIn("application/javascript", response.headers["content-type"])

    def test_both_entry_urls_and_install_metadata(self):
        for path in ("/ui", "/ui/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertIn('rel="manifest"', response.text)
            self.assertIn('viewport-fit=cover', response.text)
            self.assertIn('/ui/assets/mobile.js?v=', response.text)
            self.assertIn('/ui/assets/pwa.js?v=', response.text)
            self.assertIn('id="mobile-open-progress"', response.text)
            self.assertIn('id="mobile-menu-close"', response.text)
            self.assertEqual(self.client.get("/ui/assets/images/app-icon-180.png").status_code, 200)

    def test_offline_fallback_is_public_and_self_contained(self):
        response = self.client.get("/ui/assets/offline.html")
        self.assertEqual(response.status_code, 200)
        self.assertIn("supportter", response.text)
        self.assertNotIn('<script src=', response.text)
        self.assertNotIn('/auth/', response.text)
        self.assertNotIn('sessionStorage', response.text)


if __name__ == "__main__":
    unittest.main()
