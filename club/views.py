from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from fastapi.responses import HTMLResponse, RedirectResponse

from .forms import form_key

ZONE = ZoneInfo("America/Toronto")


def when(timestamp):
    return datetime.fromtimestamp(timestamp, ZONE).strftime("%a, %b %d · %I:%M %p %Z, %Y")


def money(cents):
    return f"{'-' if cents < 0 else ''}${abs(cents) // 100:,}.{abs(cents) % 100:02d}"


def action(url, label, fields=""):
    if key := form_key.get():
        fields = f'<input type="hidden" name="club_form" value="{key}">' + fields
    return f'<form method="post" action="{url}">{fields}<button>{label}</button></form>'


def page(title, body, member=None, status=200):
    if member:
        nav = '<a href="/account">My membership</a>'
        badge = f' <span class="badge">{member["unread"]}</span>' if member["unread"] else ""
        nav += f'<a href="/messages">Messages{badge}</a>'
        if member["admin"]:
            nav += '<a href="/manage">Manage</a><a href="/reports">Reports</a>'
        nav += action("/logout", "Sign out")
    else:
        nav = '<a href="/join">Join the club</a><a href="/login">Sign in</a>'
    return HTMLResponse(f"""<!doctype html>
<html lang="en-CA">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} | COSC Club</title>
<link rel="stylesheet" href="/static/styles.css">
</head>
<body>
<header><nav><a class="brand" href="/">COSC <span>Club</span></a>
<a href="/events">Events</a>{nav}</nav></header>
<main><h1>{escape(title)}</h1>{body}</main>
<footer>COSC Club · All events use Toronto time</footer>
</body></html>""", status_code=status)


def redirect(path):
    return RedirectResponse(path, status_code=303)


def table(headings, rows):
    head = "".join(f'<th scope="col">{item}</th>' for item in headings)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
                   for row in rows)
    if not body:
        return "<p>Nothing to show yet.</p>"
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'
