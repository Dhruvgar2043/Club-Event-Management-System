"""Queue messages in the same transaction as the change they describe."""
import logging
import os
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage

from .database import connect, folder, one

_lock = threading.Lock()


def queue(db, email, subject, body, expires=None):
    db.execute("INSERT INTO mail(recipient, subject, body, expires) VALUES(?,?,?,?)",
               (email, subject, body, expires))


def deliver(row):
    host = os.getenv("SMTP_HOST")
    if not host:
        outbox = folder() / "outbox"
        outbox.mkdir(mode=0o700, exist_ok=True)
        path = outbox / f"{row['id']}-{time.time_ns()}.txt"
        path.write_text(f"To: {row['recipient']}\n{row['subject']}\n\n{row['body']}", encoding="utf8")
        return

    message = EmailMessage()
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = row["recipient"]
    message["Subject"] = row["subject"]
    message.set_content(row["body"])
    with smtplib.SMTP_SSL(host, int(os.getenv("SMTP_PORT", "465")),
                          context=ssl.create_default_context(), timeout=10) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(message)


def flush():
    # One server process owns delivery. Leave failed messages for a later retry.
    with _lock, connect() as db:
        for item in db.execute("SELECT id FROM mail ORDER BY id").fetchall():
            row = one(db, "SELECT * FROM mail WHERE id=?", item["id"])
            if not row:
                continue
            if row["expires"] is None or row["expires"] > time.time():
                try:
                    deliver(row)
                except (OSError, KeyError, ValueError):
                    logging.warning("Delivery failed for message %s. Check SMTP settings.", row["id"])
                    continue
            db.execute("DELETE FROM mail WHERE id=?", (row["id"],))
            db.commit()


if __name__ == "__main__":
    flush()
