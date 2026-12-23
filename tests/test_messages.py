import time
from datetime import datetime, timedelta

from club.database import connect, initialize, one
from club.views import ZONE
from tests.test_club import ClubFixture


class MessageTests(ClubFixture):
    def people(self):
        users = []
        for name, admin in [("Alex", True), ("Lee", True), ("Sam", False)]:
            user = self.signup(name.lower() + "@example.org", admin)
            user.post("/account", data={"name": name})
            users.append(user)
        return users

    def schedule(self, host):
        start = datetime.now(ZONE) + timedelta(days=3)
        fields = dict(title="Python night", venue="Library", capacity=5,
                      starts=start.strftime("%Y-%m-%dT16:00"), host=2)
        self.assertEqual(host.post("/manage/events", data=fields).status_code, 303)
        return fields

    def test_host_and_attendee_routing(self):
        host, other, student = self.people()
        fields = self.schedule(host)
        self.assertIn("Event host: Alex", student.get("/events").text)
        self.assertNotIn("Event host: Alex", self.client.get("/events").text)
        self.assertNotIn("New event:", host.get("/messages").text)
        for user in (other, student):
            self.assertIn("New event: Python night", user.get("/messages").text)
        self.assertEqual(other.post("/manage/1/claim").status_code, 409)
        self.assertEqual(student.post("/manage/1/claim").status_code, 403)
        self.assertEqual(student.post("/events/1/register").status_code, 303)
        self.assertEqual(student.post("/events/1/register").status_code, 409)
        self.assertEqual(host.get("/messages").text.count("Sam joined Python night"), 1)
        self.assertNotIn("Sam joined", other.get("/messages").text)
        self.assertEqual(other.post("/manage/1/edit", data=dict(fields, venue="Lab")).status_code, 303)
        self.assertIn("Event host: Alex", other.get("/manage/1").text)
        self.assertIn("Event updated: Python night", student.get("/messages").text)
        self.assertNotIn("Event updated:", other.get("/messages").text)
        for _ in range(2):
            student.post("/events/1/cancel")
        self.assertEqual(host.get("/messages").text.count("Sam left Python night"), 1)
        self.assertNotIn("Sam left", other.get("/messages").text)
        student.post("/events/1/register")
        other.post("/manage/1/cancel", data={"confirm": "on"})
        inbox = student.get("/messages").text
        self.assertIn("Event cancelled", inbox)
        self.assertNotIn("View event", inbox)
        self.assertNotIn("Event cancelled", other.get("/messages").text)

    def test_direct_broadcast_and_read_isolation(self):
        sender, other, student = self.people()
        data = dict(recipient=3, subject="Private note", body="Hi <Sam> & friends")
        self.assertEqual(self.client.get("/messages").status_code, 401)
        self.assertEqual(student.post("/messages/send", data=data).status_code, 403)
        self.assertEqual(student.get("/messages/sent").status_code, 403)
        self.assertEqual(sender.post("/messages/send", data=data).status_code, 303)
        self.assertIn("Private note", sender.get("/messages/sent").text)
        self.assertNotIn("Private note", other.get("/messages/sent").text)
        self.assertNotIn("Private note", other.get("/messages").text)
        self.assertIn("Hi &lt;Sam&gt; &amp; friends", student.get("/messages").text)
        self.assertNotIn("sam@example.org", student.get("/messages").text)
        self.assertEqual(other.post("/messages/1/read").status_code, 404)
        self.assertEqual(sender.post("/messages/send", data=dict(data, recipient=0, subject="Club news")).status_code, 303)
        self.assertNotIn("Club news", sender.get("/messages").text)
        for user in (other, student):
            self.assertIn("Club news", user.get("/messages").text)
        self.assertEqual(student.post("/messages/read-all", data={"through": 1}).status_code, 303)
        self.assertEqual(student.get("/messages").text.count("Mark as read"), 1)
        student.post("/messages/2/read")
        self.assertNotIn("Mark as read", student.get("/messages").text)
        self.assertIn("Mark as read", other.get("/messages").text)

    def test_inactive_recipients_and_registration_release(self):
        host, other, student = self.people()
        self.schedule(host)
        student.post("/events/1/register")
        other.post("/members/3/pause")
        self.assertIn("Sam left", host.get("/messages").text)
        data = dict(recipient=3, subject="Reminder", body="See you soon")
        self.assertEqual(host.post("/messages/send", data=data).status_code, 404)
        self.assertEqual(host.post("/messages/send", data=dict(data, recipient=0, body="  ")).status_code, 400)
        self.assertEqual(host.post("/messages/send", data=dict(data, recipient=0)).status_code, 303)
        with connect() as db:
            self.assertEqual(one(db, "SELECT count(*) FROM inbox WHERE member=3")[0], 1)
        self.assertIn("Reminder", other.get("/messages").text)

    def test_upgrade_and_claim(self):
        host = self.signup("original@example.org", True)
        with connect() as db:
            # Recreate the pre-inbox schema in this temporary test database.
            db.executescript("DROP VIEW hosted_events; DROP TABLE event_hosts; DROP TABLE inbox; DROP TABLE messages;")
            db.execute("INSERT INTO events(title,venue,starts,capacity) VALUES('Old event','Hall',?,10)",
                       (int(time.time()) + 86400,))
            db.execute("INSERT INTO registrations(event,member) VALUES(1,1)")
        initialize()
        initialize()
        self.assertIn("Unassigned", host.get("/manage/1").text)
        self.assertEqual(host.post("/manage/1/claim").status_code, 303)
        initialize()
        self.assertIn("Event host: Ada &lt;L&gt;", host.get("/events").text)
        self.assertIn("You're registered", host.get("/events").text)
        self.assertEqual(host.post("/manage/1/claim").status_code, 409)

    def test_pagination_and_restart(self):
        from club.messages import deliver
        member = self.signup()
        with connect() as db:
            for index in range(21):
                deliver(db, [1], f"Notice {index:02}", "Sample")
        initialize()
        first = member.get("/messages").text
        self.assertEqual(first.count('class="message fresh"'), 20)
        self.assertIn("Notice 20", first)
        self.assertNotIn("Notice 00", first)
        self.assertIn("Notice 00", member.get("/messages?before=2").text)
        member.post("/messages/read-all", data={"through": 21})
        initialize()
        self.assertNotIn("Mark as read", member.get("/messages?before=2").text)
