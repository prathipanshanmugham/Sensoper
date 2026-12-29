"""What happens around every request: secure cookies, finite numbers only, live refresh, the AI connector log, CORS."""

import json
import math
import os
import re
from typing import List, Optional

from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

import agents as _agents
from live_sync import LiveSyncMiddleware
from core import db, logger


# Auth cookies get the Secure flag whenever the request came in over HTTPS (directly, or via nginx's
# X-Forwarded-Proto), so they are never sent over plain HTTP. COOKIE_SECURE=true forces it, =false disables it.
_COOKIE_SECURE_MODE = os.environ.get("COOKIE_SECURE", "auto").strip().lower()


def _request_is_https(scope) -> bool:
    if scope.get("scheme") == "https":
        return True
    for k, v in scope.get("headers") or []:
        if k == b"x-forwarded-proto":
            return v.decode("latin-1").split(",")[0].strip().lower() == "https"
    return False


class SecureCookieMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or _COOKIE_SECURE_MODE in ("false", "0", "no") or (
                _COOKIE_SECURE_MODE == "auto" and not _request_is_https(scope)):
            return await self.app(scope, receive, send)

        async def send_secure(message):
            if message["type"] == "http.response.start":
                message["headers"] = [
                    (k, v + b"; Secure") if k.lower() == b"set-cookie" and b"secure" not in v.lower() else (k, v)
                    for k, v in message.get("headers", [])
                ]
            await send(message)

        return await self.app(scope, receive, send_secure)


class _NonFinite(ValueError):
    pass


def _no_constant(name):
    raise _NonFinite(name)


def _finite_float(text):
    v = float(text)
    if not math.isfinite(v):
        raise _NonFinite(text)
    return v


class RejectNonFiniteJSONMiddleware:
    """NaN, Infinity and numbers like 1e400 aren't valid JSON, but Python's parser turns them into nan / inf. They then
    slipped past every "> 0" check, were stored in money fields, and any answer that echoed them failed to encode
    (a 500). JSON bodies carrying them are refused with a 400 before any route sees them."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH", "DELETE"):
            return await self.app(scope, receive, send)
        ctype = dict(scope.get("headers") or []).get(b"content-type", b"")
        if b"json" not in ctype.lower():
            return await self.app(scope, receive, send)
        chunks, more, last = [], True, None
        while more:
            last = await receive()
            if last.get("type") != "http.request":
                break
            chunks.append(last.get("body", b""))
            more = last.get("more_body", False)
        body = b"".join(chunks)
        if re.search(rb"NaN|Infinity|[0-9][eE]\+?[0-9]{3}", body):
            try:
                json.loads(body, parse_constant=_no_constant, parse_float=_finite_float)
            except _NonFinite:
                resp = JSONResponse(status_code=400, content={"detail": "Numbers must be plain finite values. NaN, Infinity and out-of-range numbers aren't accepted."})
                return await resp(scope, receive, send)
            except ValueError:
                pass   # malformed JSON: the route answers that itself
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                if last is not None and last.get("type") != "http.request":
                    return last
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)


def cors_origins(raw: Optional[str]) -> List[str]:
    """The browser origins allowed to call the API with the sign-in cookie. The ERP and the website reach the API on
    their own address through nginx (same-origin) and AI connectors call it from servers, so none are needed by
    default. Unset or "*" used to echo back ANY origin with credentials — any website a signed-in user visited could
    act as them. Now that means none; list specific https origins to allow them."""
    origins = [o.strip().rstrip("/") for o in (raw or "").split(",") if o.strip()]
    return [o for o in origins if o != "*"]


def install(app) -> None:
    """Added innermost first: cookies, then finite numbers, then live refresh, then the AI connector log, then CORS."""
    app.add_middleware(SecureCookieMiddleware)
    app.add_middleware(RejectNonFiniteJSONMiddleware)
    # Live refresh — every successful change bumps its area's counter; screens poll /api/sync/version (see live_sync.py)
    app.add_middleware(LiveSyncMiddleware, db_getter=lambda: db)
    app.add_middleware(_agents.AgentActivityMiddleware, db_getter=lambda: db)
    origins = cors_origins(os.environ.get("CORS_ORIGINS"))
    if "*" in (os.environ.get("CORS_ORIGINS") or ""):
        logger.warning("CORS_ORIGINS '*' is ignored: any-origin access with the sign-in cookie isn't allowed. List the exact origins.")
    if not origins:
        logger.info("CORS: no cross-origin browser access (same-origin only). To allow another site, set "
                    "CORS_ORIGINS=https://site.example.in (comma-separated, exact origins) in backend/.env.")
    app.add_middleware(CORSMiddleware, allow_credentials=True, allow_methods=["*"], allow_headers=["*"], allow_origins=origins)
