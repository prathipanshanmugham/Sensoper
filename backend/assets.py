"""What the company owns: vehicles, tools, test equipment and safety gear. Who has it, whether it works, what it is worth, and the
papers that run out (insurance, registration, fitness, pollution, calibration)."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from bson import ObjectId
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from pymongo import ReturnDocument

import notify
from dates import ist_day, now_iso, to_day, today_ist
from guard import not_twice, oid
from locations import location_scope_filter

ASSET_CATEGORIES = ["vehicle", "power_tool", "hand_tool", "test_equipment", "safety", "it", "furniture", "other"]
ASSET_STATUSES = ["available", "issued", "in_maintenance", "under_repair", "lost", "scrapped", "sold"]
GONE = ("lost", "scrapped", "sold")
CONDITIONS = ("new", "good", "fair", "poor", "damaged")
LABEL = {"available": "In store", "issued": "With someone", "in_maintenance": "Being serviced", "under_repair": "Under repair", "lost": "Lost", "scrapped": "Scrapped", "sold": "Sold"}
# where an asset can go from each state (handing out and taking back have their own actions)
MOVES = {"available": {"under_repair", "lost", "scrapped", "sold"}, "issued": {"lost"}, "in_maintenance": {"available", "lost", "scrapped", "sold"}, "under_repair": {"available", "lost", "scrapped", "sold"},
         "lost": {"available", "scrapped"}, "scrapped": {"available"}, "sold": {"available"}}
PAPERS = {"insurance_expiry": "Insurance", "registration_expiry": "Registration", "fitness_certificate_expiry": "Fitness certificate", "pollution_certificate_expiry": "Pollution certificate",
          "warranty_expiry": "Warranty", "next_calibration_date": "Calibration", "next_maintenance_date": "Service"}
TELL_BEFORE = (30, 7)          # days before a paper runs out that the bell rings


class AssetFields(BaseModel):
    category: str | None = None
    make: str | None = None
    model: str | None = None
    serial_number: str | None = None
    purchase_date: str | None = None
    purchase_cost: float | None = None
    supplier: str | None = None
    invoice_reference: str | None = None
    warranty_expiry: str | None = None
    useful_life_years: float | None = None
    condition: str | None = None
    location_id: str | None = None
    storage_location: str | None = None
    requires_calibration: bool | None = None
    calibration_interval_days: int | None = None
    last_calibration_date: str | None = None
    insurance_policy_number: str | None = None
    insurance_expiry: str | None = None
    registration_number: str | None = None
    registration_expiry: str | None = None
    fitness_certificate_expiry: str | None = None
    pollution_certificate_expiry: str | None = None
    maintenance_interval_days: int | None = None
    next_maintenance_date: str | None = None
    notes: str | None = None


class AssetCreate(AssetFields):
    name: str


class AssetUpdate(AssetFields):
    name: str | None = None


class AssetIssue(BaseModel):
    assigned_to: str | None = None          # one of our people; left out for someone from outside
    assigned_to_name: str | None = None
    assigned_project_id: str | None = None
    expected_return_date: str | None = None
    condition_out: str = "good"
    notes: str | None = None


class AssetReturn(BaseModel):
    condition_in: str = "good"
    notes: str | None = None
    needs_repair: bool = False


class AssetStatus(BaseModel):
    status: str
    notes: str | None = None


class MaintenanceLog(BaseModel):
    type: str = "scheduled"  # scheduled | breakdown | calibration
    date: str
    performed_by: str | None = None
    vendor: str | None = None
    description: str | None = None
    cost: float = 0
    paid_by: str | None = None               # cash | upi | bank | card | cheque: also enter the cost under money paid out
    downtime_days: float = 0
    next_due: str | None = None
    is_calibration: bool = False


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _book_value(asset: dict[str, Any]) -> float:
    """Worth now: the price less an equal part for each year of use. Nothing once it is lost, scrapped or sold."""
    if asset.get("status") in GONE:
        return 0.0
    cost, life, bought = _f(asset.get("purchase_cost")), _f(asset.get("useful_life_years")) or 5, to_day(asset.get("purchase_date"))
    if not bought or life <= 0:
        return round(cost, 2)
    years = max((today_ist() - bought).days, 0) / 365.25
    return round(cost * max(0.0, 1 - years / life), 2)


def _next_date(last: Any, days: Any) -> str | None:
    d = to_day(last)
    return (d + timedelta(days=int(days))).isoformat() if d and _f(days) > 0 else None


def _serialize(a: dict[str, Any]) -> dict[str, Any]:
    a = {k: v for k, v in a.items() if k != "edit_history"} | {"id": str(a["_id"])}
    a.pop("_id")
    today = today_ist()
    due = to_day(a.get("expected_return_date")) if a.get("status") == "issued" else None
    a["current_book_value"], a["status_label"], a["next"] = _book_value(a), LABEL.get(a.get("status"), a.get("status")), sorted(MOVES.get(a.get("status") or "available", ()))
    a["late_back_days"] = (today - due).days if due and due < today else 0
    return a


def papers_due(a: dict[str, Any], days: int) -> list[dict[str, Any]]:
    """The papers of one asset that run out within `days` (or already have)."""
    if a.get("status") in GONE or a.get("active") is False:
        return []
    out, today = [], today_ist()
    for k, what in PAPERS.items():
        d = to_day(a.get(k))
        if d and (d - today).days <= days and k != "warranty_expiry" or d and k == "warranty_expiry" and 0 <= (d - today).days <= min(days, 30):
            out.append({"asset_id": str(a["_id"]), "asset_code": a.get("asset_code"), "name": a.get("name"), "field": k, "what": what, "expiry_date": d.isoformat(), "days_left": (d - today).days})
    return out


async def _next_sequence(db, key: str) -> int:
    return (await db.counters.find_one_and_update({"_id": key}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER))["seq"]


async def plan_paper_notes(db, a: dict[str, Any]) -> None:
    """The bell rings 30 and 7 days before a paper runs out. (Nobody was ever told; it only showed on the page.)"""
    from core import get_permissions
    aid = str(a["_id"])
    await notify.clear(db, "asset_paper", "asset", aid)
    if a.get("active") is False or a.get("status") in GONE:
        return
    people = None
    for k, what in PAPERS.items():
        d = to_day(a.get(k))
        for days in TELL_BEFORE:
            if not d or d - timedelta(days=days) < today_ist():
                continue
            people = people if people is not None else await notify.users_who_can(db, get_permissions, "module_assets", "create")
            await notify.plan(db, kind="asset_paper", source_type="asset", source_id=aid, user_ids=people, tag=f"{k}:{d.isoformat()}:{days}", title=f"{what} of {a.get('name')} {'is due' if k.startswith('next_') else 'runs out'} in {days} days",
                              message=f"{a.get('asset_code')}, on {d:%d %b %Y}", link=f"/dashboard/assets?asset={aid}", notify_at=notify.morning_of(d - timedelta(days=days)))


def create_router(db, get_current_user, require_role, create_audit_log, check_module_permission, put_object=None):
    router = APIRouter()

    async def _asset(asset_id: str) -> dict[str, Any]:          # (another branch's asset is refused before we get here: core._branch_gate)
        a = await db.assets.find_one({"_id": oid(asset_id, "Asset")})
        if not a:
            raise HTTPException(status_code=404, detail="Asset not found")
        return a

    def _check(d: dict[str, Any]) -> dict[str, Any]:
        d = {k: (v.strip() or None if isinstance(v, str) else v) for k, v in d.items()}
        if "name" in d and not d["name"]:
            raise HTTPException(status_code=400, detail="Enter what it is")
        for k in ("purchase_date", "last_calibration_date", *PAPERS):
            if d.get(k) and not to_day(d[k]):
                raise HTTPException(status_code=400, detail=f"{PAPERS.get(k) or k.replace('_', ' ').capitalize()}: enter a real date")
            if d.get(k):
                d[k] = to_day(d[k]).isoformat()
        if d.get("purchase_date") and to_day(d["purchase_date"]) > today_ist():
            raise HTTPException(status_code=400, detail="The day it was bought can't be in the future")
        if d.get("purchase_cost") is not None and not 0 <= d["purchase_cost"] <= 1e10:
            raise HTTPException(status_code=400, detail="The price can't be below ₹0")
        for k in ("useful_life_years", "calibration_interval_days", "maintenance_interval_days"):
            if d.get(k) is not None and not 0 < d[k] <= 36500:
                raise HTTPException(status_code=400, detail=f"{k.replace('_', ' ').capitalize()} must be more than 0")
        if d.get("condition") and d["condition"] not in CONDITIONS:
            raise HTTPException(status_code=400, detail="Unknown condition")
        return d

    async def _story(a: dict[str, Any], action: str, user: dict[str, Any], **more: Any) -> None:
        await db.asset_movements.insert_one({"asset_id": str(a["_id"]), "action": action, "from_user": None, "to_user": None, "project_id": a.get("assigned_project_id"), "date": now_iso(), "condition_out": None, "condition_in": None,
                                             "notes": None, "recorded_by": user["name"], **more})

    @router.get("/assets")
    async def list_assets(request: Request, category: str | None = None, status: str | None = None, location_id: str | None = None, search: str | None = None):
        user = await get_current_user(request)
        both = [x for x in [location_scope_filter(user, location_id)] if x]          # a branch sees its own assets, and shared ones
        query: dict[str, Any] = {"active": {"$ne": False}, **{k: v for k, v in (("category", category), ("status", status)) if v and v.lower() != "all"}}
        if search and search.strip():
            like = {"$regex": re.escape(search.strip()), "$options": "i"}
            both.append({"$or": [{k: like} for k in ("name", "asset_code", "serial_number", "registration_number", "assigned_to_name", "make", "model")]})
        if both:
            query["$and"] = both
        return [_serialize(d) async for d in db.assets.find(query).sort("created_at", -1)]

    @router.get("/assets/filters")
    async def list_asset_filters(request: Request):
        """What the filters offer: the usual kinds plus any other that is really stored."""
        await get_current_user(request)
        active = {"active": {"$ne": False}}
        return {"categories": sorted(set(ASSET_CATEGORIES) | {c for c in await db.assets.distinct("category", active) if c}), "statuses": sorted(set(ASSET_STATUSES) | {s for s in await db.assets.distinct("status", active) if s})}

    @router.get("/assets/categories")
    async def list_asset_categories(request: Request):
        await get_current_user(request)
        return {"categories": sorted(set(ASSET_CATEGORIES) | {c for c in await db.assets.distinct("category", {"active": {"$ne": False}}) if c})}

    @router.post("/assets")
    async def create_asset(payload: AssetCreate, request: Request):
        user = await require_role("admin", "manager")(request)
        doc = _check(payload.model_dump())
        async with not_twice(db, f"asset:{doc['name']}:{doc.get('serial_number')}:{doc.get('purchase_cost')}", "This asset"):
            doc.update({"category": doc.get("category") or "other", "purchase_cost": doc.get("purchase_cost") or 0, "useful_life_years": doc.get("useful_life_years") or 5, "condition": doc.get("condition") or "good",
                        "requires_calibration": bool(doc.get("requires_calibration") or doc.get("calibration_interval_days")), "location_id": doc.get("location_id") or user.get("default_location_id"),
                        "asset_code": f"AST-{await _next_sequence(db, 'asset_code'):04d}", "status": "available", "active": True, "assigned_to": None, "assigned_to_name": None, "assigned_date": None,
                        "next_calibration_date": _next_date(doc.get("last_calibration_date") or doc.get("purchase_date"), doc.get("calibration_interval_days")),
                        "next_maintenance_date": doc.get("next_maintenance_date") or _next_date(doc.get("purchase_date") or today_ist(), doc.get("maintenance_interval_days")), "last_maintenance_date": None,
                        "photos": [], "documents": [], "created_by": user["name"], "created_at": now_iso(), "updated_at": now_iso()})
            doc["_id"] = (await db.assets.insert_one(doc)).inserted_id
        await plan_paper_notes(db, doc)
        await create_audit_log(user["id"], user["name"], "asset_created", "asset", str(doc["_id"]), None, {"name": doc["name"]})
        return _serialize(doc)

    @router.get("/assets/compliance")
    async def compliance_dashboard(request: Request, days: int = 90):
        """Papers that run out soon, or have already, soonest first."""
        user = await get_current_user(request)
        rows = [r async for a in db.assets.find({"active": {"$ne": False}, **location_scope_filter(user)}) for r in papers_due(a, days)]
        rows.sort(key=lambda x: x["expiry_date"])
        return {"count": len(rows), "items": rows}

    @router.get("/assets/{asset_id}")
    async def get_asset(asset_id: str, request: Request):
        await get_current_user(request)
        a = await _asset(asset_id)
        tidy = lambda rows: [{**{k: v for k, v in m.items() if k != "_id"}, "id": str(m["_id"])} for m in rows]  # noqa: E731
        fixes = await db.asset_maintenance.find({"asset_id": asset_id}).sort("date", -1).to_list(None)
        return {**_serialize(a), "movements": tidy(await db.asset_movements.find({"asset_id": asset_id}).sort("date", -1).to_list(None)), "maintenance": tidy(fixes), "spent_on_it": round(sum(_f(m.get("cost")) for m in fixes), 2),
                "papers": papers_due(a, 90)}

    @router.put("/assets/{asset_id}")
    async def update_asset(asset_id: str, payload: AssetUpdate, request: Request):
        """Correct what is written about it. Who has it and whether it works change with their own actions, so the story stays right."""
        user = await require_role("admin", "manager")(request)
        a, upd = await _asset(asset_id), _check(payload.model_dump(exclude_unset=True))
        if not upd:
            raise HTTPException(status_code=400, detail="Nothing to change. Use Hand out, Take back or Under repair for where it is.")
        whole = {**a, **upd}
        if {"last_calibration_date", "calibration_interval_days"} & set(upd):
            upd["next_calibration_date"] = _next_date(whole.get("last_calibration_date") or whole.get("purchase_date"), whole.get("calibration_interval_days"))
            upd["requires_calibration"] = bool(whole.get("calibration_interval_days"))
        before = {k: a.get(k) for k in upd}
        await db.assets.update_one({"_id": a["_id"]}, {"$set": {**upd, "updated_at": now_iso()}, "$push": {"edit_history": {"edited_by": user["name"], "edited_at": now_iso(), "before": before, "after": upd}}})
        await plan_paper_notes(db, {**whole, **upd})
        await create_audit_log(user["id"], user["name"], "asset_updated", "asset", asset_id, before, upd)
        return {"message": "Saved"}

    @router.delete("/assets/{asset_id}")
    async def delete_asset(asset_id: str, request: Request):
        """Take it off the list, for one that was entered by mistake. One that is lost, scrapped or sold is marked so instead, and stays in the reports."""
        user, a = await get_current_user(request), await _asset(asset_id)
        if a.get("status") == "issued":
            raise HTTPException(status_code=400, detail=f"{a.get('assigned_to_name') or 'Someone'} still has it. Take it back first.")
        if user.get("role") != "admin" and not await check_module_permission(user, "module_assets", "delete"):
            if not await db.action_requests.find_one({"resource_type": "asset", "resource_id": asset_id, "status": "pending"}):
                await db.action_requests.insert_one({"resource_type": "asset", "resource_id": asset_id, "action": "archive", "requested_by": user["id"], "requested_by_name": user["name"], "status": "pending", "requested_at": now_iso(),
                                                     "location_id": a.get("location_id"), "snapshot": {"name": a.get("name"), "asset_code": a.get("asset_code")}})
                await create_audit_log(user["id"], user["name"], "asset_archive_requested", "asset", asset_id)
            return {"status": "pending_approval", "message": "An admin has to agree. It is on the Approvals page."}
        await db.assets.update_one({"_id": a["_id"]}, {"$set": {"active": False, "removed_at": now_iso(), "removed_by": user["name"]}})
        await notify.clear(db, "asset_paper", "asset", asset_id)
        await create_audit_log(user["id"], user["name"], "asset_deleted", "asset", asset_id)
        return {"message": "Taken off the list"}

    async def _claim(a: dict[str, Any], was: tuple, upd: dict[str, Any], sorry: str) -> dict[str, Any]:
        """Changes it only while it is still where it was: two people can't hand out the same drill."""
        r = await db.assets.find_one_and_update({"_id": a["_id"], "status": {"$in": list(was)}, "active": {"$ne": False}}, {"$set": {**upd, "updated_at": now_iso()}}, return_document=ReturnDocument.AFTER)
        if not r:
            raise HTTPException(status_code=400, detail=sorry)
        return r

    NOBODY = {"assigned_to": None, "assigned_to_name": None, "assigned_project_id": None, "assigned_date": None, "expected_return_date": None}

    @router.post("/assets/{asset_id}/issue")
    async def issue_asset(asset_id: str, payload: AssetIssue, request: Request):
        """Hand it out. The person is one of ours (they get a note, and it shows when they leave) or a name from outside."""
        user, a = await get_current_user(request), await _asset(asset_id)
        uid, name = payload.assigned_to, (payload.assigned_to_name or "").strip()
        person = await db.users.find_one({"_id": ObjectId(uid), "active": {"$ne": False}}, {"name": 1}) if ObjectId.is_valid(str(uid or "")) else None
        name = (person or {}).get("name") or name or (uid or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Say who takes it")
        back = to_day(payload.expected_return_date) if payload.expected_return_date else None
        if payload.expected_return_date and (not back or back < today_ist()):
            raise HTTPException(status_code=400, detail="It should come back today or later")
        if payload.condition_out not in CONDITIONS:
            raise HTTPException(status_code=400, detail="Unknown condition")
        where = LABEL.get(a.get("status"), a.get("status"))
        await _claim(a, ("available",), {"status": "issued", "assigned_to": str(person["_id"]) if person else None, "assigned_to_name": name, "assigned_project_id": payload.assigned_project_id, "assigned_date": now_iso(),
                                         "expected_return_date": back.isoformat() if back else None, "condition": payload.condition_out},
                     f"{a.get('assigned_to_name')} has it now. Take it back first." if a.get("status") == "issued" else f"It can't be handed out: {where.lower()}")
        await _story(a, "issue", user, to_user=name, project_id=payload.assigned_project_id, condition_out=payload.condition_out, notes=payload.notes)
        if person and str(person["_id"]) != user["id"]:
            await notify.plan(db, kind="asset_issued", source_type="asset", source_id=asset_id, user_ids=[str(person["_id"])], tag=now_iso()[:19], title=f"{a.get('name')} is with you now",
                              message=f"{a.get('asset_code')}, given by {user['name']}" + (f". Bring it back by {back:%d %b}." if back else ""), link="/dashboard/assets?show=mine")
        return {"message": f"{a.get('name')} is with {name}"}

    @router.post("/assets/{asset_id}/return")
    async def return_asset(asset_id: str, payload: AssetReturn, request: Request):
        user, a = await get_current_user(request), await _asset(asset_id)
        if payload.condition_in not in CONDITIONS:
            raise HTTPException(status_code=400, detail="Unknown condition")
        to = "under_repair" if payload.needs_repair else "available"
        await _claim(a, ("issued",), {**NOBODY, "status": to, "condition": payload.condition_in}, "Nobody has it, so there is nothing to take back")
        await _story(a, "return", user, from_user=a.get("assigned_to_name"), condition_in=payload.condition_in, notes=payload.notes)
        return {"message": "Back in the store" if to == "available" else "Back, and marked for repair"}

    @router.post("/assets/{asset_id}/status")
    async def set_status(asset_id: str, payload: AssetStatus, request: Request):
        """Under repair, back from repair, lost, scrapped or sold. (None of these could be set, so a lost tool stayed on the books as available.)"""
        user, a = await require_role("admin", "manager")(request), await _asset(asset_id)
        was, to, why = a.get("status") or "available", payload.status, (payload.notes or "").strip()
        if to not in MOVES.get(was, set()):
            raise HTTPException(status_code=400, detail=f"It is “{LABEL.get(was, was)}”. " + ("Take it back first." if was == "issued" else f"It can't become “{LABEL.get(to, to)}”."))
        if to in GONE and not why:
            raise HTTPException(status_code=400, detail="Say what happened to it")
        upd: dict[str, Any] = {"status": to, **({"gone_on": today_ist().isoformat(), "gone_value": _book_value(a), "gone_why": why} if to in GONE else {"gone_on": None, "gone_value": None, "gone_why": None})}
        fresh = await _claim(a, (was,), {**upd, **(NOBODY if was == "issued" else {})}, "Someone else just changed it. Open it again.")
        await _story(a, to, user, from_user=a.get("assigned_to_name") if was == "issued" else None, notes=why or None)
        await plan_paper_notes(db, fresh)
        await create_audit_log(user["id"], user["name"], "asset_status", "asset", asset_id, {"status": was}, {"status": to, "notes": why})
        return {"message": f"Marked as {LABEL[to].lower()}"}

    @router.post("/assets/{asset_id}/maintenance")
    async def log_maintenance(asset_id: str, payload: MaintenanceLog, request: Request):
        """A service, a repair or a calibration. Its cost can go to Accounts at the same time, so it isn't typed twice (or forgotten)."""
        import money
        user, a = await get_current_user(request), await _asset(asset_id)
        d, due = to_day(payload.date), to_day(payload.next_due) if payload.next_due else None
        if not d or d > today_ist():
            raise HTTPException(status_code=400, detail="Pick the day it was done, today or earlier")
        if payload.next_due and (not due or due <= d):
            raise HTTPException(status_code=400, detail="The next one comes after this one")
        if not 0 <= payload.cost <= 1e9 or payload.downtime_days < 0:
            raise HTTPException(status_code=400, detail="The cost can't be below ₹0")
        cal = payload.is_calibration or payload.type == "calibration"
        doc = {**payload.model_dump(), "date": d.isoformat(), "next_due": due.isoformat() if due else None, "is_calibration": cal, "asset_id": asset_id, "recorded_by": user["name"], "created_at": now_iso()}
        async with not_twice(db, f"asset-service:{asset_id}:{doc['date']}:{doc['cost']}:{doc.get('description')}", "This service"):
            if payload.paid_by and payload.cost > 0:
                e = {"entry_type": "operational_expense", "entry_date": d.isoformat(), "amount": round(payload.cost, 2), "description": f"{a.get('name')} ({a.get('asset_code')}): {payload.description or 'service'}"[:500],
                     "paid_by": money.clean_mode(payload.paid_by), "location_id": a.get("location_id") or user.get("default_location_id"), "entered_by_id": user["id"], "entered_by": user["name"], "reference_id": asset_id, "created_at": now_iso()}
                doc["account_entry_id"] = str((await db.account_entries.insert_one(e)).inserted_id)
            await db.asset_maintenance.insert_one(doc)
        if cal:
            upd = {"last_calibration_date": max(d.isoformat(), a.get("last_calibration_date") or ""), "next_calibration_date": doc["next_due"] or _next_date(d, a.get("calibration_interval_days"))}
        else:          # leaving "next one" empty used to wipe the date that was planned
            upd = {"last_maintenance_date": max(d.isoformat(), a.get("last_maintenance_date") or ""), "next_maintenance_date": doc["next_due"] or _next_date(d, a.get("maintenance_interval_days")) or (a.get("next_maintenance_date") if (a.get("next_maintenance_date") or "") > d.isoformat() else None)}
        await db.assets.update_one({"_id": a["_id"]}, {"$set": {**upd, "updated_at": now_iso()}})
        await plan_paper_notes(db, {**a, **upd})
        return {"message": "Service noted" + (", and entered as money paid out" if doc.get("account_entry_id") else "")}

    # ── papers attached to an asset ──
    ALLOWED_DOC_TYPES = {"application/pdf", "image/png", "image/jpeg", "image/webp", "text/csv", "text/plain", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/vnd.ms-excel",
                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/msword"}
    MAX_DOC_BYTES = 25 * 1024 * 1024

    def _doc_out(d: dict[str, Any]) -> dict[str, Any]:
        return {"id": d["doc_id"], "filename": d["filename"], "content_type": d["content_type"], "size": d["size"], "doc_type": d.get("doc_type", "other"), "notes": d.get("notes", ""), "storage_path": d["storage_path"],
                "url": f"/api/files/{d['storage_path']}", "uploaded_by": d.get("uploaded_by_name"), "uploaded_at": d["uploaded_at"]}

    @router.get("/assets/{asset_id}/documents")
    async def list_asset_documents(asset_id: str, request: Request):
        await get_current_user(request)
        return [_doc_out(d) for d in (await _asset(asset_id)).get("documents") or []]

    @router.post("/assets/{asset_id}/documents")
    async def upload_asset_document(asset_id: str, request: Request, file: UploadFile = File(...), doc_type: str = Form("other"), notes: str = Form("")):
        user, a = await require_role("admin", "manager")(request), await _asset(asset_id)
        ctype = file.content_type or "application/octet-stream"
        if ctype not in ALLOWED_DOC_TYPES:
            raise HTTPException(status_code=400, detail="Only PDF, image, CSV, Excel or Word files are allowed")
        contents = await file.read()
        if not contents:
            raise HTTPException(status_code=400, detail="Empty file")
        if len(contents) > MAX_DOC_BYTES:
            raise HTTPException(status_code=400, detail="File size must be under 25MB")
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", file.filename or "document")
        doc_id = str(ObjectId())
        path = f"sensoper-solar/assets/{asset_id}/{doc_id}_{safe_name}"
        try:
            put_object(path, contents, ctype)
        except Exception as e:  # noqa: BLE001 — storage errors surface as a clean 502
            raise HTTPException(status_code=502, detail=f"Storage upload failed: {e}")
        doc = {"doc_id": doc_id, "filename": file.filename or safe_name, "content_type": ctype, "size": len(contents), "doc_type": doc_type or "other", "notes": notes or "", "storage_path": path,
               "uploaded_by": user["id"], "uploaded_by_name": user["name"], "uploaded_at": datetime.now(timezone.utc).isoformat()}
        await db.assets.update_one({"_id": a["_id"]}, {"$push": {"documents": doc}})
        await create_audit_log(user["id"], user["name"], "asset_document_uploaded", "asset", asset_id, new_data={"filename": doc["filename"], "doc_type": doc["doc_type"]})
        return _doc_out(doc)

    @router.delete("/assets/{asset_id}/documents/{doc_id}")
    async def delete_asset_document(asset_id: str, doc_id: str, request: Request):
        user, a = await require_role("admin", "manager")(request), await _asset(asset_id)
        doc = next((d for d in a.get("documents") or [] if d.get("doc_id") == doc_id), None)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        await db.assets.update_one({"_id": a["_id"]}, {"$pull": {"documents": {"doc_id": doc_id}}})
        await create_audit_log(user["id"], user["name"], "asset_document_deleted", "asset", asset_id, old_data=doc)
        return {"message": "Document removed"}

    @router.get("/assets/reports/{report_type}")
    async def asset_report(report_type: str, request: Request, location_id: str | None = None):
        user = await require_role("admin", "manager")(request)
        docs = await db.assets.find({"active": {"$ne": False}, **location_scope_filter(user, location_id)}).sort("asset_code", 1).to_list(None)
        assets, by_id = [_serialize(d) for d in docs], {str(d["_id"]): d for d in docs}
        ours = [a for a in assets if a["status"] not in GONE]
        name = lambda i: {"asset_code": by_id[i].get("asset_code"), "name": by_id[i].get("name")}  # noqa: E731
        if report_type == "register":
            rows = [{"asset_code": a["asset_code"], "name": a["name"], "category": a["category"], "status": a["status_label"], "with": a.get("assigned_to_name"), "book_value": a["current_book_value"], "purchase_cost": a.get("purchase_cost", 0)} for a in ours]
            return {"title": "Asset Register", "summary": {"total_assets": len(rows), "total_book_value": round(sum(r["book_value"] for r in rows), 2)}, "rows": rows}
        if report_type == "issue_log":
            rows = [{"date": ist_day(m["date"]), **name(m["asset_id"]), "action": {"issue": "Handed out", "return": "Taken back"}.get(m["action"]) or LABEL.get(m["action"], m["action"]), "to_user": m.get("to_user"), "from_user": m.get("from_user"), "notes": m.get("notes")}
                    async for m in db.asset_movements.find({"asset_id": {"$in": list(by_id)}}).sort("date", -1)]
            return {"title": "Issue / Return Log", "summary": {"total_movements": len(rows)}, "rows": rows}
        if report_type == "maintenance":
            rows = [{"date": str(m["date"])[:10], **name(m["asset_id"]), "type": m.get("type"), "description": m.get("description"), "cost": m.get("cost", 0), "vendor": m.get("vendor")} async for m in db.asset_maintenance.find({"asset_id": {"$in": list(by_id)}}).sort("date", -1)]
            return {"title": "Maintenance History", "summary": {"total_records": len(rows), "total_cost": round(sum(_f(r["cost"]) for r in rows), 2)}, "rows": rows}
        if report_type == "compliance":
            rows = sorted(({"asset_code": r["asset_code"], "name": r["name"], "field": r["what"], "expiry_date": r["expiry_date"], "days_left": r["days_left"]} for d in docs for r in papers_due(d, 90)), key=lambda r: r["expiry_date"])
            return {"title": "Compliance Status (next 90 days)", "summary": {"expiring_items": len(rows)}, "rows": rows}
        if report_type == "utilisation":
            out: dict[str, float] = defaultdict(float)
            since: dict[str, str] = {}
            async for m in db.asset_movements.find({"asset_id": {"$in": list(by_id)}}).sort("date", 1):
                if m["action"] == "issue":
                    since[m["asset_id"]] = m["date"]
                elif m["asset_id"] in since:
                    out[m["asset_id"]] += (to_day(ist_day(m["date"])) - to_day(ist_day(since.pop(m["asset_id"])))).days
            for i, start in since.items():          # still out: the days up to today count too
                out[i] += (today_ist() - to_day(ist_day(start))).days
            rows = [{"asset_code": a["asset_code"], "name": a["name"], "days_issued": int(out.get(a["id"], 0)), "status": a["status_label"]} for a in ours]
            return {"title": "Utilisation Report", "summary": {"total_assets": len(rows)}, "rows": rows}
        if report_type == "depreciation":
            rows = [{"asset_code": a["asset_code"], "name": a["name"], "purchase_date": a.get("purchase_date"), "purchase_cost": a.get("purchase_cost", 0), "useful_life_years": a.get("useful_life_years", 5), "current_book_value": a["current_book_value"]} for a in ours]
            return {"title": "Depreciation Schedule", "summary": {"total_purchase_cost": round(sum(_f(r["purchase_cost"]) for r in rows), 2), "total_book_value": round(sum(r["current_book_value"] for r in rows), 2)}, "rows": rows}
        if report_type == "writeoff":
            rows = [{"asset_code": a["asset_code"], "name": a["name"], "status": a["status_label"], "on": a.get("gone_on"), "why": a.get("gone_why"), "value_written_off": a.get("gone_value") or 0} for a in assets if a["status"] in GONE]
            return {"title": "Lost, scrapped and sold", "summary": {"count": len(rows), "total_value_written_off": round(sum(r["value_written_off"] for r in rows), 2)}, "rows": rows}
        raise HTTPException(status_code=404, detail=f"Unknown asset report type: {report_type}")

    return router
