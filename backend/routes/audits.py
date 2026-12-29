"""The weekly audit: what was wrong on the walk-through, who fixes it and by when.

Opening the page doesn't start an audit any more: the first point does, or "nothing wrong this week"."""
from datetime import timedelta
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import notify
from audit_rules import is_done, late_points, open_points
from core import create_audit_log, db, get_current_user, require_module, require_role
from dates import now_iso, to_day, today_ist
from models import AuditCreate

router = APIRouter()

SEVERITY = ("low", "medium", "high")
DEFAULT_AUDIT_TEMPLATES = ["Safety: PPE / harness not used", "Housekeeping: site not clean", "Stock accuracy: count mismatch", "Documentation: checklist incomplete",
                           "Installation quality: loose fixing / cabling", "Tools: missing or damaged", "Vehicle: log / condition"]


class PointIn(BaseModel):
    description: str = Field(min_length=1, max_length=300)
    severity: str = "medium"
    owner_id: Optional[str] = None
    owner_name: str = ""
    fix_deadline: str = ""


def week_title(day=None) -> str:
    return f"Weekly Audit {(day or today_ist()).strftime('%G-W%V')}"


def _out(a: Dict[str, Any]) -> Dict[str, Any]:
    today = today_ist().isoformat()
    return {**{k: v for k, v in a.items() if k != "_id"}, "id": str(a["_id"]), "this_week": a.get("title") == week_title(), "done": is_done(a), "open": len(open_points(a)), "late": len(late_points(a, today))}


async def _find(audit_id: str) -> Dict[str, Any]:
    a = await db.audits.find_one({"_id": ObjectId(audit_id)})
    if not a:
        raise HTTPException(status_code=404, detail="Audit not found")
    return a


async def _this_week(user: Dict[str, Any]) -> Dict[str, Any]:
    """This week's audit, started now if nobody has yet."""
    title, today = week_title(), today_ist()
    await db.audits.update_one({"title": title}, {"$setOnInsert": {
        "title": title, "project_id": "", "auditor_name": user["name"], "deadline": (today + timedelta(days=7)).isoformat(), "checklist": [], "notes": "",
        "issues": [], "status": "open", "created_by": user["id"], "created_by_name": user["name"], "created_at": now_iso()}}, upsert=True)
    return await db.audits.find_one({"title": title})


async def _add(audit: Dict[str, Any], p: PointIn, user: Dict[str, Any]) -> Dict[str, Any]:
    text = p.description.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Write what is wrong")
    if p.severity not in SEVERITY:
        raise HTTPException(status_code=400, detail="Choose low, medium or high")
    by = to_day(p.fix_deadline) if p.fix_deadline else today_ist() + timedelta(days=7)
    if not by:
        raise HTTPException(status_code=400, detail="Give the date it has to be fixed by")
    owner = await db.users.find_one({"_id": ObjectId(p.owner_id), "active": {"$ne": False}}, {"name": 1}) if p.owner_id and ObjectId.is_valid(p.owner_id) else None
    if p.owner_id and not owner:
        raise HTTPException(status_code=400, detail="The person chosen isn't working here any more")
    point = {"id": str(ObjectId()), "description": text, "severity": p.severity, "owner_id": str(owner["_id"]) if owner else None, "owner_name": owner["name"] if owner else (p.owner_name.strip() or user["name"]),
             "fix_deadline": by.isoformat(), "status": "open", "created_at": now_iso(), "created_by": user["name"]}
    await db.audits.update_one({"_id": audit["_id"]}, {"$push": {"issues": point}, "$set": {"status": "open", "updated_at": now_iso()}})
    if owner and str(owner["_id"]) != user["id"]:
        await notify.plan(db, kind="audit_point", source_type="audit_point", source_id=point["id"], user_ids=[str(owner["_id"])], tag="given",
                          title=f"To fix by {by.strftime('%d %b')}: {text}", message=f"{user['name']} noted this in the weekly audit. Tell them when it is done.", link="/dashboard/audits")
        if by > today_ist():
            await notify.plan(db, kind="audit_point", source_type="audit_point", source_id=point["id"], user_ids=[str(owner["_id"])], tag="due",
                              title=f"To fix today: {text}", message=f"Noted by {user['name']} in the weekly audit.", link="/dashboard/audits", notify_at=notify.morning_of(by))
    return point


# ================== WEEKLY AUDITS ==================
@router.post("/audits")
async def create_audit(audit: AuditCreate, request: Request):
    user = await require_module(request, "module_audits", "create")
    if not (audit.title or "").strip():
        raise HTTPException(status_code=400, detail="Give the audit a name")
    doc = {"title": audit.title.strip(), "project_id": audit.project_id, "auditor_name": audit.auditor_name or user["name"], "deadline": audit.deadline, "checklist": audit.checklist,
           "notes": audit.notes, "issues": [], "status": "open", "created_by": user["id"], "created_by_name": user["name"], "created_at": now_iso()}
    result = await db.audits.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Audit created"}


