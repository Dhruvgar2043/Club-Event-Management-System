import os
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
