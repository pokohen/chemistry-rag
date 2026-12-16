"""Closes the whole site behind the admin login once the day's budget is spent.

The lock follows the question log, so it needs no state of its own: it holds across
restarts and opens again when the Korean day (and with it the budget) starts over.
"""
import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
from collections.abc import Callable

LOG = logging.getLogger("rag.lock")
LOGIN_HASH_ENV = "ADMIN_LOGIN_SHA256"  # sha256 of "id:password", in hex
OPEN_PATHS = {"/api/health"}  # the deploy check must work on a locked site
MESSAGE = "오늘 사용 한도에 도달해 사이트를 잠갔어요. 관리자 로그인이 필요해요. 내일 자동으로 다시 열려요."
PAGE = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>잠김</title>
<body style="font-family:system-ui,sans-serif;max-width:32rem;margin:20vh auto;padding:0 20px;line-height:1.6">
<h1 style="font-size:1.4rem">사이트가 잠겨 있어요</h1><p>{MESSAGE}</p></body></html>"""


def valid_hash(value: str | None) -> str | None:
    """The configured login hash, or None when unset. A malformed one is an error, not "no lock"."""
    value = (value or "").strip().lower()
    if value and not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError(f"{LOGIN_HASH_ENV} must be a sha256 hex digest")
    return value or None


def is_admin(authorization: bytes, login_hash: str) -> bool:
    scheme, _, encoded = authorization.partition(b" ")
    if scheme.lower() != b"basic":
        return False
    try:
        login = base64.b64decode(encoded.strip(), validate=True)
    except (binascii.Error, ValueError):
        return False
    return hmac.compare_digest(hashlib.sha256(login).hexdigest(), login_hash)


class BudgetLock:
    """ASGI middleware. Sets ``scope["state"]["admin"]``; without a login hash it never locks."""

    def __init__(self, app, login_hash: str | None, spent_out: Callable[[], bool]):
        self.app, self.login_hash, self.spent_out = app, login_hash, spent_out

    async def locked(self) -> bool:
        try:
            return await asyncio.to_thread(self.spent_out)
        except Exception:  # unknown spending: stay closed, the admin can still get in
            LOG.exception("Could not read the day's cost")
            return True

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not self.login_hash:
            return await self.app(scope, receive, send)
        authorization = dict(scope["headers"]).get(b"authorization", b"")
        admin = is_admin(authorization, self.login_hash)
        scope.setdefault("state", {})["admin"] = admin
        if admin or scope["path"] in OPEN_PATHS or not await self.locked():
            return await self.app(scope, receive, send)
        api = scope["path"].startswith("/api/")
        body = (json.dumps({"detail": MESSAGE}, ensure_ascii=False) if api else PAGE).encode()
        await send({"type": "http.response.start", "status": 401, "headers": [
            (b"www-authenticate", b'Basic realm="admin", charset="UTF-8"'),
            (b"content-type", b"application/json" if api else b"text/html; charset=utf-8"),
            (b"content-length", str(len(body)).encode()), (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": b"" if scope["method"] == "HEAD" else body})
