import time
from datetime import datetime
from html import escape
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Path, Request

from . import mail, messages
from .auth import URL, current
from .database import connect, one
from .views import ZONE, action, page, redirect, table, when

router = APIRouter()
RecordID = Annotated[int, Path(ge=1, le=2**63 - 1)]


@router.get("/")
@router.get("/events")
def events(request: Request):
    with connect() as db:
        user = current(db, request, required=False)
        rows = db.execute("""
            SELECT e.*, count(r.member) AS booked, max(r.member=?) AS mine
            FROM hosted_events e LEFT JOIN registrations r ON e.id=r.event
            WHERE e.cancelled=0 AND e.starts>? GROUP BY e.id ORDER BY e.starts
        """, (user["id"] if user else 0, time.time())).fetchall()
    home = request.url.path == "/"
    body = ""
    if home:
        body = """<p class="intro">Meet other computer science students at workshops, talks and club nights.</p>
        <p><a href="/events">Browse the calendar →</a></p><h2>Coming up</h2>"""
        rows = rows[:3]
    if not rows:
        body += "<section><h2>No upcoming events</h2><p>Check back after the next club meeting.</p></section>"
    for event in rows:
        left = event["capacity"] - event["booked"]
        path = f"/events/{event['id']}"
        if event["mine"]:
            controls = "<strong>You're registered</strong>" + action(path + "/cancel", "Cancel registration")
        elif not left:
            controls = "<strong>Fully booked</strong>"
        elif user:
            controls = action(path + "/register", "Register")
        else:
            controls = '<a href="/login">Sign in to register →</a>'
        host = host_label(event) if user else ""
        body += f"""<article id="event-{event['id']}"><div><small>{when(event['starts'])}</small>
        <h2>{escape(event['title'])}</h2><p>{escape(event['venue'])} · {left} spots left</p>{host}</div>
        <div>{controls}</div></article>"""
    return page("COSC Club" if home else "Upcoming events", body, user)


def host_label(event):
    return f"<div>Event host: {escape(event['host_name'] or 'Unassigned')}</div>"


def notify_host(db, event, member, joined):
    if event["host_id"] and event["host_id"] != member["id"]:
        verb = "joined" if joined else "left"
        messages.deliver(db, [event["host_id"]], "New registration" if joined else "Registration cancelled",
                         f"{member['name']} {verb} {event['title']} · {when(event['starts'])}",
                         event=event["id"])


def get_event(db, event_id):
    event = one(db, "SELECT * FROM hosted_events WHERE id=?", event_id)
    if not event:
        raise HTTPException(404, "Event not found.")
    return event


@router.post("/events/{event_id}/register")
@router.post("/events/{event_id}/cancel")
def registration(event_id: RecordID, request: Request, tasks: BackgroundTasks):
    with connect() as db:
        # Serialize the capacity check and insert, even for the last free seat.
        db.execute("BEGIN IMMEDIATE")
        user = current(db, request)
        event = get_event(db, event_id)
        if event["cancelled"] or event["starts"] <= time.time():
            raise HTTPException(409, "Registration has closed.")
        pair = (event_id, user["id"])
        if request.url.path.endswith("/cancel"):
            removed = db.execute("DELETE FROM registrations WHERE event=? AND member=?", pair)
            if removed.rowcount:
                notify_host(db, event, user, joined=False)
        else:
            count = one(db, "SELECT count(*) FROM registrations WHERE event=?", event_id)[0]
            if count >= event["capacity"]:
                raise HTTPException(409, "This event is full.")
            result = db.execute("INSERT OR IGNORE INTO registrations(event,member) VALUES(?,?)", pair)
            if not result.rowcount:
                raise HTTPException(409, "You're already registered.")
            notify_host(db, event, user, joined=True)
            mail.queue(db, user["email"], "Registration confirmed",
                       f"{event['title']} at {event['venue']} · {when(event['starts'])}")
            tasks.add_task(mail.flush)
    return redirect("/events")


@router.get("/manage")
def manage(request: Request):
    with connect() as db:
        user = current(db, request, admin=True)
        fields = """<label>Event name<input required name="title" maxlength="100"></label>
        <label>Location<input required name="venue" maxlength="120"></label>
        <label>Start in Toronto<input required type="datetime-local" name="starts"></label>
        <label>Capacity<input required type="number" name="capacity" min="1" max="10000"></label>"""
        body = "<section><h2>Schedule an event</h2>" + action("/manage/events", "Create event", fields) + "</section>"
        body += "<h2>Events</h2>"
        for event in db.execute("SELECT * FROM hosted_events ORDER BY starts DESC"):
            path = f"/manage/{event['id']}"
            link = f'<a href="{path}">{escape(event["title"])}</a>'
            if event["cancelled"]:
                link += " (cancelled)"
            button = ""
            if not event["cancelled"] and not event["announced"] and event["starts"] > time.time():
                button = action(path + "/announce", "Email subscribers")
            body += f"<article><div>{link}<p>{when(event['starts'])}</p>{host_label(event)}</div>{button}</article>"
        body += "<h2>Members</h2>"
        rows = []
        for m in db.execute("SELECT * FROM members ORDER BY name"):
            control = "Officer" if m["admin"] else action(
                f"/members/{m['id']}/{'pause' if m['active'] else 'resume'}",
                "Pause membership" if m["active"] else "Reactivate")
            rows.append([escape(m["name"]), escape(m["email"]), control])
        return page("Manage the club", body + table(["Name", "Email", "Access"], rows), user)


