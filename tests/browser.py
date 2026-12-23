"""Run with python -m tests.browser on a machine with Chrome and Playwright."""
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

from club.views import ZONE

URL = "http://127.0.0.1:8000"
EMAIL = "test@example.org"
PASSWORD = "browser test account"


def exercise(page, directory):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(URL)
    page.get_by_text("Join the club", exact=True).click()
    page.get_by_label("Email", exact=True).fill(EMAIL)
    page.get_by_text("Send my invitation").click()
    expect(page.locator("h1")).to_have_text("Check your inbox")
    for _ in range(50):
        previews = list((directory / "outbox").glob("*.txt"))
        if previews and "/verify#" in previews[0].read_text(encoding="utf8"):
            break
        time.sleep(0.1)
    page.goto(previews[0].read_text(encoding="utf8").splitlines()[-1])
    expect(page).to_have_url(URL + "/verify")
    page.locator('[name="name"]').fill("Club Tester")
    page.locator('[name="password"]').fill(PASSWORD)
    page.get_by_text("Save password").click()
    expect(page.locator("h1")).to_have_text("Welcome back")
    subprocess.run([sys.executable, "-m", "club.admin", EMAIL], check=True)
    page.locator('[name="email"]').fill(EMAIL)
    page.locator('[name="password"]').fill(PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("link", name="Manage").click()
    page.get_by_label("Event name").fill("Study group")
    page.get_by_label("Location").fill("Room 4")
    page.get_by_label("Start in Toronto").fill(
        (datetime.now(ZONE) + timedelta(days=2)).strftime("%Y-%m-%dT15:00"))
    page.get_by_label("Capacity").fill("12")
    page.get_by_role("button", name="Create event").click()
    expect(page.get_by_role("link", name="Study group")).to_be_visible()
    page.set_viewport_size({"width": 375, "height": 667})
    page.get_by_role("link", name="Events", exact=True).click()
    page.get_by_role("button", name="Register", exact=True).click()
    expect(page.get_by_text("You're registered")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_text("Cancel registration").click()
    expect(page.get_by_role("button", name="Register", exact=True)).to_be_visible()
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_text("Join the club", exact=True)).to_be_visible()
    assert not errors, errors


def main():
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        os.environ.update(CLUB_DATA=directory, CLUB_URL=URL, SMTP_HOST="")
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "club.main:app"])
        try:
            for _ in range(50):
                if server.poll() is not None:
                    raise RuntimeError("Could not start server")
                try:
                    with urlopen(URL, timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Server did not become ready")
            browser = pw.chromium.launch(channel="chrome")
            exercise(browser.new_page(), Path(directory))
            browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
