import os
import tempfile
import time
import unittest
from unittest.mock import patch

from club import mail
from club.database import connect, initialize, one


class DeliveryTests(unittest.TestCase):
    def test_retry_and_expired_mail(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, CLUB_DATA=directory, SMTP_HOST="mail.example.org", SMTP_PORT="465",
            SMTP_FROM="club@example.org", SMTP_USER="club", SMTP_PASSWORD="test-only"
        ), patch("club.mail.smtplib.SMTP_SSL") as smtp:
            initialize()
            with connect() as db:
                mail.queue(db, "member@example.org", "Old link", "expired", time.time() - 1)
                mail.queue(db, "member@example.org", "Workshop", "Room 4")
            smtp.side_effect = OSError("offline")
            with self.assertLogs(level="WARNING"):
                mail.flush()
            with connect() as db:
                self.assertEqual(one(db, "SELECT count(*) FROM mail")[0], 1)
            smtp.side_effect = None
            mail.flush()
            sent = smtp.return_value.__enter__.return_value.send_message
            sent.assert_called_once()
            message = sent.call_args.args[0]
            self.assertEqual(message["To"], "member@example.org")
            self.assertEqual(message["Subject"], "Workshop")
            with connect() as db:
                self.assertEqual(one(db, "SELECT count(*) FROM mail")[0], 0)