@router.post("/members/{member_id}/{change}")
def status(request: Request, member_id: RecordID, change: str):
    if change not in ("pause", "resume"):
        raise HTTPException(404)
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        current(db, request, admin=True)
        result = db.execute("UPDATE members SET active=? WHERE id=? AND admin=0", (change == "resume", member_id))
        if not result.rowcount:
            raise HTTPException(404, "Member unavailable.")
        if change == "pause":
            db.execute("DELETE FROM sessions WHERE member=?", (member_id,))
            db.execute("DELETE FROM links WHERE email=(SELECT email FROM members WHERE id=?)", (member_id,))
            now = time.time()
            member = one(db, "SELECT id,name FROM members WHERE id=?", member_id)
            for event in db.execute("""SELECT e.* FROM hosted_events e JOIN registrations r ON r.event=e.id
                                       WHERE r.member=? AND e.starts>? AND e.cancelled=0""", (member_id, now)):
                notify_host(db, event, member, joined=False)
            db.execute("""DELETE FROM registrations WHERE member=? AND
                        event IN (SELECT id FROM events WHERE starts>? AND cancelled=0)""", (member_id, now))
    return redirect("/manage")


def start_time(starts, title, venue):
    try:
        local = datetime.strptime(starts, "%Y-%m-%dT%H:%M").replace(tzinfo=ZONE)
        stamp = int(local.timestamp())
        if datetime.fromtimestamp(stamp, ZONE) != local or local.utcoffset() != local.replace(fold=1).utcoffset():
            raise ValueError
    except (ValueError, OverflowError, OSError):
        raise HTTPException(400, "Choose an unambiguous Toronto date and time.")
    if not title.strip() or not venue.strip() or stamp <= time.time():
        raise HTTPException(400, "Enter a name, location and future start time.")
    return stamp


@router.post("/manage/events")
def create(request: Request, title: str = Form(max_length=100), venue: str = Form(max_length=120),
           starts: str = Form(), capacity: int = Form(ge=1, le=10000)):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        host = current(db, request, admin=True)
        stamp = start_time(starts, title, venue)
        event_id = db.execute("INSERT INTO events(title,venue,starts,capacity) VALUES(?,?,?,?)",
                              (title.strip(), venue.strip(), stamp, capacity)).lastrowid
        db.execute("INSERT INTO event_hosts(event,member) VALUES(?,?)", (event_id, host["id"]))
        messages.deliver(db, messages.active_members(db, host["id"]), f"New event: {title.strip()}",
                         f"{host['name']} is hosting at {venue.strip()} · {when(stamp)}. "
                         "Check the Events tab to reserve your spot.", event=event_id)
    return redirect("/manage")


@router.post("/manage/{event_id}/announce")
def announce(request: Request, event_id: RecordID, tasks: BackgroundTasks):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        current(db, request, admin=True)
        event = get_event(db, event_id)
        if event["cancelled"] or event["announced"] or event["starts"] <= time.time():
            raise HTTPException(409, "This event was announced or has started.")
        subscribers = db.execute("SELECT email FROM members WHERE active=1 AND announcements=1").fetchall()
        if not subscribers:
            raise HTTPException(409, "No active members have opted in. Try again after someone subscribes.")
        for m in subscribers:
            mail.queue(db, m["email"], "New COSC event",
                       f"{event['title']} · {event['venue']} · {when(event['starts'])}\n"
                       f"{URL}/events\nChange email preferences: {URL}/account", event["starts"])
        db.execute("UPDATE events SET announced=1 WHERE id=?", (event_id,))
        tasks.add_task(mail.flush)
    return redirect("/manage")


