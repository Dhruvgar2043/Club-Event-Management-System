"""Test-only ASGI adapter for a proxy that rewrites Host and Origin."""
from club.main import app


async def forward(scope, receive, send):
    if scope["type"] == "http":
        rewritten = {b"host": b"localhost:8000", b"origin": b"http://localhost:8000"}
        headers = [(name, rewritten.get(name, value)) for name, value in scope["headers"]]
        scope = dict(scope, headers=headers)
    await app(scope, receive, send)
