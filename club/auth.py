import hashlib
import hmac
import re
import secrets
import time
from html import escape

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Request

from . import mail
from .database import connect, one
from .settings import public_url
from .views import action, page, redirect

router = APIRouter()
URL = public_url()
EMAIL = '<label>Email<input type="email" name="email" maxlength="254" autocomplete="email" required></label>'
PASSWORD = '<label>Password<input type="password" name="password" maxlength="256" autocomplete="current-password" required></label>'


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                         n=2**15, r=8, p=3, maxmem=64 * 1024**2)
    return salt + ":" + key.hex()


def current(db, request, *, required=True, admin=False):
    user = one(db, """SELECT m.*,
                      (SELECT count(*) FROM inbox WHERE member=m.id AND seen=0) AS unread,
                      (SELECT max(message) FROM inbox WHERE member=m.id) AS latest
                      FROM sessions s JOIN members m ON m.id=s.member
                      WHERE s.digest=? AND s.expires>? AND m.active=1""",
               digest(request.cookies.get("session", "")), time.time())
    if not user and required:
        raise HTTPException(401, "Sign in to continue.")
    if admin and not user["admin"]:
        raise HTTPException(403, "Only club officers can do that.")
    return user


def limit(request):
    client = request.client.host if request.client else "local"
    now = int(time.time())
    with connect() as db:
        db.execute("DELETE FROM attempts WHERE at<?", (now - 600,))
        if one(db, "SELECT count(*) FROM attempts WHERE client=?", client)[0] >= 20:
            raise HTTPException(429, "Try again in ten minutes.")
        db.execute("INSERT INTO attempts VALUES (?,?)", (client, now))


@router.get("/login")
def login_form():
    return page("Welcome back", action("/login", "Sign in", EMAIL + PASSWORD)
                + '<p><a href="/forgot">Forgot your password?</a></p>')


@router.post("/login")
def login(request: Request, email: str = Form(), password: str = Form(max_length=256)):
    limit(request)
    with connect() as db:
        user = one(db, "SELECT * FROM members WHERE email=? AND active=1", email.strip().lower())
        expected = user["password"] if user else "0" * 32 + ":"
        actual = password_hash(password, expected.split(":")[0])
        if not user or not hmac.compare_digest(expected, actual):
            raise HTTPException(401, "Check your email and password.")
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE expires<=? OR digest=?",
                   (time.time(), digest(request.cookies.get("session", ""))))
        db.execute("""INSERT INTO sessions SELECT ?, id, ? FROM members
                      WHERE id=? AND password=? AND active=1""",
                   (digest(token), int(time.time()) + 28800, user["id"], expected))
    response = redirect("/account")
    response.set_cookie("session", token, max_age=28800, httponly=True,
                        secure=URL.startswith("https://"), samesite="lax")
    return response


@router.post("/logout")
def logout(request: Request):
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE digest=?", (digest(request.cookies.get("session", "")),))
    response = redirect("/")
    response.delete_cookie("session")
    return response


@router.get("/join")
def join():
    return page("Join COSC", "<p>Verify your email, then choose a name and password.</p>"
                + action("/join", "Send my invitation", EMAIL))


@router.get("/forgot")
def forgot():
    return page("Reset your password", action("/forgot", "Send a reset link", EMAIL))


@router.post("/join")
@router.post("/forgot")
def request_link(request: Request, tasks: BackgroundTasks, email: str = Form(max_length=254)):
    limit(request)
    email = email.strip().lower()
    if not re.fullmatch(r"[a-z0-9_+.-]+@[a-z0-9.-]+\.[a-z]{2,}", email):
        raise HTTPException(400, "Enter a valid email address.")
    joining = request.url.path == "/join"
    now = int(time.time())
    with connect() as db:
        db.execute("DELETE FROM links WHERE expires<=?", (now,))
        member = one(db, "SELECT active FROM members WHERE email=?", email)
        if (joining and not member) or (not joining and member and member["active"]):
            key = secrets.token_urlsafe(32)
            db.execute("INSERT INTO links VALUES(?,?,?)", (digest(key), email, now + 1800))
            subject = "Join COSC" if joining else "Reset your COSC password"
            mail.queue(db, email, subject, f"Open within 30 minutes:\n{URL}/verify#{key}", now + 1800)
            tasks.add_task(mail.flush)
    return page("Check your inbox", "<p>If eligible, you’ll receive a link valid for 30 minutes. "
                "Already a member? <a href='/login'>Sign in</a> or <a href='/forgot'>reset your password</a>.</p>")


@router.get("/verify")
def verify_form():
    fields = """<input type="hidden" name="key">
    <label>Full name (new members only)<input name="name" autocomplete="name" maxlength="80"></label>
    <label>New password · 12 or more characters
    <input type="password" autocomplete="new-password" minlength="12" maxlength="256" name="password" required></label>"""
    return page("Set your password", action("/verify", "Save password", fields)
                + '<script src="/static/verify.js"></script>')


@router.post("/verify")
def verify(request: Request, tasks: BackgroundTasks, key: str = Form(), name: str = Form(""),
           password: str = Form(min_length=12, max_length=256)):
    limit(request)
    with connect() as db:
        token = one(db, "DELETE FROM links WHERE digest=? AND expires>? RETURNING email",
                    digest(key), time.time())
        if not token:
            raise HTTPException(400, "This link has expired or was already used.")
        email = token["email"]
        member = one(db, "SELECT * FROM members WHERE email=?", email)
        if not member:
            name = name.strip()
            if not 1 <= len(name) <= 80:
                raise HTTPException(400, "Enter your name and reopen the invitation.")
            db.execute("INSERT INTO members(name,email,password) VALUES(?,?,?)",
                       (name, email, password_hash(password)))
            mail.queue(db, email, "Welcome to COSC", f"Your membership is active. Browse events at {URL}/events")
            tasks.add_task(mail.flush)
        else:
            db.execute("UPDATE members SET password=? WHERE id=?", (password_hash(password), member["id"]))
            db.execute("DELETE FROM sessions WHERE member=?", (member["id"],))
        db.execute("DELETE FROM links WHERE email=?", (email,))
    return redirect("/login")


@router.get("/account")
def account(request: Request):
    with connect() as db:
        user = current(db, request)
        checked = "checked" if user["announcements"] else ""
        fields = f"""<label>Full name<input required name="name" maxlength="80" value="{escape(user['name'])}"></label>
        <label><input type="checkbox" name="subscribe" {checked}> Email me about new events</label>"""
        return page("My membership", f"<p>{escape(user['email'])}</p>" +
                    action("/account", "Save changes", fields) + '<p><a href="/events">View my events</a></p>', user)


@router.post("/account")
def update(request: Request, name: str = Form(max_length=80), subscribe: bool = Form(False)):
    with connect() as db:
        user = current(db, request)
        if not name.strip():
            raise HTTPException(400, "Enter your name.")
        db.execute("UPDATE members SET name=?, announcements=? WHERE id=?",
                   (name.strip(), subscribe, user["id"]))
    return redirect("/account")
