import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from scripts.build_public_site import export_site, validate_api_url
from app.services.deployment import cors_origins, public_ui_url, validate_production
from app.services.mailer import SMTPMailer


class DeploymentTests(unittest.TestCase):
    def test_public_export_contains_only_ui_and_uses_relative_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            files = export_site(Path(directory) / "site", "https://api.example.edu/prefix")
            self.assertIn("index.html", files)
            self.assertIn("sw.js", files)
            self.assertIn("assets/images/app-icon-512.png", files)
            self.assertFalse(any(name.startswith(("app/", ".git/", "tests/")) or ".env" in name for name in files))
            html = files["index.html"].decode()
            self.assertNotIn('href="/ui', html)
            self.assertNotIn('src="/ui', html)
            self.assertIn('./assets/site-config.js?v=', html)
            self.assertIn('https://api.example.edu/prefix', files['assets/site-config.js'].decode())
            import json
            manifest = json.loads(files['manifest.webmanifest'])
            self.assertEqual(manifest['scope'], './')
            self.assertEqual(manifest['start_url'], './')
            self.assertTrue(all(icon['src'].startswith('./assets/') for icon in manifest['icons']))

    def test_php_bundle_uses_fixed_loopback_and_public_config_only(self):
        with tempfile.TemporaryDirectory() as directory:
            files = export_site(Path(directory) / 'site', php_proxy=True, backend_port=18422)
            self.assertIn('api.php', files)
            self.assertIn('const SUPPORTTER_BACKEND_PORT = 18422;', files['api.php'].decode())
            self.assertIn('127.0.0.1:', files['api.php'].decode())
            self.assertIn('"apiProxy": "php"', files['assets/site-config.js'].decode())
            self.assertNotIn('DB_PASSWORD', files['api.php'].decode())
        with tempfile.TemporaryDirectory() as directory:
            for port in (0, 1023, 65536):
                with self.assertRaises(ValueError): export_site(Path(directory) / 'site', php_proxy=True, backend_port=port)
            with self.assertRaises(ValueError): export_site(Path(directory) / 'site', 'https://api.example.edu', php_proxy=True)

    def test_gateway_allowlist_covers_registered_api_roots(self):
        from app.main import app as api_app
        gateway = (Path(__file__).resolve().parents[1] / 'deploy' / 'api.php').read_text(encoding='utf-8')
        allowed = set(gateway.split("'~^/(", 1)[1].split(")(/|$)", 1)[0].split('|'))
        roots = {route.path.split('/')[1] for route in api_app.routes
                 if getattr(route, 'include_in_schema', False) and route.path != '/'}
        self.assertEqual(roots - allowed, set(), 'API routes missing from PHP gateway allowlist')

    def test_unconfigured_bundle_is_marked_static_and_blocks_login(self):
        with tempfile.TemporaryDirectory() as directory:
            files = export_site(Path(directory) / "site")
            self.assertIn('"apiBaseUrl": ""', files['assets/site-config.js'].decode())
            self.assertIn('"siteMode": "static"', files['assets/site-config.js'].decode())

    def test_export_refuses_unexpected_private_files(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'site'
            export_site(target)
            (target / '.env').write_text('private', encoding='utf-8')
            with self.assertRaises(ValueError):
                export_site(target)
            self.assertEqual((target / '.env').read_text(), 'private')

    def test_api_url_validation(self):
        self.assertEqual(validate_api_url('https://api.example.edu/base/'), 'https://api.example.edu/base')
        self.assertEqual(validate_api_url('http://127.0.0.1:8000'), 'http://127.0.0.1:8000')
        for value in ('http://public.example.edu', 'https://name:secret@example.edu', 'https://api.example.edu?q=secret', 'https://api.example.edu#fragment', 'javascript:alert(1)', 'https://api.example.edu:bad'):
            with self.assertRaises(ValueError): validate_api_url(value)

    def test_cors_accepts_only_configured_origin(self):
        with patch.dict(os.environ, {'CORS_ALLOWED_ORIGINS':'https://student.hamako-ths.ed.jp'}):
            origins = cors_origins()
        app=FastAPI()
        app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST'],allow_headers=['Authorization','Content-Type'])
        @app.get('/test')
        def endpoint(): return {'ok':True}
        with TestClient(app) as client:
            response=client.options('/test',headers={'Origin':origins[0],'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization,content-type'})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['access-control-allow-origin'],origins[0])
            denied=client.options('/test',headers={'Origin':'https://other.example.edu','Access-Control-Request-Method':'POST'})
            self.assertEqual(denied.status_code,400)
            self.assertNotIn('access-control-allow-origin',denied.headers)
        for value in ('*','https://student.hamako-ths.ed.jp/~ei2421/'):
            with patch.dict(os.environ,{'CORS_ALLOWED_ORIGINS':value}):
                with self.assertRaises(ValueError): cors_origins()

    def test_production_requires_nontrivial_secret(self):
        for key in ('','short'):
            with patch.dict(os.environ,{'APP_ENV':'production','JWT_SECRET_KEY':key}):
                with self.assertRaises(ValueError): validate_production()
        with patch.dict(os.environ,{'APP_ENV':'production','JWT_SECRET_KEY':'long-random-key-for-test-only-1234567890'}): validate_production()
        with patch.dict(os.environ,{'APP_ENV':'development','JWT_SECRET_KEY':''}): validate_production()

    def test_public_ui_url_in_email_and_validation(self):
        url='https://student.hamako-ths.ed.jp/~ei2421/supportter/'
        with patch.dict(os.environ,{'APP_UI_URL':url}): self.assertEqual(public_ui_url(),url)
        mailer=SMTPMailer('smtp.example.edu',587,'test@example.edu','','','starttls','https://api.example.edu',url)
        with patch('app.services.mailer.smtplib.SMTP') as factory:
            client=factory.return_value.__enter__.return_value
            client.send_message.return_value={}
            mailer.send_confirmation('recipient@example.edu','test-token')
            self.assertIn(url+'#email-change=test-token',client.send_message.call_args.args[0].get_content())
        with patch.dict(os.environ,{'APP_UI_URL':'http://student.hamako-ths.ed.jp/'}):
            with self.assertRaises(ValueError): public_ui_url()


if __name__ == '__main__': unittest.main()
