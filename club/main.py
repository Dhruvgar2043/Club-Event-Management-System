import logging
import secrets
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import auth, events, forms, messages, reports
from .database import initialize
from .settings import trusted_hosts
from .views import page, redirect


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted_hosts(auth.URL))
app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")
for module in (auth, events, messages, reports):
    app.include_router(module.router, dependencies=[Depends(forms.check_submission)])


@app.middleware("http")
async def protect(request: Request, call_next):
    cookie = request.cookies.get(forms.COOKIE, "")
    key = ""
    if forms.forwarded():
        key = cookie if forms.valid_key(cookie) else secrets.token_hex(32)
    context = forms.form_key.set(key)
    try:
        response = await call_next(request)
    finally:
        forms.form_key.reset(context)
    if key and key != cookie and response.headers.get("content-type", "").startswith("text/html"):
        response.set_cookie(forms.COOKIE, key, httponly=True, secure=True, samesite="lax", path="/")
    if response.status_code == 400 and request.method == "GET":
        logging.getLogger("uvicorn.error").warning("Rejected request host: %r", request.headers.get("host", "")[:180])
    response.headers.update({
        "Cache-Control": "no-store",
        "Referrer-Policy": "same-origin",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    })
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return page("Check your entries", "<p>Review the required fields and try again.</p>", status=422)


@app.exception_handler(HTTPException)
async def problem(request, exc):
    title = "Access denied" if exc.status_code == 403 else "Couldn’t complete that request"
    return page(title, f"<p>{escape(str(exc.detail))}</p>"
                '<a href="/">Return home</a>', status=exc.status_code)


# Preserve bookmarks from the original static site.
def forward(destination):
    def route():
        return redirect(destination)
    return route


for old, new in {"index": "/", "membership": "/join", "login": "/login",
                 "forgot-password": "/forgot", "events": "/events"}.items():
    app.add_api_route(f"/{old}.html", forward(new))
