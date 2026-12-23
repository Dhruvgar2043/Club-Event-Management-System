import os
import re
import subprocess
import sys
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


class ForwardedClient(TestClient):
    """Submit the same hidden form field as a browser behind a local tunnel."""

    def post(self, url, **kwargs):
        headers = kwargs.setdefault("headers", {})
        if "Origin" not in headers:
            headers["Origin"] = "http://localhost:8000"
            form = self.get("/login")
            key = re.search(r'name="club_form" value="([a-f0-9]{64})"', form.text)[1]
            kwargs["data"] = dict(kwargs.get("data", {}), club_form=key)
        return super().post(url, **kwargs)


class ClubFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, CLUB_DATA=tmp.name, SMTP_HOST=""))
        self.client = self.enterContext(self.browser())

    def browser(self):
        if os.getenv("TEST_TUNNEL") == "1":
            return ForwardedClient(app, base_url=URL, headers={"Host": "localhost:8000"},
                                   follow_redirects=False)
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


class ClubTests(ClubFixture):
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

    def test_officer_and_member_end_to_end(self):
        email = "officer@example.org"
        officer = self.signup(email)
        student = self.signup("student@example.org")
        login = {"email": email, "password": PASSWORD}
        command = [sys.executable, "-m", "club.admin", email]
        subprocess.run(command, check=True, capture_output=True)
        self.assertEqual(officer.get("/manage").status_code, 401)
        self.assertEqual(officer.post("/login", data=login).status_code, 303)
        self.assertIn('href="/manage"', officer.get("/account").text)
        self.assertNotIn('href="/manage"', student.get("/account").text)
        start = datetime.now(ZONE) + timedelta(days=3)
        original = dict(title="Study night", starts=start.strftime("%Y-%m-%dT16:00"),
                        venue="Library", capacity=2)
        changed = dict(original, starts=start.strftime("%Y-%m-%dT18:00"), venue="Lab 6")
        self.assertEqual(officer.post("/manage/events", data=original).status_code, 303)
        self.assertEqual(student.post("/events/1/register").status_code, 303)
        self.assertIn("You're registered", student.get("/events").text)
        self.assertNotIn("You're registered", officer.get("/events").text)
        for path in ["/manage", "/manage/1", "/reports"]:
            self.assertEqual(student.get(path).status_code, 403)
        for path, data in [
            ("/manage/events", original), ("/manage/1/edit", changed),
            ("/manage/1/announce", {}), ("/manage/1/cancel", {"confirm": "on"}),
            ("/manage/1/attendance/2", {"present": 1}),
            ("/members/2/pause", {}), ("/members/2/resume", {}),
            ("/ledger", dict(note="Rent", amount="20.00", event=1, kind="expense")),
        ]:
            with self.subTest(path=path):
                response = student.post(path, data=data)
                self.assertEqual(response.status_code, 403)
                self.assertIn("Only club officers", response.text)
                self.assertIn("Access denied", response.text)
        self.assertIn("04:00 PM", student.get("/events").text)
        self.assertNotIn("Lab 6", student.get("/events").text)
        with connect() as db:
            self.assertEqual(one(db, "SELECT count(*) FROM events")[0], 1)
            self.assertEqual(one(db, "SELECT count(*) FROM ledger")[0], 0)
            self.assertEqual(one(db, "SELECT attended FROM registrations")[0], 0)
            self.assertEqual(one(db, "SELECT announced FROM events")[0], 0)
        self.assertEqual(officer.post("/manage/1/edit", data=changed).status_code, 303)
        page = student.get("/events").text
        for value in ("06:00 PM", "Lab 6", "You're registered"):
            self.assertIn(value, page)
        self.assertTrue(any("To: student@example.org" in s and "Lab 6" in s and "06:00 PM" in s
                            for s in self.messages()))
        self.assertEqual(officer.post("/events/1/register").status_code, 303)
        self.assertEqual(officer.post("/manage/1/edit", data=dict(changed, capacity=1)).status_code, 409)
        for present in [1, 0]:
            self.assertEqual(officer.post("/manage/1/attendance/2", data={"present": present}).status_code, 303)
            with connect() as db:
                self.assertEqual(one(db, "SELECT attended FROM registrations WHERE member=2")[0], present)
        self.assertEqual(student.post("/events/1/cancel").status_code, 303)
        self.assertIn("You're registered", officer.get("/events").text)
        self.assertEqual(student.post("/events/1/register").status_code, 303)
        self.assertEqual(officer.post("/manage/1/cancel", data={"confirm": "on"}).status_code, 303)
        self.assertTrue(any("To: student@example.org" in s and "Cancelled: Study night" in s
                            for s in self.messages()))
        subprocess.run(command + ["--revoke"], check=True, capture_output=True)
        self.assertEqual(officer.get("/manage").status_code, 401)
        self.assertEqual(officer.post("/login", data=login).status_code, 303)
        self.assertEqual(officer.get("/manage").status_code, 403)

    def messages(self):
        return [p.read_text(encoding="utf8") for p in (self.root / "outbox").glob("*.txt")]

    def test_announcement_without_subscribers_can_be_retried(self):
        officer = self.event()
        self.assertEqual(officer.post("/manage/1/announce").status_code, 409)
        member = self.signup()
        member.post("/account", data={"name": "Student", "subscribe": "on"})
        self.assertEqual(officer.post("/manage/1/announce").status_code, 303)
        self.assertEqual(sum("New COSC event" in s for s in self.messages()), 1)

    def test_pause_resume_and_invitation_reuse(self):
        officer = self.event(1)
        student = self.signup()
        student.post("/events/1/register")
        reset = self.link("/forgot", "member@example.org")
        officer.post("/members/2/pause")
        self.assertEqual(student.get("/account").status_code, 401)
        login = dict(email="member@example.org", password=PASSWORD)
        self.assertEqual(student.post("/login", data=login).status_code, 401)
        self.assertEqual(student.post("/verify", data=dict(key=reset, password=PASSWORD)).status_code, 400)
        officer.post("/members/2/resume")
        self.assertEqual(student.post("/login", data=login).status_code, 303)
        self.assertNotIn("You're registered", student.get("/events").text)
        self.assertEqual(student.post("/events/1/register").status_code, 303)
        before = len(self.messages())
        student.post("/join", data={"email": "MEMBER@example.org"})
        student.post("/forgot", data={"email": "unknown@example.org"})
        self.assertEqual(len(self.messages()), before)

    def test_invalid_dates_and_missing_events(self):
        officer = self.event()
        for starts in ("2000-01-01T10:00", "2099-02-30T14:00", "2099-03-08T02:30", "2099-11-01T01:30"):
            fields = dict(title="Workshop", capacity=5, venue="Room 3", starts=starts)
            self.assertEqual(officer.post("/manage/events", data=fields).status_code, 400, starts)
        self.assertEqual(officer.get("/manage/999").status_code, 404)
        self.assertEqual(officer.post("/events/999/register").status_code, 404)
        self.assertEqual(officer.post("/manage/1/attendance/50", data={"present": 1}).status_code, 404)
        self.assertEqual(officer.get("/manage/99999999999999999999999").status_code, 422)

    def test_session_expiry_and_general_funds(self):
        officer = self.event()
        entry = dict(kind="expense", event=0, amount="0.10", note="Paper")
        self.assertEqual(officer.post("/ledger", data=entry).status_code, 303)
        self.assertIn("-$0.10", officer.get("/reports").text)
        for bad in ["0", "-1", "1.001", "1e3", "NaN"]:
            self.assertEqual(officer.post("/ledger", data=dict(entry, amount=bad)).status_code, 400)
        with connect() as db:
            db.execute("UPDATE sessions SET expires=0")
        self.assertEqual(officer.get("/reports").status_code, 401)
        self.assertEqual(officer.post("/ledger", data=entry).status_code, 401)
