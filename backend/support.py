"""Customer support: a problem a customer reported, who looks after it, how long it took, and what they thought of the help.

A request is `open` → `assigned` → `in_progress` (→ `pending_customer`) → `resolved` → `closed`; a fixed or closed one can be opened again.
The clock for fixing it stops while we wait for the customer and starts afresh when it is opened again. A rating is only stored when
the customer gave one.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from pymongo import ReturnDocument

import notify
from dates import ist_day
from guard import not_twice, oid
from locations import location_scope_filter
from project_numbers import WON, project_kw, project_system_type

DEFAULT_SLA_HOURS = {
    "critical": {"response": 2, "resolution": 12},
    "high": {"response": 4, "resolution": 24},
    "medium": {"response": 8, "resolution": 48},
    "low": {"response": 24, "resolution": 96},
}
CATEGORIES = ("generation_drop", "inverter_fault", "no_power", "billing_query", "net_metering_issue", "physical_damage", "warranty_claim", "installation_query", "other")
VALID_STATUS_TRANSITIONS = {
    "open": {"assigned", "in_progress", "pending_customer", "resolved", "closed"},          # a call can be solved while the customer is still on the line
    "assigned": {"in_progress", "pending_customer", "resolved", "closed"},
    "in_progress": {"pending_customer", "resolved", "closed"},
    "pending_customer": {"in_progress", "resolved", "closed"},
    "resolved": {"closed", "reopened"},
    "closed": {"reopened"},
    "reopened": {"assigned", "in_progress", "pending_customer", "resolved", "closed"},
}
OPEN_STATES = ("open", "assigned", "in_progress", "pending_customer", "reopened")
LABEL = {"open": "New", "assigned": "Given to someone", "in_progress": "Being worked on", "pending_customer": "Waiting for the customer", "resolved": "Fixed", "closed": "Closed", "reopened": "Opened again"}


class TicketCreate(BaseModel):
    customer_id: Optional[str] = None
    customer_name: str
    contact_phone: Optional[str] = ""
    contact_email: Optional[str] = ""
    project_id: Optional[str] = None
    amc_contract_id: Optional[str] = None
    system_type: Optional[str] = None
    system_capacity_kw: Optional[float] = 0
    district: Optional[str] = None
    location_id: Optional[str] = None
    category: str = "other"
    priority: str = "medium"
    description: str
    reported_via: str = "phone"
    assigned_to: Optional[str] = None


class TicketUpdate(BaseModel):
    priority: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    contact_phone: Optional[str] = None
    assigned_to: Optional[str] = None
    assigned_to_name: Optional[str] = None
    root_cause: Optional[str] = None
    resolution_notes: Optional[str] = None
    parts_used: Optional[List[Dict[str, Any]]] = None
    linked_service_visit_id: Optional[str] = None
    note: Optional[str] = None                # one more line in its story


class StatusTransition(BaseModel):
    status: str
    note: Optional[str] = ""


class CloseTicket(BaseModel):
    customer_satisfaction_rating: Optional[int] = None          # left out when the customer didn't say
    resolution_notes: Optional[str] = ""


class SLAConfig(BaseModel):
    critical_response_hours: float
    critical_resolution_hours: float
    high_response_hours: float
    high_resolution_hours: float
    medium_response_hours: float
    medium_resolution_hours: float
    low_response_hours: float
    low_resolution_hours: float


def _clean(d: Dict[str, Any]) -> Dict[str, Any]:
    d = dict(d)
    d["id"] = str(d.pop("_id"))
    return d


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hours_between(iso_a: str, iso_b: str) -> float:
    try:
        a, b = (datetime.fromisoformat(str(x).replace("Z", "+00:00")) for x in (iso_a, iso_b))
        return max((b - a).total_seconds() / 3600.0, 0.0)
    except (TypeError, ValueError):
        return 0.0


async def _get_sla_config(db) -> Dict[str, Dict[str, float]]:
    cfg = await db.support_settings.find_one({"_id": "sla_config"}) or {}
    return {p: {k: float(cfg.get(f"{p}_{k}_hours") or v) for k, v in d.items()} for p, d in DEFAULT_SLA_HOURS.items()}


def hours_to_fix(t: Dict[str, Any], now: Optional[str] = None) -> float:
    """Hours spent on it so far (or until it was fixed): from the day it came in, or was opened again, without the time we waited
    for the customer."""
    now = now or _now()
    end = t.get("resolved_at") or t.get("closed_at") or now
    waited = float(t.get("waited_hours") or 0)
    if t.get("waiting_since") and not t.get("resolved_at"):
        waited += _hours_between(t["waiting_since"], end)
    return max(_hours_between(t.get("reopened_at") or t.get("created_at"), end) - waited, 0.0)


def _breach_flags(ticket: Dict[str, Any], sla: Dict[str, Dict[str, float]]) -> Dict[str, Any]:
    """Whether it was answered and fixed in time, and how much time is left."""
    limits = sla.get(ticket.get("priority") or "medium") or DEFAULT_SLA_HOURS["medium"]
    out = {"breached_response_sla": False, "breached_resolution_sla": False, "response_hours_left": None, "resolution_hours_left": None,
           "sla_response_hours": limits["response"], "sla_resolution_hours": limits["resolution"], "sla_bucket": "on_track"}
    if not ticket.get("created_at"):          # stored without a time (old or imported): it mustn't break the whole list
        return out
    now, done = _now(), ticket.get("status") in ("resolved", "closed")
    answer = _hours_between(ticket["created_at"], ticket.get("first_response_at") or ticket.get("resolved_at") or ticket.get("closed_at") or now)
    out["breached_response_sla"] = answer > limits["response"]
    if not ticket.get("first_response_at") and not done:
        out["response_hours_left"] = round(limits["response"] - answer, 1)
    fix = hours_to_fix(ticket, now)
    out["breached_resolution_sla"] = fix > limits["resolution"]
    if not done:
        out["resolution_hours_left"] = round(limits["resolution"] - fix, 1)
    if out["breached_response_sla"] or out["breached_resolution_sla"]:
        out["sla_bucket"] = "breached"
    elif out["resolution_hours_left"] is not None and out["resolution_hours_left"] < limits["resolution"] * 0.25:
        out["sla_bucket"] = "at_risk"
    return out


def view(t: Dict[str, Any], sla: Dict[str, Dict[str, float]]) -> Dict[str, Any]:
    row = _clean(t)
    return {**row, **_breach_flags(row, sla), "status_label": LABEL.get(row.get("status"), row.get("status")), "next": sorted(VALID_STATUS_TRANSITIONS.get(row.get("status") or "open", ()))}


async def _whose(db, d: Dict[str, Any]) -> Dict[str, Any]:
    """What we already know about the customer: their plant (from the project given, else by phone) and the contract that covers it.
    A request typed with only a name used to be tied to neither, so it never showed on the customer's page or the contract's."""
    from amc_terms import covered
    from money import customer_key
    p = None
    if ObjectId.is_valid(str(d.get("project_id") or "")):
        p = await db.projects.find_one({"_id": ObjectId(str(d["project_id"])), "deleted_at": {"$exists": False}})
    digits = re.sub(r"\D", "", str(d.get("contact_phone") or ""))[-10:]
    if not p and len(digits) == 10 and digits.strip("0"):
        key = customer_key(None, digits)
        async for x in db.projects.find({"status": {"$in": list(WON)}, "deleted_at": {"$exists": False}, "customer.phone": {"$nin": [None, ""]}}).sort("created_at", -1):
            if customer_key(None, (x.get("customer") or {}).get("phone")) == key:
                p = x
                break
    out: Dict[str, Any] = {}
    if p:
        place = p.get("location") if isinstance(p.get("location"), dict) else {}
        out = {"project_id": str(p["_id"]), "system_type": project_system_type(p), "system_capacity_kw": project_kw(p), "district": place.get("district"), "location_id": p.get("location_id")}
    c = None
    if ObjectId.is_valid(str(d.get("amc_contract_id") or "")):
        c = await db.amc_contracts.find_one({"_id": ObjectId(str(d["amc_contract_id"]))})
    elif p:
        c = await db.amc_contracts.find_one({**covered(), "project_id": str(p["_id"])})
    if not c and not d.get("amc_contract_id") and len(digits) == 10 and digits.strip("0"):
        c = await db.amc_contracts.find_one({**covered(), "contact": {"$regex": f"{digits}$"}})
    if c:
        out = {"system_type": c.get("system_type"), "system_capacity_kw": c.get("system_capacity_kw"), "district": c.get("district"), "location_id": c.get("location_id"), **{k: v for k, v in out.items() if v}, "amc_contract_id": str(c["_id"])}
    return out


async def _person(db, uid: Optional[str]) -> Dict[str, Any]:
    u = await db.users.find_one({"_id": ObjectId(uid), "active": {"$ne": False}}, {"name": 1, "role": 1}) if ObjectId.is_valid(str(uid or "")) else None
    if not u:
        raise HTTPException(status_code=400, detail="Choose who looks after it from the list")
    return u


async def _can_open(role: Optional[str]) -> bool:
    """Whether that person's login opens this page at all: if not, whoever gives them the request should call them."""
    from core import get_permissions
    return role == "admin" or bool(((await get_permissions(role)).get("module_support") or {}).get("view"))


