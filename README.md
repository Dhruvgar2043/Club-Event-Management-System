# COSC Club

A small web app for running a campus club. Students can join, find events and reserve a seat. Club officers can schedule workshops, check people in and see where the budget went.

The app uses Python, FastAPI and SQLite. Pages render on the server, so there’s no frontend build step. The only browser script handles the one-time link used for joining and password recovery.

## Run in GitHub Codespaces

In the Codespaces terminal, run:

```bash
python -m pip install -r requirements.txt
unset CLUB_URL
python -m uvicorn club.main:app --host 0.0.0.0 --port 8000
```

Open **Ports → 8000 → Open in Browser**. Keep the port private. The app uses the current Codespace’s HTTPS address for forms and email links. Local email previews are in `data/outbox/` in the Codespaces Explorer. Use the Linux officer command below in a second terminal.

## Run locally

Use Python 3.12. From the repository root on Windows, open PowerShell and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn club.main:app
```

On macOS or Linux:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn club.main:app
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Use this exact address because the server checks the origin of form submissions. On first launch it creates `data/club.sqlite3`. The calendar starts empty.

## Try a club night

1. Click **Join the club** and enter a test address such as `alex@example.org`.
2. Open the newest text file in `data/outbox/`. Copy the entire link, including the part after `#`, into your browser. Choose your name and a password of at least 12 characters.
3. Give that account officer access in a second terminal from the project root. On Windows run `.\.venv\Scripts\python.exe -m club.admin alex@example.org`. On macOS or Linux activate the same environment and run `python -m club.admin alex@example.org`.
4. Sign in again. Choose **Manage** and schedule a club night. Click its title to see the roster, edit the event or cancel it.
5. In a separate browser profile, join as another student. Under **My membership**, opt in to event emails. Register on the **Events** page.
6. As the officer, check the student in and record a room rental under **Reports**. Print the report to PDF to share a copy with the committee.

Local email previews stay on your machine. Anyone with access to the preview directory can use an unexpired link. Never expose that directory through a web server.

## Messages and event hosts

Open **Messages** after signing in. A number next to the tab shows unread messages when you load a page. Follow **View event** to find an upcoming event, or mark notices as read individually or together.

| When this happens | Who gets an inbox message |
| --- | --- |
| An officer creates an event | All other active accounts |
| Someone registers or leaves | The event host, unless it was their own reservation |
| The time, venue or title changes | Active registered attendees |
| The event is cancelled | Active registered attendees |

Officers can open **Messages → Write a message** to contact one person or everyone else with an active account. **Sent** shows their own outgoing notes. Inbox messages stay inside the app. Email subscriptions are separate.

The creating officer becomes the host. Other officers can help edit the schedule without changing who receives registration alerts. Older events have no recorded creator. Open **Manage → event title → Become event host** to claim an unassigned upcoming event. The database adds the new tables at startup and keeps existing reservations.

## Where to start reading

| File | Responsibility |
| --- | --- |
| [club/main.py](club/main.py) | Application setup, request checks and links from the old site |
| [club/auth.py](club/auth.py) | Membership, sessions and password recovery |
| [club/events.py](club/events.py) | Scheduling, registration, attendance and announcements |
| [club/messages.py](club/messages.py) | Inbox, delivery, unread status and officer messages |
| [club/reports.py](club/reports.py) | Ledger entries and event totals |
| [club/schema.sql](club/schema.sql) | Tables, constraints and indexes |
| [club/views.py](club/views.py) and [static](club/static/) | Shared layout, forms, styles and verification script |
| [club/mail.py](club/mail.py) | Email previews, delivery and retries |
| [tests/test_club.py](tests/test_club.py) | Integration tests using temporary databases |

## Tests

Run `python -m unittest discover -s tests -v` from the activated environment. On Windows you can use `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. Tests use temporary storage and disable SMTP.

For a browser check, install Google Chrome and run `python -m pip install playwright==1.62.0`, then `python -m tests.browser` with port 8000 free. It starts its own temporary server and checks signup, scheduling and mobile reservations.

## Background

This started as a CS3506 team project at Algoma University. The [coursework notes](docs/coursework.md) explain the original design and how this version differs. See the [operator guide](docs/operations.md) before configuring email or hosting the app. This version targets a local, single-process installation.
