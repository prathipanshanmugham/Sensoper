"""Small protections every "save" can use."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import HTTPException, Request
from pymongo.errors import DuplicateKeyError


@asynccontextmanager
async def not_twice(db, key: str, what: str = "This", seconds: int = 12, again: bool = False):
    """Refuses the same save again within a few seconds — a double click, or a phone that sent it twice. Wrap the writes in it:
    when they fail the key is let go, so a corrected retry goes through at once. `again`: they were asked (twice.py) and it is
    another one, so it isn't held against the first; two clicks on that answer still save one."""
    now = datetime.now(timezone.utc)
    key += ":again" if again else ""
    try:
        await db.recent_saves.find_one_and_update({"_id": key, "at": {"$lt": (now - timedelta(seconds=seconds)).isoformat()}}, {"$set": {"at": now.isoformat()}}, upsert=True)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail=f"{what} was saved a moment ago. It isn't entered twice. Reload the page to see it.")
    try:
        yield
    except BaseException:
        await db.recent_saves.delete_one({"_id": key})
        raise


def client_ip_of(forwarded_for: str, peer: str) -> str:
    """The caller's address: the last X-Forwarded-For entry (the one our web server added; whatever stands before it was sent by the
    caller and can be made up), else the connection's own address."""
    parts = [p.strip() for p in (forwarded_for or "").split(",") if p.strip()]
    return (parts[-1] if parts else (peer or ""))[:64]


def client_ip(request: Request) -> str:
    """Behind the web server every connection comes from the same place, so `request.client` alone can't tell two people apart."""
    return client_ip_of(request.headers.get("x-forwarded-for", ""), request.client.host if request.client else "")


def oid(value, what: str = "Record") -> ObjectId:
    """An id from the address or a form; one that can't be an id reads as not found (it used to be a server error)."""
    if not ObjectId.is_valid(str(value or "")):
        raise HTTPException(status_code=404, detail=f"{what} not found")
    return ObjectId(str(value))
