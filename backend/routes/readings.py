"""Generation readings: the units a finished plant makes each month, next to what it should make."""

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from core import create_audit_log, db, get_current_user, project_in_scope, role_ok
from dates import month_start, to_day, today_ist
from guard import oid
from locations import location_allowed, location_scope_filter
from project_numbers import annual_units, project_kw

router = APIRouter()


LOW = 75          # % of the expected units: below this someone should look at the plant


class ReadingCreate(BaseModel):
    project_id: Optional[str] = None          # one of our own projects: its name, customer and expected units come from there
    site_name: str = Field(default="", max_length=120)
    site_ref: Optional[str] = ""
    site_address: Optional[str] = ""
    device_id: Optional[str] = ""
    device_type: Optional[str] = ""
    device_serial: Optional[str] = ""
    customer_name: Optional[str] = ""
    customer_phone: Optional[str] = ""
    customer_account: Optional[str] = ""
    start_date: str  # YYYY-MM-DD
    days: int = Field(default=365, ge=1, le=3660)
    status: str = "active"  # active | completed
    estimated_monthly_kwh: float = Field(default=0, ge=0, le=1e8)
    notes: Optional[str] = ""


class ReadingUpdate(BaseModel):
    site_name: Optional[str] = Field(default=None, max_length=120)
    site_ref: Optional[str] = None
    site_address: Optional[str] = None
    device_id: Optional[str] = None
    device_type: Optional[str] = None
    device_serial: Optional[str] = None
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_account: Optional[str] = None
    start_date: Optional[str] = None
    days: Optional[int] = Field(default=None, ge=1, le=3660)
    status: Optional[str] = None
    estimated_monthly_kwh: Optional[float] = Field(default=None, ge=0, le=1e8)
    notes: Optional[str] = None


class GenerationLogCreate(BaseModel):
    date: str  # YYYY-MM
    kwh: float


READING_STATUSES = {"active", "completed"}


def _compute_end_date(start_date_str: str, days: int) -> str:
    d = to_day(start_date_str)
    return (d + timedelta(days=int(days or 0))).isoformat() if d else ""


def state_of(d: Dict[str, Any], today: Optional[str] = None) -> str:
    """active, completed, or overdue: the time agreed for watching it is over and nobody closed it. "overdue" is worked out, never
    kept (saving an overdue site used to store it, and it stayed overdue even after more time was given)."""
    if d.get("status") == "completed":
        return "completed"
    end = _compute_end_date(d.get("start_date", ""), d.get("days", 0))
    return "overdue" if end and end < (today or today_ist().isoformat()) else "active"


def _serialise_reading(d: dict) -> dict:
    today, expect = today_ist(), float(d.get("estimated_monthly_kwh") or 0)
    logs = [{**g, "percent": round(float(g.get("kwh") or 0) / expect * 100) if expect else None} for g in sorted(d.get("generation_logs") or [], key=lambda g: str(g.get("date")))]
    status, last = state_of(d, today.isoformat()), logs[-1] if logs else None
    before = (month_start(today) - timedelta(days=1)).isoformat()[:7]          # the last full month
    missing = before if status != "completed" and str(d.get("start_date") or "9999")[:7] <= before and not any(str(g.get("date"))[:7] == before for g in logs) else None
    return {"id": str(d["_id"]), "project_id": d.get("project_id"), "location_id": d.get("location_id"),
            **{k: d.get(k) or "" for k in ("site_name", "site_ref", "site_address", "device_id", "device_type", "device_serial", "customer_name", "customer_phone", "customer_account", "start_date", "notes", "created_by")},
            "days": d.get("days", 0), "end_date": _compute_end_date(d.get("start_date", ""), d.get("days", 0)), "status": status, "system_kw": d.get("system_kw"),
            "estimated_monthly_kwh": expect, "generation_logs": logs, "total_actual_kwh": round(sum(float(g.get("kwh") or 0) for g in logs), 1),
            "last": last, "missing_month": missing, "low": bool(last and last["percent"] is not None and last["percent"] < LOW),
            "created_at": d.get("created_at"), "updated_at": d.get("updated_at")}


async def _mine(request: Request, reading_id: str) -> tuple:
    user = await get_current_user(request)
    d = await db.readings.find_one({"_id": oid(reading_id, "Reading")})
    if not d or not location_allowed(user, d.get("location_id")):
        raise HTTPException(status_code=404, detail="Reading not found")
    return user, d


@router.get("/readings")
async def list_readings(request: Request, status: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None, project_id: Optional[str] = None):
    user = await get_current_user(request)
    q: Dict[str, Any] = location_scope_filter(user)
    if project_id:
        q["project_id"] = project_id
    if date_from or date_to:
        q["start_date"] = {**({"$gte": date_from} if date_from else {}), **({"$lte": date_to} if date_to else {})}
    rows = [_serialise_reading(d) for d in await db.readings.find(q).sort("start_date", -1).to_list(2000)]
    return [r for r in rows if status in (None, "", "all") or r["status"] == status]


