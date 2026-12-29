"""The activity log: who did what, when, and what was changed."""
import re
from datetime import timedelta
from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

import activity
from core import db, get_current_user, role_ok
from dates import to_day
from notify import morning_of

router = APIRouter()


async def _reader(request: Request) -> Dict[str, Any]:
    user = await get_current_user(request)
    if not role_ok(request, user, "admin", "manager"):
        raise HTTPException(status_code=403, detail="Your role can't open the activity log")
    return user


def _allowed(user: Dict[str, Any]) -> Dict[str, Any]:
    """Pay, logins and settings are for admins; a manager reads what happened on the projects."""
    return {} if user["role"] == "admin" else {"entity_type": {"$in": list(activity.AREAS["projects"][1])}}


@router.get("/audit-logs/options")
async def log_options(request: Request):
    user = await _reader(request)
    areas = [{"key": k, "label": v[0]} for k, v in activity.AREAS.items()] + [{"key": "other", "label": "Other"}]
    people = [{"id": str(u["_id"]), "name": u.get("name")} async for u in db.users.find({}, {"name": 1}).sort("name", 1)]
    return {"areas": areas if user["role"] == "admin" else areas[:1], "people": people}


@router.get("/audit-logs")
async def get_audit_logs(request: Request, entity_type: Optional[str] = None, action_type: Optional[str] = None, user_id: Optional[str] = None, area: Optional[str] = None,
                         search: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None, before: Optional[str] = None, entity_id: Optional[str] = None, limit: int = 100):
    """Newest first. `before` (the last line's time) gives the page after it."""
    user = await _reader(request)
    parts = [_allowed(user)]
    if entity_type:
        parts.append({"entity_type": entity_type})
    if area:
        parts.append({"entity_type": {"$nin": list(activity.AREA_OF)}} if area == "other" else {"entity_type": {"$in": list(activity.AREAS[area][1])}} if area in activity.AREAS else {})
    for k, v in (("action_type", action_type), ("user_id", user_id), ("entity_id", entity_id)):
        if v:
            parts.append({k: v})
    if start and to_day(start):
        parts.append({"timestamp": {"$gte": morning_of(to_day(start), 0)}})
    if end and to_day(end):
        parts.append({"timestamp": {"$lt": morning_of(to_day(end) + timedelta(days=1), 0)}})
    if before:
        parts.append({"timestamp": {"$lt": before}})
    if search and search.strip():
        rx = {"$regex": re.escape(search.strip()), "$options": "i"}
        parts.append({"$or": [{k: rx} for k in ("user_name", "details", "new_data", "old_data", "entity_id")]})
    parts = [p for p in parts if p]
    n = max(1, min(limit, 2000))
    return [activity.line(x) async for x in db.audit_logs.find({"$and": parts} if parts else {}).sort("timestamp", -1).limit(n)]


@router.get("/audit-logs/entry/{log_id}")
async def get_log_entry(log_id: str, request: Request):
    """One line with what was changed, field by field."""
    user = await _reader(request)
    x = await db.audit_logs.find_one({"$and": [{"_id": ObjectId(log_id)}, _allowed(user)]})
    if not x:
        raise HTTPException(status_code=404, detail="This line isn't in the log any more")
    return {**activity.line(x), "changes": activity.changes(x)}
