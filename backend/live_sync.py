"""Live refresh: every successful change (POST / PUT / PATCH / DELETE under /api) bumps a counter for its area
("projects", "inventory", "amc", …). Screens poll GET /api/sync/version every few seconds — and when the app comes
back to the front — and reload only the areas that changed, so what one person saves shows up for everyone
without pressing refresh.

The counters live in MongoDB (`sync_state`), so it works with several server processes."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Request

import money

# Calls that don't change shared data (or that only the caller sees).
SKIP = {"auth", "sync", "upload", "files", "calculate", "notifications", "investor", "permissions"}
# Areas that move together on screen.
ALIAS = {
    "material-kits": "inventory", "kit-categories": "inventory", "inventory-approvals": "inventory",
    "site-visits": "projects", "deletion-requests": "projects", "adhoc-lines": "projects", "project-payments": "projects",
    "purchase-orders": "purchases", "purchase-inbound": "purchases", "grn": "purchases",
    "approvals": "approvals",
    "purchase-requests": "purchases", "procurement": "purchases", "subsidy": "projects", "material-usage": "projects", "project-costs": "projects", "odoo-match": "odoo",
}
# What else a change in one area shows up in. "money" is every screen with balances, dues or sales figures on it.
LINKED = {
    "accounts": ("money", "credits", "sales", "projects", "amc"), "credits": ("money", "sales", "projects"), "payments": ("money", "projects"), "sales": ("money", "inventory", "credits", "material-quotes", "crm", "approvals"),
    "projects": ("money", "approvals"), "purchases": ("money", "inventory", "approvals"), "deliveries": ("inventory", "approvals"), "returns": ("money", "inventory", "approvals", "serials"), "serials": ("returns", "inventory"), "material-reconciliation": ("inventory", "projects"),
    "hard-delete": ("money", "inventory", "sales", "purchases", "deliveries"), "approvals": ("money", "projects", "sales", "purchases", "inventory", "deliveries", "returns"),
    "action-requests": ("approvals", "money", "sales", "inventory", "deliveries", "returns"), "inbound-action-requests": ("approvals", "money", "purchases", "inventory"), "agent-approvals": ("approvals",),
    "material-quotes": ("money", "sales", "inventory", "crm"), "ecommerce": ("money", "inventory"), "amc": ("money",), "assets": ("money",), "partners": ("money",), "payroll": ("money",), "loans": ("money",), "investors": ("money",),
    "odoo": ("money", "projects", "inventory", "purchases", "sales", "material-quotes", "crm", "vendors"), "data-check": ("money", "projects", "inventory", "purchases", "sales"), "public": ("crm",), "website": ("crm",), "whatsapp": ("crm",),
}
SKIP_PATHS = ("/api/amc/quotes/preview",)


def topic_for(method: str, path: str) -> Optional[str]:
    """Pure: which area a request changes, or None."""
    if method not in ("POST", "PUT", "PATCH", "DELETE") or not path.startswith("/api/") or path.startswith(SKIP_PATHS):
        return None
    if path.startswith("/api/public/whatsapp/"):          # a message somebody just wrote
        return "whatsapp"
    seg = path[5:].split("/", 1)[0].strip().lower()
    if not seg or seg in SKIP:
        return None
    return ALIAS.get(seg, seg)


def areas(topic: Optional[str]) -> Tuple[str, ...]:
    """The area itself and the ones linked to it."""
    return (topic, *LINKED.get(topic, ())) if topic else ()


class LiveSyncMiddleware:
    """Pure ASGI middleware (no BaseHTTPMiddleware) — looks at the response status and bumps the area's counter."""

    def __init__(self, app, db_getter):
        self.app = app
        self._db = db_getter

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        money.one_request.set({} if scope.get("method") == "GET" else None)
        topic = topic_for(scope.get("method", ""), scope.get("path", ""))
        if not topic:
            return await self.app(scope, receive, send)
        status = {"code": 500}

        async def watch(message):
            if message["type"] == "http.response.start":
                status["code"] = message.get("status", 500)
            await send(message)

        await self.app(scope, receive, watch)
        if status["code"] < 400:
            try:
                state, at = self._db().sync_state, datetime.now(timezone.utc).isoformat()
                await asyncio.gather(*(state.update_one({"_id": t}, {"$inc": {"v": 1}, "$set": {"at": at}}, upsert=True) for t in areas(topic)))
            except Exception:  # never let the refresh signal break a save
                pass


def create_router(db, get_current_user):
    router = APIRouter()

    @router.get("/sync/version")
    async def version(request: Request):
        """{area: {v, at}} — cheap enough to poll; screens compare `v` with what they loaded."""
        await get_current_user(request)
        topics: Dict[str, Any] = {d["_id"]: {"v": d.get("v", 0), "at": d.get("at")} async for d in db.sync_state.find({})}
        return {"topics": topics, "now": datetime.now(timezone.utc).isoformat()}

    return router