@router.get("/readings/summary")
async def readings_summary(request: Request):
    rows = [_serialise_reading(d) for d in await db.readings.find(location_scope_filter(await get_current_user(request))).to_list(5000)]
    return {"total": len(rows), **{k: sum(1 for r in rows if r["status"] == k) for k in ("active", "completed", "overdue")},
            "missing": sum(1 for r in rows if r["missing_month"]), "low": sum(1 for r in rows if r["low"] and r["status"] != "completed")}


@router.post("/readings")
async def create_reading(reading: ReadingCreate, request: Request):
    user = await get_current_user(request)
    if reading.status not in READING_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status")
    if to_day(reading.start_date) is None:
        raise HTTPException(status_code=400, detail="Enter the day it starts")
    doc = reading.model_dump()
    doc["location_id"] = user.get("default_location_id")
    if reading.project_id:
        p = await project_in_scope(user, reading.project_id)
        if await db.readings.find_one({"project_id": reading.project_id, "status": {"$ne": "completed"}}, {"_id": 1}):
            raise HTTPException(status_code=400, detail="This plant is being watched already")
        c = p.get("customer") or {}
        doc.update(site_name=doc["site_name"].strip() or c.get("name") or "", site_ref=p.get("reference_number") or "", customer_name=c.get("name") or "", customer_phone=c.get("phone") or "", system_kw=project_kw(p) or None,
                   site_address=doc["site_address"] or ", ".join(x for x in ((p.get("location") or {}).get("address"), (p.get("location") or {}).get("city")) if x), location_id=p.get("location_id"),
                   estimated_monthly_kwh=doc["estimated_monthly_kwh"] or round(annual_units(p) / 12))
    if not doc["site_name"].strip():
        raise HTTPException(status_code=400, detail="Enter the name of the site")
    now = datetime.now(timezone.utc).isoformat()
    doc.update(created_by=user.get("name", ""), created_by_id=user["id"], created_at=now, updated_at=now)
    result = await db.readings.insert_one(doc)
    await create_audit_log(user["id"], user.get("name", ""), "create", "reading", str(result.inserted_id), None, {k: v for k, v in doc.items() if k != "_id"})
    return _serialise_reading(await db.readings.find_one({"_id": result.inserted_id}))


@router.put("/readings/{reading_id}")
async def update_reading(reading_id: str, updates: ReadingUpdate, request: Request):
    user, existing = await _mine(request, reading_id)
    new = {k: v for k, v in updates.model_dump(exclude_unset=True).items() if v is not None and existing.get(k) != v}
    if new.get("status") == "overdue":          # an old screen sends back what it was shown
        new.pop("status")
    if "status" in new and new["status"] not in READING_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status")
    if "start_date" in new and to_day(new["start_date"]) is None:
        raise HTTPException(status_code=400, detail="Enter the day it starts")
    if "site_name" in new and not new["site_name"].strip():
        raise HTTPException(status_code=400, detail="Enter the name of the site")
    if new:
        new["updated_at"] = datetime.now(timezone.utc).isoformat()
        await db.readings.update_one({"_id": existing["_id"]}, {"$set": new})
        await create_audit_log(user["id"], user.get("name", ""), "update", "reading", reading_id, {k: existing.get(k) for k in new}, new)
    return _serialise_reading(await db.readings.find_one({"_id": existing["_id"]}))


@router.delete("/readings/{reading_id}")
async def delete_reading(reading_id: str, request: Request):
    user, existing = await _mine(request, reading_id)
    if not role_ok(request, user, "admin", "manager"):
        raise HTTPException(status_code=403, detail="Only admin/manager can delete readings")
    await db.readings.delete_one({"_id": existing["_id"]})
    await create_audit_log(user["id"], user.get("name", ""), "delete", "reading", reading_id, {k: v for k, v in existing.items() if k != "_id"}, None)
    return {"message": "Deleted"}


@router.post("/readings/{reading_id}/generation")
async def log_generation(reading_id: str, payload: GenerationLogCreate, request: Request):
    user, existing = await _mine(request, reading_id)
    month = str(payload.date or "").strip()[:7]
    if to_day(f"{month}-01") is None or month > today_ist().isoformat()[:7]:
        raise HTTPException(status_code=400, detail="Pick the month of the reading, not a later one")
    if not math.isfinite(payload.kwh) or not 0 <= payload.kwh <= 1e8:
        raise HTTPException(status_code=400, detail="Enter the units made that month, 0 or more")
    entry = {"date": month, "kwh": payload.kwh, "logged_by": user.get("name", ""), "created_at": datetime.now(timezone.utc).isoformat()}
    # one figure a month: typing a month again corrects it (it used to be added on top)
    logs = [g for g in existing.get("generation_logs") or [] if str(g.get("date"))[:7] != month]
    await db.readings.update_one({"_id": existing["_id"]}, {"$set": {"generation_logs": sorted([*logs, entry], key=lambda g: str(g.get("date"))), "updated_at": entry["created_at"]}})
    await create_audit_log(user["id"], user.get("name", ""), "update", "reading_generation", reading_id, None, entry)
    return _serialise_reading(await db.readings.find_one({"_id": existing["_id"]}))
