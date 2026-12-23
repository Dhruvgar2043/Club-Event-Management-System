import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from club.auth import URL
from club.database import connect, one
from club.main import app
from club.views import ZONE

PASSWORD = "example passphrase"


class ClubTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, CLUB_DATA=tmp.name, SMTP_HOST=""))
        self.client = self.enterContext(self.browser())

    def browser(self):
        return TestClient(app, base_url=URL, headers={"Origin": URL}, follow_redirects=False)

    def link(self, path, email):
        self.assertEqual(self.client.post(path, data={"email": email}).status_code, 200)
        previews = sorted((self.root / "outbox").glob("*.txt"), key=lambda p: p.stat().st_mtime_ns)
        return next(p.read_text(encoding="utf8").split("/verify#")[1].strip()
                    for p in reversed(previews) if "/verify#" in p.read_text(encoding="utf8")
                    and email in p.read_text(encoding="utf8"))

    def signup(self, email="member@example.org", admin=False):
        key = self.link("/join", email)
        data = {"key": key, "name": "Ada <L>", "password": PASSWORD}
        self.assertEqual(self.client.post("/verify", data=data).status_code, 303)
        if admin:
            with connect() as db:
                db.execute("UPDATE members SET admin=1 WHERE email=?", (email,))
        client = self.browser()
        self.addCleanup(client.close)
        self.assertEqual(client.post("/login", data={"email": email, "password": PASSWORD}).status_code, 303)
        return client

    def event(self, seats=2):
        officer = self.signup("officer@example.org", True)
        start = (datetime.now(ZONE) + timedelta(days=5)).replace(hour=17)
        result = officer.post("/manage/events", data={"title": "Python <lab>", "venue": "Hall",
                              "capacity": seats, "starts": start.strftime("%Y-%m-%dT%H:%M")})
        self.assertEqual(result.status_code, 303)
        return officer

    def test_pages_and_bookmarks(self):
        for path in ["/", "/events", "/join", "/forgot", "/verify", "/login",
                     "/static/styles.css", "/static/verify.js"]:
            self.assertEqual(self.client.get(path).status_code, 200, path)
        for name in ["login", "membership", "events", "index", "forgot-password"]:
            self.assertEqual(self.client.get(f"/{name}.html").status_code, 303)

    def test_invalid_requests(self):
        self.assertEqual(self.client.post("/join", data={"email": "bad"}).status_code, 400)
        self.assertEqual(self.client.post("/join", headers={"Origin": "https://elsewhere.example"}).status_code, 403)
        self.assertEqual(self.client.get("/reports").status_code, 401)
        self.assertEqual(self.client.post("/events/1/register").status_code, 401)
        self.assertEqual(self.client.post("/login", data={"email": "a", "password": "wrong"}).status_code, 401)

    def test_verification_and_reset(self):
        member = self.signup()
        self.assertIn("Ada &lt;L&gt;", member.get("/account").text)
        self.assertEqual(member.post("/account", data={"name": "   "}).status_code, 400)
        key = self.link("/forgot", "member@example.org")
        data = {"key": key, "password": "a new passphrase"}
        self.assertEqual(self.client.post("/verify", data=data).status_code, 303)
        self.assertEqual(self.client.post("/verify", data=data).status_code, 400)
        self.assertEqual(member.get("/account").status_code, 401)
        for password, status in [(PASSWORD, 401), (data["password"], 303)]:
            response = member.post("/login", data={"email": "member@example.org", "password": password})
            self.assertEqual(response.status_code, status)
        member.post("/logout")
        self.assertEqual(member.get("/account").status_code, 401)

    def test_expired_invitation(self):
        key = self.link("/join", "member@example.org")
        with connect() as db:
            db.execute("UPDATE links SET expires=0")
        self.assertEqual(self.client.post("/verify", data={"key": key, "password": PASSWORD,
                                                          "name": "Ada"}).status_code, 400)

    def test_last_seat(self):
        self.event(1)
        clients = [self.signup("a@example.org"), self.signup("b@example.org")]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda c: c.post("/events/1/register").status_code, clients))
        self.assertEqual(sorted(results), [303, 409])
        clients[results.index(303)].post("/events/1/cancel")
        self.assertEqual(clients[results.index(409)].post("/events/1/register").status_code, 303)

    def test_member_access_and_subscription(self):
        officer = self.event()
        member = self.signup()
        for page in ["/manage", "/reports", "/manage/1"]:
            self.assertEqual(member.get(page).status_code, 403)
        member.post("/account", data={"name": "Ada", "subscribe": "on"})
        self.assertEqual(officer.post("/manage/1/announce").status_code, 303)
        self.assertEqual(officer.post("/manage/1/announce").status_code, 409)
        invitations = [p.read_text(encoding="utf8") for p in (self.root / "outbox").glob("*")
                       if "New COSC event" in p.read_text(encoding="utf8")]
        self.assertEqual(len(invitations), 1)
        self.assertIn("member@example.org", invitations[0])
        self.assertEqual(member.post("/members/1/pause").status_code, 403)
        self.assertEqual(officer.post("/members/2/pause").status_code, 303)
        self.assertEqual(member.get("/account").status_code, 401)
        self.assertEqual(officer.post("/members/2/resume").status_code, 303)

    def test_event_and_reports(self):
        officer = self.event()
        member = self.signup()
        self.assertIn("Python &lt;lab&gt;", member.get("/events").text)
        self.assertEqual(member.post("/events/1/register").status_code, 303)
        self.assertEqual(member.post("/events/1/register").status_code, 409)
        officer.post("/events/1/register")
        self.assertEqual(officer.get("/manage").status_code, 200)
        self.assertEqual(officer.get("/manage/1").status_code, 200)
        self.assertEqual(officer.post("/manage/1/attendance/2", data={"present": 1}).status_code, 303)
        entry = {"event": 1, "kind": "expense", "note": "Coffee", "amount": "5.05"}
        self.assertEqual(member.post("/ledger", data=entry).status_code, 403)
        self.assertEqual(officer.post("/ledger", data=entry).status_code, 303)
        self.assertEqual(officer.post("/ledger", data=dict(entry, amount="0.001")).status_code, 400)
        officer.post("/ledger", data=dict(entry, kind="income", amount="12.00"))
        report = officer.get("/reports").text
        self.assertIn("$6.95", report)
        self.assertIn("<td>2</td><td>1</td><td>$12.00</td><td>$5.05</td>", report)
        with connect() as db:
            db.execute("UPDATE events SET starts=?", (time.time() - 1,))
            self.assertEqual(one(db, "SELECT count(*) FROM registrations")[0], 2)
        self.assertEqual(member.post("/events/1/cancel").status_code, 409)
        self.assertNotIn("Python &lt;lab&gt;", member.get("/events").text)

    def test_edit_and_cancel(self):
        officer = self.event()
        member = self.signup()
        member.post("/events/1/register")
        fields = {"title": "New title", "venue": "Room 2", "capacity": 4,
                  "starts": (datetime.now(ZONE) + timedelta(days=6)).strftime("%Y-%m-%dT14:00")}
        self.assertEqual(officer.post("/manage/1/edit", data=fields).status_code, 303)
        self.assertIn("New title", member.get("/events").text)
        self.assertEqual(officer.post("/manage/1/cancel").status_code, 400)
        self.assertEqual(officer.post("/manage/1/cancel", data={"confirm": "on"}).status_code, 303)
        self.assertNotIn("New title", member.get("/events").text)
        self.assertEqual(member.post("/events/1/register").status_code, 409)
        self.assertIn("(cancelled)", officer.get("/reports").text)
