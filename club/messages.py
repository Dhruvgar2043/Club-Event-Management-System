"""In-app delivery. Each recipient has an independent read state."""
import time
from html import escape

from fastapi import APIRouter, Form, HTTPException, Path, Query, Request

from .auth import current
from .database import connect, one
from .views import action, page, redirect, when

router = APIRouter()
PAGE_SIZE = 20
MAX_ID = 2**63 - 1


def deliver(db, recipients, subject, body, *, event=None, sender=None, audience="Club update"):
    # Use the caller's transaction so a failed event change never leaves an alert.
    if not recipients:
        return
    message = db.execute("""INSERT INTO messages(sender, audience, subject, body, event)
                            VALUES(?,?,?,?,?)""", (sender, audience, subject, body, event)).lastrowid
    db.executemany("INSERT INTO inbox(member, message) VALUES(?,?)",
                   ((recipient, message) for recipient in recipients))


def active_members(db, exclude):
    return [row["id"] for row in db.execute(
        "SELECT id FROM members WHERE active=1 AND id<>?", (exclude,))]


def composer(db, user):
    options = ['<option value="">Choose a recipient</option>',
               '<option value="0">Everyone else · all active accounts</option>']
    for row in db.execute("SELECT id,name,email FROM members WHERE active=1 AND id<>? ORDER BY name,email",
                          (user["id"],)):
        label = escape(f"{row['name']} ({row['email']})")
        options.append(f'<option value="{row["id"]}">{label}</option>')
    fields = f"""<label>Send to<select required name="recipient">{''.join(options)}</select></label>
        <label>Subject<input required name="subject" maxlength="100"></label>
        <label>Message<textarea name="body" required rows="5" maxlength="2000"></textarea></label>"""
    return ('<details><summary>Write a message</summary><p>Delivered to the club inbox only.</p>'
            + action("/messages/send", "Send message", fields) + "</details>")


@router.post("/messages/send")
def send(request: Request, recipient: int = Form(ge=0, le=MAX_ID),
         subject: str = Form(max_length=100), body: str = Form(max_length=2000)):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        user = current(db, request, admin=True)
        if not subject.strip() or not body.strip():
            raise HTTPException(400, "Enter both a subject and a message.")
        if recipient:
            target = one(db, "SELECT name,email FROM members WHERE active=1 AND id=? AND id<>?",
                         recipient, user["id"])
            if not target:
                raise HTTPException(404, "Choose an active member.")
            recipients = [recipient]
            audience = f"{target['name']} ({target['email']})"
        else:
            recipients = active_members(db, user["id"])
            if not recipients:
                raise HTTPException(409, "There are no other active accounts yet.")
            audience = f"Everyone · {len(recipients)} delivered"
        deliver(db, recipients, subject.strip(), body.strip(), sender=user["id"], audience=audience)
    return redirect("/messages/sent")


def card(row, sent):
    label = "To " + row["audience"] if sent else row["author"] or "COSC Club"
    fresh = not sent and not row["seen"]
    badge = '<span class="badge">New</span>' if fresh else ""
    controls = action(f"/messages/{row['id']}/read", "Mark as read") if fresh else ""
    if row["event"] and not row["cancelled"] and row["starts"] > time.time():
        controls = f'<a href="/events#event-{row["event"]}">View event →</a>' + controls
    return f"""<article class="message{' fresh' if fresh else ''}">
        <small>{escape(label)} · {when(row['created'])}</small> {badge}
        <h2>{escape(row['subject'])}</h2><p>{escape(row['body'])}</p>
        <div class="tools">{controls}</div></article>"""


@router.get("/messages")
@router.get("/messages/sent")
def mailbox(request: Request, before: int = Query(MAX_ID, ge=1, le=MAX_ID)):
    sent = request.url.path == "/messages/sent"
    with connect() as db:
        user = current(db, request, admin=sent)
        body = ""
        if user["admin"]:
            body = ('<div class="tools"><a href="/messages">Inbox</a>'
                    '<a href="/messages/sent">Sent</a></div>' + composer(db, user))
        args = (user["id"], before, PAGE_SIZE + 1)
        if sent:
            rows = db.execute("""SELECT * FROM messages WHERE sender=? AND id<?
                                 ORDER BY id DESC LIMIT ?""", args).fetchall()
        else:
            rows = db.execute("""SELECT m.*, i.seen, s.name AS author, e.starts, e.cancelled
                                 FROM inbox i JOIN messages m ON m.id=i.message
                                 LEFT JOIN members s ON s.id=m.sender
                                 LEFT JOIN events e ON e.id=m.event
                                 WHERE i.member=? AND i.message<?
                                 ORDER BY i.message DESC LIMIT ?""", args).fetchall()
            if user["unread"]:
                body += action("/messages/read-all", "Mark all as read",
                               f'<input type="hidden" name="through" value="{user["latest"]}">')
        if not rows:
            body += "<p>No messages yet.</p>"
        body += "".join(card(row, sent) for row in rows[:PAGE_SIZE])
        path = "/messages/sent" if sent else "/messages"
        if before != MAX_ID:
            body += f'<a href="{path}">Newest messages</a> '
        if len(rows) > PAGE_SIZE:
            body += f'<a href="{path}?before={rows[PAGE_SIZE-1]["id"]}">Older messages →</a>'
    return page("Sent messages" if sent else "Messages", body, user)


@router.post("/messages/{message_id}/read")
def read(request: Request, message_id: int = Path(ge=1, le=MAX_ID)):
    with connect() as db:
        user = current(db, request)
        result = db.execute("UPDATE inbox SET seen=1 WHERE member=? AND message=?",
                            (user["id"], message_id))
        if not result.rowcount:
            raise HTTPException(404, "Message not found.")
    return redirect("/messages")


@router.post("/messages/read-all")
def read_all(request: Request, through: int = Form(ge=1, le=MAX_ID)):
    with connect() as db:
        user = current(db, request)
        db.execute("UPDATE inbox SET seen=1 WHERE member=? AND message<=?", (user["id"], through))
    return redirect("/messages")
