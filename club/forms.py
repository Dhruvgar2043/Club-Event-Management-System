"""Keep form checks working when the Codespaces tunnel changes Origin."""
import os
import re
import secrets
from contextvars import ContextVar

from fastapi import HTTPException, Request


COOKIE = "__Host-club-form"
form_key = ContextVar("form_key", default="")


def forwarded():
    from .auth import URL
    return os.getenv("CODESPACES") == "true" and URL.startswith("https://")


def valid_key(value):
    return bool(re.fullmatch("[0-9a-f]{64}", value))


async def check_submission(request: Request):
    from .auth import URL
    if request.method != "POST":
        return
    if request.headers.get("sec-fetch-site") not in (None, "same-origin"):
        raise HTTPException(403, "Open the form from the club website.")
    if request.headers.get("origin") == URL:
        return

    # Require proof that this browser loaded a form from this specific site.
    # Never assume that a loopback Origin alone identifies a trusted caller.
    cookie = request.cookies.get(COOKIE, "")
    if forwarded() and valid_key(cookie):
        fields = await request.form()
        key = fields.get("club_form")
        if isinstance(key, str) and valid_key(key) and secrets.compare_digest(cookie, key):
            return
    raise HTTPException(403, "Reload the club page and submit the form again.")
