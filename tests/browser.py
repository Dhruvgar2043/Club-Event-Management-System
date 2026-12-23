"""Run python -m tests.browser with Chrome and Playwright installed."""
import os
import ssl
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

from club.views import ZONE

TUNNEL = os.getenv("TEST_TUNNEL") == "1"
URL = ("https" if TUNNEL else "http") + "://127.0.0.1:8000"
PASSWORD = "browser test account"


def invite(directory, email):
    for _ in range(100):
        for path in (directory / "outbox").glob("*.txt"):
            text = path.read_text(encoding="utf8")
            if text.startswith(f"To: {email}\n") and URL + "/verify#" in text:
                return text.splitlines()[-1]
        time.sleep(0.1)
    raise AssertionError("Invitation not delivered to local outbox")


def signup(page, directory, name, officer=False):
    email = name.lower() + "@example.org"
    page.goto(URL)
    page.get_by_text("Join the club", exact=True).click()
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_text("Send my invitation").click()
    expect(page.locator("h1")).to_have_text("Check your inbox")
    page.goto(invite(directory, email))
    expect(page).to_have_url(URL + "/verify")
    page.locator('[name="name"]').fill(name)
    page.locator('[name="password"]').fill(PASSWORD)
    page.get_by_text("Save password").click()
    expect(page.locator("h1")).to_have_text("Welcome back")
    if officer:
        subprocess.run([sys.executable, "-m", "club.admin", email], check=True)
    page.locator('[name="email"]').fill(email)
    page.locator('[name="password"]').fill(PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    expect(page.locator("h1")).to_have_text("My membership")


def exercise(browser, directory):
    errors = []
    # Each page gets its own isolated browser context and cookies.
    admin = browser.new_page(ignore_https_errors=TUNNEL)
    member = browser.new_page(ignore_https_errors=TUNNEL)
    for page in (admin, member):
        page.on("pageerror", lambda error: errors.append(str(error)))
    signup(admin, directory, "Alex", officer=True)
    signup(member, directory, "Sam")
    expect(member.get_by_role("link", name="Manage")).to_have_count(0)
    expect(member.get_by_role("link", name="Reports")).to_have_count(0)

    admin.get_by_role("link", name="Manage").click()
    admin.get_by_label("Event name").fill("Study group")
    admin.get_by_label("Location").fill("Room 4")
    day = datetime.now(ZONE) + timedelta(days=2)
    admin.get_by_label("Start in Toronto").fill(day.strftime("%Y-%m-%dT15:00"))
    admin.get_by_label("Capacity").fill("12")
    admin.get_by_role("button", name="Create event").click()
    admin.get_by_role("link", name="Study group").click()
    expect(admin.locator("h1")).to_have_text("Study group")

    expect(admin.get_by_text("Event host: Alex")).to_be_visible()
    member.reload()
    member.locator('nav a[href="/messages"]').click()
    expect(member.get_by_text("New event: Study group")).to_be_visible()
    expect(member.get_by_text("Write a message")).to_have_count(0)
    member.get_by_role("button", name="Mark as read", exact=True).click()
    expect(member.locator("nav .badge")).to_have_count(0)
    member.get_by_role("link", name="View event").click()
    expect(member.get_by_text("Event host: Alex")).to_be_visible()
    member.set_viewport_size({"width": 375, "height": 667})
    member.get_by_role("link", name="Events", exact=True).click()
    member.get_by_role("button", name="Register", exact=True).click()
    expect(member.get_by_text("You're registered")).to_be_visible()
    assert member.evaluate("document.documentElement.scrollWidth <= innerWidth")
    result = member.goto(URL + "/manage/1")
    assert result.status == 403
    expect(member.locator("h1")).to_have_text("Access denied")

    admin.reload()
    expect(admin.get_by_role("cell", name="Sam")).to_be_visible()
    admin.get_by_text("Edit event", exact=True).click()
    admin.get_by_label("Start in Toronto").fill(day.strftime("%Y-%m-%dT18:00"))
    admin.get_by_text("Save and notify attendees").click()
    expect(admin.locator("main > p")).to_contain_text("06:00 PM")
    member.goto(URL + "/events")
    expect(member.locator("article")).to_contain_text("06:00 PM")
    expect(member.get_by_text("You're registered")).to_be_visible()

    admin.get_by_role("button", name="Check in", exact=True).click()
    admin.get_by_role("button", name="Undo check-in").click()
    expect(admin.get_by_role("button", name="Check in", exact=True)).to_be_visible()
    admin.get_by_role("link", name="Reports").click()
    admin.get_by_text("Record a transaction").click()
    admin.get_by_label("Amount (CAD)").fill("7.25")
    admin.get_by_label("Description").fill("Snacks")
    admin.get_by_role("button", name="Record entry").click()
    expect(admin.locator("section h2")).to_have_text("-$7.25")

    member.get_by_text("Cancel registration").click()
    expect(member.get_by_role("button", name="Register", exact=True)).to_be_visible()
    admin.locator('nav a[href="/messages"]').click()
    expect(admin.get_by_text("Sam joined Study group", exact=False)).to_be_visible()
    expect(admin.get_by_text("Sam left Study group", exact=False)).to_be_visible()
    for target, subject in [("2", "Your study notes"), ("0", "Club hours")]:
        admin.get_by_text("Write a message").click()
        admin.get_by_label("Send to").select_option(target)
        admin.get_by_label("Subject").fill(subject)
        admin.locator('textarea[name="body"]').fill("Pick up notes in Room 4.")
        admin.get_by_role("button", name="Send message").click()
        expect(admin.locator("h1")).to_have_text("Sent messages")
        expect(admin.get_by_text(subject, exact=True)).to_be_visible()
    member.locator('nav a[href="/messages"]').click()
    for subject in ("Your study notes", "Club hours", "Event updated: Study group"):
        expect(member.get_by_text(subject, exact=True)).to_be_visible()
    assert member.evaluate("document.documentElement.scrollWidth <= innerWidth")
    member.get_by_role("button", name="Mark all as read").click()
    expect(member.locator("nav .badge")).to_have_count(0)
    for page in (admin, member):
        page.get_by_role("button", name="Sign out").click()
        expect(page.get_by_text("Join the club", exact=True)).to_be_visible()
    assert not errors, errors


def main():
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        os.environ.update(CLUB_DATA=directory, CLUB_URL=URL, SMTP_HOST="",
                          CODESPACES="true" if TUNNEL else "false")
        command = [sys.executable, "-m", "uvicorn"]
        context = None
        if TUNNEL:
            key = str(Path(directory) / "local.key")
            cert = str(Path(directory) / "local.crt")
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-keyout", key, "-out", cert, "-days", "1", "-subj", "/CN=localhost",
                            "-addext", "subjectAltName=IP:127.0.0.1"], check=True, stderr=subprocess.PIPE)
            context = ssl.create_default_context(cafile=cert)
            command.extend(["tests.tunnel:forward", "--ssl-keyfile", key, "--ssl-certfile", cert])
        else:
            command.append("club.main:app")
        server = subprocess.Popen(command)
        try:
            for _ in range(50):
                if server.poll() is not None:
                    raise RuntimeError("Could not start server")
                try:
                    with urlopen(URL, timeout=1, context=context):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Server did not become ready")
            browser = pw.chromium.launch(channel="chrome")
            exercise(browser, Path(directory))
            browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
