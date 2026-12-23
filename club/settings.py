"""Separate the URL seen by the browser from the host used by port forwarding."""
import os
from urllib.parse import urlsplit


def public_url():
    if configured := os.getenv("CLUB_URL"):
        return configured.rstrip("/")
    if os.getenv("CODESPACES") == "true":
        name = os.environ["CODESPACE_NAME"]
        domain = os.getenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN") or "app.github.dev"
        return f"https://{name}-8000.{domain}"
    return "http://127.0.0.1:8000"


def trusted_hosts(url):
    hosts = [urlsplit(url).hostname]
    if os.getenv("CODESPACES") == "true":
        # The tunnel can connect with a local Host while the browser uses HTTPS.
        hosts.extend(["localhost", "127.0.0.1"])
    return hosts
