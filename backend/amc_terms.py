"""What a maintenance contract is today: whether it is running, its visits, its bills and what is paid. Worked out from its dates,
its visits and its payments each time it is read.

(Billed, collected and outstanding used to be fields nobody ever wrote, so they always said ₹0, and a contract stayed "active"
for years after its last day.)
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException

from business_numbers import amc_gst_pct, contract_value
from dates import add_months, ist_day, now_iso, to_day, today_ist
from guard import oid

SYSTEM_TYPES = {"on-grid", "off-grid", "hybrid", "solar-pump", "others"}
CONTRACT_TYPES = ("comprehensive", "non-comprehensive", "labour-only")
STATE_LABEL = {"active": "Active", "upcoming": "Starts later", "expired": "Ended", "renewed": "Renewed", "cancelled": "Cancelled"}


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def term_end(start: Any, months: int) -> str:
    """The last day of the term: a year from 15 January ends on 14 January. (It used to end on the 15th, and never after the
    28th of a month, so every renewal started a few days off.)"""
    d = to_day(start)
    return (add_months(d, months) - timedelta(days=1)).isoformat() if d else ""


def state(c: Dict[str, Any], today: Optional[date] = None) -> str:
    """active | upcoming | expired | renewed | cancelled. A contract renewed early stays active until its own last day."""
    t = (today or today_ist()).isoformat()
    if c.get("status") == "cancelled":
        return "cancelled"
    if ist_day(c.get("start_date")) > t:
        return "upcoming"
    if ist_day(c.get("end_date")) and ist_day(c.get("end_date")) < t:
        return "renewed" if c.get("status") == "renewed" else "expired"
    return "active"


def running(today: Optional[date] = None) -> Dict[str, Any]:
    """The query for contracts in force today."""
    t = (today or today_ist()).isoformat()
    return {"status": {"$in": ["active", "renewed"]}, "start_date": {"$lte": t}, "end_date": {"$gte": t}}


def covered(today: Optional[date] = None) -> Dict[str, Any]:
    """The query for contracts that cover a plant now or from a later date."""
    return {"status": {"$in": ["active", "renewed"]}, "end_date": {"$gte": (today or today_ist()).isoformat()}}


def visits_in_term(c: Dict[str, Any]) -> int:
    return max(round(_f(c.get("visits_per_year")) * max(_f(c.get("duration_months")) or 12, 1) / 12), 0)


async def view(db, contracts: List[Dict[str, Any]], today: Optional[date] = None) -> List[Dict[str, Any]]:
    """The contracts as the screens show them. `status` is what the contract is today; `can_renew` says whether renewing is the
    next step; amounts include GST."""
    from money import amc_billed, amc_next_bill, paid_by_contract
    today = today or today_ist()
    ids = [str(c["_id"]) for c in contracts]
    gst, paid = await amc_gst_pct(db), await paid_by_contract(db, ids)
    done: Dict[str, int] = {}
    coming: Dict[str, str] = {}
    async for v in db.amc_service_visits.find({"contract_id": {"$in": ids}, "status": {"$in": ["completed", "scheduled"]}}, {"contract_id": 1, "status": 1, "scheduled_date": 1}):
        k = v["contract_id"]
        if v["status"] == "completed":
            done[k] = done.get(k, 0) + 1
        elif v.get("scheduled_date"):
            coming[k] = min(coming.get(k, "9999"), v["scheduled_date"][:10])
    out = []
    for c in contracts:
        k, st = str(c["_id"]), state(c, today)
        got, value = round(paid.get(k, 0.0), 2), contract_value(c, gst)
        billed = 0.0 if st == "cancelled" else amc_billed(c, gst, today)[0]
        total, seen = visits_in_term(c), done.get(k, 0)
        out.append({**{x: v for x, v in c.items() if x != "_id"}, "id": k, "status": st, "status_label": STATE_LABEL[st], "renewed": c.get("status") == "renewed", "can_renew": c.get("status") == "active",
                    "days_left": (to_day(c.get("end_date")) - today).days if to_day(c.get("end_date")) else None,
                    "visits_in_term": total, "visits_completed": seen, "visits_remaining": max(total - seen, 0) if st in ("active", "upcoming") else 0, "next_visit_date": coming.get(k),
                    "gst_pct": _f(c.get("gst_pct") if c.get("gst_pct") is not None else gst), "value": value["total"], "value_before_gst": value["net"], "total_billed": billed, "total_collected": got,
                    "outstanding": round(max(billed - got, 0), 2), "balance": 0.0 if st == "cancelled" else round(max(value["total"] - got, 0), 2),
                    "next_billing_date": amc_next_bill(c, today) if st in ("active", "upcoming") else None})
    return out


async def one(db, user: Dict[str, Any], contract_id: str) -> Dict[str, Any]:
    from locations import location_allowed
    c = await db.amc_contracts.find_one({"_id": oid(contract_id, "Contract")})
    if not c or not location_allowed(user, c.get("location_id")):
        raise HTTPException(status_code=404, detail="Contract not found")
    return c


def check(d: Dict[str, Any]) -> Dict[str, Any]:
    """The fields of a contract someone typed, cleaned, with its last day worked out."""
    from money import BILL_EVERY
    name = str(d.get("customer_name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Enter the customer's name")
    if d.get("system_type") not in SYSTEM_TYPES:
        raise HTTPException(status_code=400, detail="Unknown system type")
    if d["system_type"] == "others" and not str(d.get("system_type_other") or "").strip():
        raise HTTPException(status_code=400, detail="Say what the system is (for example UPS or street lights)")
    start, months = to_day(d.get("start_date")), int(_f(d.get("duration_months")) or 0)
    if not start:
        raise HTTPException(status_code=400, detail="Start date must be YYYY-MM-DD")
    if not 1 <= months <= 120:
        raise HTTPException(status_code=400, detail="Duration must be 1–120 months")
    if not 0 <= _f(d.get("annual_value")) <= 1e9:
        raise HTTPException(status_code=400, detail="The yearly value doesn't look right")
    if d.get("gst_pct") is not None and not 0 <= _f(d["gst_pct"]) <= 28:
        raise HTTPException(status_code=400, detail="GST must be between 0 and 28%")
    if not 0 <= _f(d.get("visits_per_year")) <= 366:
        raise HTTPException(status_code=400, detail="Visits a year must be between 0 and 366")
    if d.get("billing_frequency") not in BILL_EVERY:
        raise HTTPException(status_code=400, detail=f"Billing must be one of: {', '.join(BILL_EVERY)}")
    if d.get("contract_type") and d["contract_type"] not in CONTRACT_TYPES:
        raise HTTPException(status_code=400, detail=f"The contract must be one of: {', '.join(CONTRACT_TYPES)}")
    if d.get("commissioning_date") and not to_day(d["commissioning_date"]):
        raise HTTPException(status_code=400, detail="The commissioning date must be YYYY-MM-DD")
    return {**d, "customer_name": name, "start_date": start.isoformat(), "duration_months": months, "end_date": term_end(start, months)}


def check_visit(c: Dict[str, Any], day: Any) -> str:
    """A visit's day: a real one, within the term of a contract that isn't cancelled."""
    d = to_day(day) if day else None
    if not d:
        raise HTTPException(status_code=400, detail="Pick the visit's date")
    if c.get("status") == "cancelled":
        raise HTTPException(status_code=400, detail="This contract is cancelled. No visit can be planned on it")
    starts, ends = to_day(c.get("start_date")), to_day(c.get("end_date"))
    if ends and d > ends:
        raise HTTPException(status_code=400, detail=f"The contract ends on {ends:%d %b %Y}. Renew it first")
    if starts and d < starts:
        raise HTTPException(status_code=400, detail=f"The contract starts on {starts:%d %b %Y}")
    return d.isoformat()


async def new_contract(db, user: Dict[str, Any], fields: Dict[str, Any]) -> Dict[str, Any]:
    """Saves a contract with the next number. The GST rate of the day is kept on it."""
    from pymongo import ReturnDocument
    doc = check({"contract_type": "comprehensive", "billing_frequency": "annual", "duration_months": 12, "auto_renew": False, "renewal_notice_days": 30, "exclusions": [], **fields})
    if doc.get("gst_pct") is None:
        doc["gst_pct"] = await amc_gst_pct(db)
    seq = (await db.counters.find_one_and_update({"_id": "amc_contract_number"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER))["seq"]
    now = now_iso()
    doc.update({"contract_number": f"AMC-{seq:04d}", "status": "active", "renewal_status": None, "previous_contract_id": fields.get("previous_contract_id"), "created_by": user.get("name"),
                "created_by_id": user.get("id"), "created_at": now, "updated_at": now})
    res = await db.amc_contracts.insert_one(doc)
    return {**doc, "_id": res.inserted_id}


async def drop_visits(db, query: Dict[str, Any], why: str, by: str) -> int:
    """Planned visits that won't happen, with the reminders that were waiting to go out for them."""
    ids = [str(v["_id"]) async for v in db.amc_service_visits.find({**query, "status": "scheduled"}, {"_id": 1})]
    if ids:
        await db.amc_service_visits.update_many({"_id": {"$in": [ObjectId(i) for i in ids]}}, {"$set": {"status": "cancelled", "cancel_reason": why, "cancelled_by": by, "cancelled_at": now_iso()}})
        await quiet(db, ids)
    return len(ids)


async def quiet(db, visit_ids: List[str]) -> None:
    await db.notifications.update_many({"visit_id": {"$in": visit_ids}, "status": "pending"}, {"$set": {"status": "resolved", "resolved_at": now_iso()}})
