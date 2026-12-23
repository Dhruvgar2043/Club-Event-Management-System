import re
from decimal import Decimal
from html import escape

from fastapi import APIRouter, Form, HTTPException, Request

from .auth import current
from .database import connect
from .views import action, money, page, redirect, table, when

router = APIRouter()


@router.post("/ledger")
def record(request: Request, note: str = Form(max_length=160), amount: str = Form(),
           kind: str = Form(), event: int = Form(ge=0, le=2**63 - 1)):
    with connect() as db:
        user = current(db, request, admin=True)
        if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", amount) or not note.strip():
            raise HTTPException(400, "Use a description and a dollar amount with up to two decimal places.")
        cents = int(Decimal(amount) * 100)
        if not cents or kind not in ("income", "expense"):
            raise HTTPException(400, "Choose income or expense and enter a positive amount.")
        if event and not db.execute("SELECT id FROM events WHERE id=?", (event,)).fetchone():
            raise HTTPException(400, "Unknown event.")
        db.execute("INSERT INTO ledger(event,note,cents,author) VALUES(?,?,?,?)",
                   (event or None, note.strip(), cents if kind == "income" else -cents, user["id"]))
    return redirect("/reports")


@router.get("/reports")
def reports(request: Request):
    with connect() as db:
        db.execute("BEGIN")
        user = current(db, request, admin=True)
        # Aggregate separately so three guests never triple a single expense.
        events = db.execute("""
            SELECT e.*, r.booked, r.present, f.income, f.cost
            FROM events e
            LEFT JOIN (SELECT event, count(*) booked, sum(attended) present
                       FROM registrations GROUP BY event) r ON r.event=e.id
            LEFT JOIN (SELECT event, sum(max(cents,0)) income, sum(max(-cents,0)) cost
                       FROM ledger GROUP BY event) f ON f.event=e.id
            ORDER BY e.starts DESC
        """).fetchall()
        entries = db.execute("""SELECT l.*, e.title, m.name FROM ledger l
                               LEFT JOIN events e ON e.id=l.event JOIN members m ON m.id=l.author
                               ORDER BY l.id DESC""").fetchall()
    income = sum(max(row["cents"], 0) for row in entries)
    costs = sum(max(-row["cents"], 0) for row in entries)
    body = f"""<section><small>Club balance · CAD</small><h2>{money(income-costs)}</h2>
    <p>Income {money(income)} · Expenses {money(costs)}</p></section>
    <p>Use your browser’s Print command to save a PDF.</p><h2>Event activity</h2>"""
    body += table(["Event", "Booked", "Attended", "Income", "Expenses"], [
        [escape(e["title"]) + (" (cancelled)" if e["cancelled"] else "") + "<br>" + when(e["starts"]), e["booked"] or 0, e["present"] or 0,
         money(e["income"] or 0), money(e["cost"] or 0)] for e in events])
    options = "".join(f'<option value="{e["id"]}">{escape(e["title"])} · {when(e["starts"])}</option>' for e in events)
    fields = f"""<label>Event<select name="event"><option value="0">General club funds</option>{options}</select></label>
    <label>Type<select name="kind"><option value="expense">Expense</option><option value="income">Income</option></select></label>
    <label>Amount (CAD)<input type="number" step="0.01" min="0.01" max="9999999.99" name="amount" required></label>
    <label>Description<input name="note" maxlength="160" required></label>"""
    body += "<details><summary>Record a transaction</summary>" + action("/ledger", "Record entry", fields) + "</details>"
    body += "<h2>Ledger</h2>" + table(["UTC", "Event", "Description", "Entered by", "CAD"], [
        [r["added"], escape(r["title"] or "General"), escape(r["note"]), escape(r["name"]),
         money(r["cents"])] for r in entries])
    return page("Club reports", body, user)
