import os
import re
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
from club import auth
from club.main import app
import unittest
from unittest.mock import patch

from club.settings import public_url, trusted_hosts


class ForwardingTests(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_local_defaults(self):
        self.assertEqual(public_url(), "http://127.0.0.1:8000")
        self.assertEqual(trusted_hosts(public_url()), ["127.0.0.1"])

    @patch.dict(os.environ, {"CODESPACES": "true", "CODESPACE_NAME": "club-demo"}, clear=True)
    def test_forwarding(self):
        self.assertEqual(public_url(), "https://club-demo-8000.app.github.dev")
        self.assertEqual(trusted_hosts(public_url()),
                         ["club-demo-8000.app.github.dev", "localhost", "127.0.0.1"])
        os.environ["GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"] = "ports.example.org"
        self.assertEqual(public_url(), "https://club-demo-8000.ports.example.org")
        os.environ["CLUB_URL"] = "https://custom.example.org/"
        self.assertEqual(public_url(), "https://custom.example.org")

    def test_tunnel_signup(self):
        address = "https://club-demo-8000.app.github.dev"
        host = auth.URL.split("://")[1]
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, CODESPACES="true", CLUB_DATA=directory, SMTP_HOST=""
        ), patch.object(auth, "URL", address), TestClient(app, base_url=address) as client:
            headers = {"host": host, "origin": "http://localhost:8000"}
            form = client.get("/join", headers=headers)
            key = re.search(r'name="club_form" value="([a-f0-9]{64})"', form.text)[1]
            fields = {"email": "student@example.org", "club_form": key}
            for bad in ("", "0" * 64):
                response = client.post("/join", data=dict(fields, club_form=bad), headers=headers)
                self.assertEqual(response.status_code, 403)
            cross = {**headers, "sec-fetch-site": "cross-site"}
            self.assertEqual(client.post("/join", data=fields, headers=cross).status_code, 403)
            self.assertFalse((Path(directory) / "outbox").exists())
            self.assertEqual(client.post("/join", data=fields, headers=headers).status_code, 200)
            preview, = (Path(directory) / "outbox").glob("*.txt")
            link = preview.read_text(encoding="utf8").splitlines()[-1]
            self.assertTrue(link.startswith(address + "/verify#"))
            fields.update(key=link.split("#")[1], name="Alex", password="sample passphrase")
            local = {"host": host}
            self.assertEqual(client.post("/verify", data=fields, headers=local).url.path, "/login")
            self.assertEqual(client.post("/login", data=fields, headers=headers).url.path, "/account")