@router.get("/manage/{event_id}")
def roster(request: Request, event_id: RecordID):
    with connect() as db:
        user = current(db, request, admin=True)
        event = get_event(db, event_id)
        rows = db.execute("""SELECT m.id, m.name, r.attended FROM registrations r
                           JOIN members m ON r.member=m.id WHERE event=? ORDER BY m.name""", (event_id,))
        body = f"<p>{when(event['starts'])} · {escape(event['venue'])}</p>"
        body += host_label(event)
        if event["cancelled"]:
            return page(event["title"], body + "<strong>Cancelled</strong>", user)
        if event["starts"] > time.time():
            if not event["host_id"]:
                body += action(f"/manage/{event_id}/claim", "Become event host")
            local = datetime.fromtimestamp(event["starts"], ZONE).strftime("%Y-%m-%dT%H:%M")
            fields = f"""<label>Name<input name="title" required value="{escape(event['title'])}"></label>
            <label>Location<input name="venue" required value="{escape(event['venue'])}"></label>
            <label>Start in Toronto<input type="datetime-local" name="starts" required value="{local}"></label>
            <label>Capacity<input name="capacity" type="number" min="1" max="10000" value="{event['capacity']}" required></label>"""
            body += "<details><summary>Edit event</summary>" + action(f"/manage/{event_id}/edit", "Save and notify attendees", fields) + "</details>"
            body += action(f"/manage/{event_id}/cancel", "Cancel event",
                           '<label><input type="checkbox" required name="confirm"> Cancel and notify everyone registered</label>')
        body += table(["Registered member", "Attendance"], [
            [escape(m["name"]), action(f"/manage/{event_id}/attendance/{m['id']}",
             "Undo check-in" if m["attended"] else "Check in",
             f'<input type="hidden" name="present" value="{1-m["attended"]}">')] for m in rows])
        return page(event["title"], body, user)


@router.post("/manage/{event_id}/attendance/{member_id}")
def check_in(request: Request, event_id: RecordID, member_id: RecordID, present: int = Form(ge=0, le=1)):
    with connect() as db:
        current(db, request, admin=True)
        if get_event(db, event_id)["cancelled"]:
            raise HTTPException(409, "The event was cancelled.")
        result = db.execute("UPDATE registrations SET attended=? WHERE event=? AND member=?",
                            (present, event_id, member_id))
        if not result.rowcount:
            raise HTTPException(404, "No registration found.")
    return redirect(f"/manage/{event_id}")


def notify_attendees(db, event_id, subject, message):
    recipients = db.execute("""SELECT m.id, m.email FROM members m JOIN registrations r ON m.id=r.member
                               WHERE r.event=? AND m.active=1""", (event_id,)).fetchall()
    messages.deliver(db, [row["id"] for row in recipients], subject, message, event=event_id)
    for recipient in recipients:
        mail.queue(db, recipient["email"], "COSC event update", message)


def upcoming(db, request, event_id):
    db.execute("BEGIN IMMEDIATE")
    current(db, request, admin=True)
    event = get_event(db, event_id)
    if event["cancelled"] or event["starts"] <= time.time():
        raise HTTPException(409, "Only upcoming events can change.")
    return event


@router.post("/manage/{event_id}/edit")
def edit(request: Request, event_id: RecordID, tasks: BackgroundTasks, title: str = Form(max_length=100),
         venue: str = Form(max_length=120), starts: str = Form(), capacity: int = Form(ge=1, le=10000)):
    with connect() as db:
        old = upcoming(db, request, event_id)
        stamp = start_time(starts, title, venue)
        if capacity < one(db, "SELECT count(*) FROM registrations WHERE event=?", event_id)[0]:
            raise HTTPException(409, "Capacity cannot drop below the number already registered.")
        db.execute("UPDATE events SET title=?,venue=?,starts=?,capacity=? WHERE id=?",
                   (title.strip(), venue.strip(), stamp, capacity, event_id))
        if (old["title"], old["venue"], old["starts"]) != (title.strip(), venue.strip(), stamp):
            notify_attendees(db, event_id, f"Event updated: {old['title']}",
                             f"Updated: {title.strip()} · {venue.strip()} · {when(stamp)}. "
                             "Your registration is still valid.")
        tasks.add_task(mail.flush)
    return redirect(f"/manage/{event_id}")


@router.post("/manage/{event_id}/cancel")
def cancel(request: Request, event_id: RecordID, tasks: BackgroundTasks, confirm: bool = Form(False)):
    with connect() as db:
        event = upcoming(db, request, event_id)
        if not confirm:
            raise HTTPException(400, "Confirm cancellation first.")
        db.execute("UPDATE events SET cancelled=1 WHERE id=?", (event_id,))
        notify_attendees(db, event_id, "Event cancelled",
                         f"Cancelled: {event['title']} · {when(event['starts'])}. "
                         "You were registered for this event. No action is needed.")
        tasks.add_task(mail.flush)
    return redirect("/manage")


@router.post("/manage/{event_id}/claim")
def claim(request: Request, event_id: RecordID):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        host = current(db, request, admin=True)
        event = get_event(db, event_id)
        if event["host_id"] or event["cancelled"] or event["starts"] <= time.time():
            raise HTTPException(409, "Only an upcoming event without a host can be claimed.")
        db.execute("""INSERT INTO event_hosts(event,member) VALUES(?,?)
                      ON CONFLICT(event) DO UPDATE SET member=excluded.member""",
                   (event_id, host["id"]))
    return redirect(f"/manage/{event_id}")