async def _tell(db, t: Dict[str, Any], uid: str, by: str) -> None:
    await notify.plan(db, kind="support_ticket", source_type="ticket", source_id=str(t["_id"]), user_ids=[uid], title=f"{t.get('customer_name')} needs help", tag=f"{uid}:{_now()[:16]}",
                      message=", ".join(str(x) for x in (t.get("contact_phone"), t.get("district"), f"{t.get('ticket_number')} from {by}") if x) + f": {str(t.get('description') or '')[:120]}", link=f"/dashboard/support?ticket={t['_id']}")


async def open_ticket(db, data: Dict[str, Any], actor_name: str, note: str = "Request received") -> Dict[str, Any]:
    """A new request, from the staff screen or the customer's own page. `data` follows TicketCreate."""
    doc = TicketCreate(**data).model_dump()
    doc["customer_name"], doc["description"] = doc["customer_name"].strip(), doc["description"].strip()
    if not doc["customer_name"] or not doc["description"]:
        raise HTTPException(status_code=400, detail="Enter the customer's name and what is wrong")
    if doc["priority"] not in DEFAULT_SLA_HOURS:
        raise HTTPException(status_code=400, detail="How urgent is it: critical, high, medium or low?")
    if doc["category"] not in CATEGORIES:
        doc["category"] = "other"
    for k, v in (await _whose(db, doc)).items():
        if not doc.get(k) and v:
            doc[k] = v
    who = await _person(db, doc["assigned_to"]) if doc.get("assigned_to") else None
    now, sla = _now(), await _get_sla_config(db)
    seq = (await db.counters.find_one_and_update({"_id": "support_ticket_number"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER))["seq"]
    doc.update({"ticket_number": f"TKT-{seq:05d}", "status": "assigned" if who else "open", "assigned_to_name": who["name"] if who else None, "assigned_date": now if who else None,
                "first_response_at": now if who else None, "resolved_at": None, "resolution_notes": "", "root_cause": None, "parts_used": [], "linked_service_visit_id": None, "customer_satisfaction_rating": None,
                "reopen_count": 0, "timeline": [{"timestamp": now, "actor": actor_name, "action": "created", "note": note}], "attachments": [], "created_at": now, "updated_at": now})
    doc["_id"] = (await db.support_tickets.insert_one(doc)).inserted_id
    if who:
        await _tell(db, doc, doc["assigned_to"], actor_name)
        return {**view(doc, sla), "helper_can_open": await _can_open(who.get("role"))}
    return view(doc, sla)


def create_router(db, get_current_user, require_role, create_audit_log):
    router = APIRouter()

    async def _ticket(ticket_id: str) -> Dict[str, Any]:          # (another branch's request is refused before we get here: core._branch_gate)
        t = await db.support_tickets.find_one({"_id": oid(ticket_id, "Request")})
        if not t:
            raise HTTPException(status_code=404, detail="Request not found")
        return t

    async def _save(t: Dict[str, Any], upd: Dict[str, Any], action: str, note: str, user: Dict[str, Any]) -> Dict[str, Any]:
        """Writes only while the request is still in the state it was read in."""
        now = _now()
        r = await db.support_tickets.find_one_and_update({"_id": t["_id"], "status": t.get("status")}, {"$set": {**upd, "updated_at": now}, "$push": {"timeline": {"timestamp": now, "actor": user.get("name"), "action": action, "note": note}}},
                                                         return_document=ReturnDocument.AFTER)
        if not r:
            raise HTTPException(status_code=409, detail="Someone else just changed this request. Open it again to see where it stands.")
        await create_audit_log(user["id"], user["name"], "update", "support_ticket", str(t["_id"]), {k: t.get(k) for k in upd}, upd)
        return view(r, await _get_sla_config(db))

    @router.get("/support/sla-config")
    async def get_sla_config(request: Request):
        await get_current_user(request)
        return await _get_sla_config(db)

    @router.put("/support/sla-config")
    async def update_sla_config(payload: SLAConfig, request: Request):
        user = await require_role("admin")(request)
        doc = payload.model_dump()
        if any(not 0 < v <= 2000 for v in doc.values()):
            raise HTTPException(status_code=400, detail="Enter the hours, more than 0")
        if any(doc[f"{p}_response_hours"] > doc[f"{p}_resolution_hours"] for p in DEFAULT_SLA_HOURS):
            raise HTTPException(status_code=400, detail="A request is answered before it is fixed: the hours to answer can't be more than the hours to fix")
        await db.support_settings.replace_one({"_id": "sla_config"}, {**doc, "_id": "sla_config", "updated_at": _now()}, upsert=True)
        await create_audit_log(user["id"], user["name"], "update", "support_sla_config", "sla_config", None, doc)
        return await _get_sla_config(db)

    @router.get("/support/tickets")
    async def list_tickets(request: Request, status: Optional[str] = None, priority: Optional[str] = None, category: Optional[str] = None, district: Optional[str] = None, assigned_to: Optional[str] = None,
                           sla_bucket: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None, search: Optional[str] = None):
        """status: one of them, or `active` for everything that isn't fixed or closed."""
        user = await get_current_user(request)
        q: Dict[str, Any] = {**{k: v for k, v in (("priority", priority), ("category", category), ("district", district), ("assigned_to", assigned_to)) if v}}
        if status:
            q["status"] = {"$in": list(OPEN_STATES)} if status == "active" else status
        both = [x for x in [location_scope_filter(user)] if x]          # a branch sees its own customers' requests, and those with no branch
        if search:
            like = {"$regex": re.escape(search.strip()), "$options": "i"}
            both.append({"$or": [{k: like} for k in ("ticket_number", "customer_name", "contact_phone", "description")]})
        if both:
            q["$and"] = both
        sla, out = await _get_sla_config(db), []
        async for d in db.support_tickets.find(q).sort("created_at", -1):
            day = ist_day(d.get("created_at"))
            if (date_from and day < date_from) or (date_to and day > date_to):
                continue
            row = view(d, sla)
            if not sla_bucket or (row["sla_bucket"] == sla_bucket and row["status"] in OPEN_STATES):
                out.append(row)
        return out

    @router.get("/support/dashboard")
    async def dashboard(request: Request):
        user = await get_current_user(request)
        sla = await _get_sla_config(db)
        rows = [view(d, sla) async for d in db.support_tickets.find(location_scope_filter(user))]
        live = [r for r in rows if r.get("status") in OPEN_STATES]
        fixed = [hours_to_fix(r) for r in rows if r.get("resolved_at")]
        stars = [int(r["customer_satisfaction_rating"]) for r in rows if r.get("customer_satisfaction_rating")]
        count = lambda k, other: dict(Counter(r.get(k) or other for r in rows))  # noqa: E731
        months = Counter(ist_day(r.get("created_at"))[:7] for r in rows if r.get("created_at"))
        kinds = count("category", "other")
        return {"open_tickets": len(live), "overdue_by_sla": sum(1 for r in live if r["sla_bucket"] == "breached"), "not_given": sum(1 for r in live if not r.get("assigned_to_name")), "mine": sum(1 for r in live if r.get("assigned_to") == user["id"]),
                "avg_resolution_hours": round(sum(fixed) / len(fixed), 1) if fixed else 0, "avg_csat": round(sum(stars) / len(stars), 2) if stars else 0, "csat_count": len(stars),
                "by_category": kinds, "by_priority": count("priority", "medium"), "by_district": count("district", "Unknown"), "monthly_counts": [{"month": m, "count": months[m]} for m in sorted(months)],
                "top_recurring": sorted(kinds.items(), key=lambda kv: -kv[1])[:5]}

    @router.post("/support/tickets")
    async def create_ticket(payload: TicketCreate, request: Request):
        user = await require_role("admin", "manager", "staff")(request)
        async with not_twice(db, f"ticket:{payload.customer_name.strip().lower()}:{payload.description.strip()[:80]}", "This request"):
            row = await open_ticket(db, payload.model_dump(), actor_name=user.get("name"))
        await create_audit_log(user["id"], user["name"], "create", "support_ticket", row["id"], None, {"customer": row["customer_name"], "category": row["category"]})
        return row

    @router.get("/support/tickets/{ticket_id}")
    async def get_ticket(ticket_id: str, request: Request):
        await get_current_user(request)
        return view(await _ticket(ticket_id), await _get_sla_config(db))

    @router.put("/support/tickets/{ticket_id}")
    async def update_ticket(ticket_id: str, payload: TicketUpdate, request: Request):
        """Give it to someone, correct it, or add a line to its story. Giving a new request to someone also moves it along."""
        user = await require_role("admin", "manager", "staff")(request)
        t, now = await _ticket(ticket_id), _now()
        upd = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
        note = (upd.pop("note", None) or "").strip()
        upd.pop("assigned_to_name", None)
        if upd.get("priority") and upd["priority"] not in DEFAULT_SLA_HOURS or upd.get("category") and upd["category"] not in CATEGORIES:
            raise HTTPException(status_code=400, detail="Choose one from the list")
        said = "Details changed" if set(upd) - {"assigned_to"} else ""
        given = upd.get("assigned_to") if upd.get("assigned_to") and upd["assigned_to"] != t.get("assigned_to") else None
        if given:
            if t.get("status") in ("resolved", "closed"):
                raise HTTPException(status_code=400, detail="It is already fixed. Open it again first.")
            person = await _person(db, given)
            upd["assigned_to_name"], upd["assigned_date"] = person["name"], now
            said = f"Given to {upd['assigned_to_name']}"
            if t.get("status") in ("open", "reopened"):
                upd["status"] = "assigned"
            upd.setdefault("first_response_at", t.get("first_response_at") or now)
        if not upd and not note:
            raise HTTPException(status_code=400, detail="Nothing to change")
        row = await _save(t, upd, "assigned" if given else "note" if note and not upd else "updated", ". ".join(x for x in (said, note) if x), user)
        if given and given != user["id"]:
            await _tell(db, t, given, user["name"])
            row["helper_can_open"] = await _can_open(person.get("role"))
        return row

    async def _move(t: Dict[str, Any], to: str, note: str, user: Dict[str, Any], more: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        cur, now = t.get("status") or "open", _now()
        if to not in VALID_STATUS_TRANSITIONS.get(cur, set()):
            raise HTTPException(status_code=400, detail=f"This request is “{LABEL.get(cur, cur)}”. It can't become “{LABEL.get(to, to)}”.")
        upd: Dict[str, Any] = {"status": to, **(more or {})}
        if t.get("waiting_since"):          # the time the customer took isn't ours
            upd.update({"waited_hours": round(float(t.get("waited_hours") or 0) + _hours_between(t["waiting_since"], now), 3), "waiting_since": None})
        if to == "pending_customer":
            upd["waiting_since"] = now
        if to in ("resolved", "closed"):
            upd["resolved_at"] = t.get("resolved_at") or now
            if note:
                upd["resolution_notes"] = note
        if to == "closed":
            upd["closed_at"] = now
        if to == "reopened":          # a new round: its own clock, and the old rating was for the old round
            upd.update({"resolved_at": None, "closed_at": None, "reopened_at": now, "waited_hours": 0, "customer_satisfaction_rating": None, "reopen_count": int(t.get("reopen_count") or 0) + 1})
        if not t.get("first_response_at"):
            upd["first_response_at"] = now
        return await _save(t, upd, f"status:{to}", note, user)

    @router.post("/support/tickets/{ticket_id}/status")
    async def transition_status(ticket_id: str, payload: StatusTransition, request: Request):
        user = await require_role("admin", "manager", "staff")(request)
        return await _move(await _ticket(ticket_id), payload.status, (payload.note or "").strip(), user)

    @router.post("/support/tickets/{ticket_id}/close")
    async def close_ticket(ticket_id: str, payload: CloseTicket, request: Request):
        """Done with it. The rating feeds the technician's average, so it is only what the customer really said."""
        user = await require_role("admin", "manager", "staff")(request)
        stars = payload.customer_satisfaction_rating
        if stars is not None and not 1 <= stars <= 5:
            raise HTTPException(status_code=400, detail="The rating is 1 to 5 stars")
        t = await _ticket(ticket_id)
        if t.get("status") == "closed":
            raise HTTPException(status_code=400, detail="This request is already closed")
        return await _move(t, "closed", (payload.resolution_notes or "").strip(), user, {"customer_satisfaction_rating": stars})

    return router