@router.get("/audits")
async def list_audits(request: Request, status: str = None):
    await get_current_user(request)
    rows = [_out(a) async for a in db.audits.find({}).sort("created_at", -1).limit(500)]
    return [a for a in rows if not status or status == "all" or (a["done"] if status in ("completed", "closed", "resolved") else not a["done"])]


@router.put("/audits/{audit_id}")
async def update_audit(audit_id: str, request: Request):
    body = await request.json()
    await require_module(request, "module_audits", "edit")
    a = await _find(audit_id)
    update = {k: body[k] for k in ("checklist", "notes") if k in body}
    if "status" in body:
        if body["status"] not in ("open", "completed"):
            raise HTTPException(status_code=400, detail="An audit is open or completed")
        if body["status"] == "completed" and open_points(a):
            raise HTTPException(status_code=400, detail=f"{len(open_points(a))} points aren't fixed yet")
        update["status"] = body["status"]
    await db.audits.update_one({"_id": a["_id"]}, {"$set": {**update, "updated_at": now_iso()}})
    return {"message": "Audit updated"}


@router.post("/audits/points")
async def add_point(body: PointIn, request: Request):
    """A point on this week's audit; the first one starts it."""
    user = await require_module(request, "module_audits", "create")
    a = await _this_week(user)
    point = await _add(a, body, user)
    return {**_out(await db.audits.find_one({"_id": a["_id"]})), "point": point}


@router.put("/audits/{audit_id}/issue")
async def add_audit_issue(audit_id: str, body: PointIn, request: Request):
    user = await require_module(request, "module_audits", "edit")
    return {"message": "Point added", "point": await _add(await _find(audit_id), body, user)}


@router.post("/audits/this-week")
async def get_or_create_week_audit(request: Request):
    return _out(await _this_week(await require_module(request, "module_audits", "create")))


@router.post("/audits/this-week/nothing-wrong")
async def nothing_wrong(request: Request):
    """The walk-through was done and there was nothing to note: the audit counts as done."""
    user = await require_module(request, "module_audits", "create")
    a = await _this_week(user)
    if a.get("issues"):
        raise HTTPException(status_code=400, detail="This week's audit already has points. It is done when they are fixed.")
    await db.audits.update_one({"_id": a["_id"]}, {"$set": {"status": "completed", "auditor_name": user["name"], "completed_at": now_iso(), "completed_by": user["name"]}})
    await create_audit_log(user["id"], user["name"], "complete", "audit", str(a["_id"]), None, {"title": a["title"], "points": 0})
    return _out(await db.audits.find_one({"_id": a["_id"]}))


@router.put("/audits/{audit_id}/issue/{idx}/status")
async def set_audit_issue_status(audit_id: str, idx: int, request: Request):
    body = await request.json()
    user = await require_module(request, "module_audits", "edit")
    status = body.get("status", "resolved")
    if status not in ("open", "resolved"):
        raise HTTPException(status_code=400, detail="A point is open or fixed")
    a = await _find(audit_id)
    if idx < 0 or idx >= len(a.get("issues") or []):
        raise HTTPException(status_code=404, detail="Point not found")
    fixed = status == "resolved"
    await db.audits.update_one({"_id": a["_id"]}, {"$set": {f"issues.{idx}.status": status, f"issues.{idx}.resolved_at": now_iso() if fixed else None, f"issues.{idx}.resolved_by": user["name"] if fixed else None}})
    a = await _find(audit_id)
    done = is_done(a)
    await db.audits.update_one({"_id": a["_id"]}, {"$set": {"status": "completed" if done else "open", "completed_at": now_iso() if done else None}})
    if fixed and a["issues"][idx].get("id"):
        await notify.clear(db, "audit_point", "audit_point", a["issues"][idx]["id"])
    return {"message": "Saved", "status": status, "done": done}


@router.get("/audit-templates")
async def get_audit_templates(request: Request):
    await get_current_user(request)
    doc = await db.settings.find_one({"type": "audit_templates"})
    return {"templates": doc["templates"] if doc else DEFAULT_AUDIT_TEMPLATES}


@router.put("/audit-templates")
async def put_audit_templates(request: Request):
    body = await request.json()
    await require_role("admin", "manager")(request)
    templates: List[str] = list(dict.fromkeys(str(t).strip()[:120] for t in body.get("templates", []) if str(t).strip()))[:40]
    await db.settings.update_one({"type": "audit_templates"}, {"$set": {"templates": templates, "type": "audit_templates"}}, upsert=True)
    return {"templates": templates}
