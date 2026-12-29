"""AMC (Annual Maintenance Contracts) — contracts, service visits, their money, the dashboard and the Recurring Revenue Report
(Iter 42 Change 5). What a contract is worth, has billed and has left is worked out in amc_terms.py."""
from __future__ import annotations
import re
from datetime import timedelta
from typing import Any, Dict, List, Optional
from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from amc_sales import merge_settings, quote_plans
from amc_terms import check, check_visit, covered, drop_visits, new_contract, one, quiet, view
from dates import ist_day, month_start, months_back, now_iso, to_day, today_ist
from guard import not_twice, oid
from locations import location_allowed, location_scope_filter
from project_numbers import WON, installed_day, project_kw, project_system_type
import twice


class AMCContractCreate(BaseModel):
    project_id: Optional[str] = None
    customer_id: Optional[str] = None
    customer_name: str
    contact: Optional[str] = None
    site_address: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    location_id: Optional[str] = None
    system_type: str  # on-grid | off-grid | hybrid | solar-pump | others
    system_type_other: Optional[str] = None   # what it is when the type is "others"
    system_capacity_kw: float = 0
    pump_hp: Optional[float] = None
    commissioning_date: Optional[str] = None
    contract_type: str = "comprehensive"  # comprehensive | non-comprehensive | labour-only
    start_date: str
    duration_months: int = 12
    annual_value: float = 0               # before GST
    plan_key: Optional[str] = None        # basic | standard | premium when it was priced from a plan
    plan_name: Optional[str] = None
    gst_pct: Optional[float] = None       # left out = the rate in AMC settings
    billing_frequency: str = "annual"  # monthly | quarterly | half-yearly | annual
    auto_renew: bool = False
    renewal_notice_days: int = 30
    visits_per_year: int = 2
    inclusions: List[str] = []
    exclusions: List[str] = []
    response_time_hours: Optional[float] = None
    uptime_guarantee_pct: Optional[float] = None
    notes: Optional[str] = None


class RenewIn(BaseModel):
    start_date: Optional[str] = None
    duration_months: Optional[int] = None
    annual_value: Optional[float] = None


class PaymentIn(BaseModel):
    amount: float
    payment_method: str = "cash"
    paid_on: Optional[str] = None
    reference: Optional[str] = ""
    notes: Optional[str] = ""
    anyway: bool = False


class VisitEdit(BaseModel):
    scheduled_date: Optional[str] = None
    technician_id: Optional[str] = None
    technician_name: Optional[str] = None
    notes: Optional[str] = None


# What can be corrected on a contract. Its number, status, renewals and money follow from what is done with it.
EDITABLE = {"customer_name", "contact", "site_address", "district", "state", "location_id", "project_id", "system_type", "system_type_other", "system_capacity_kw", "pump_hp", "commissioning_date", "contract_type",
            "start_date", "duration_months", "annual_value", "gst_pct", "billing_frequency", "auto_renew", "renewal_notice_days", "visits_per_year", "inclusions", "exclusions", "response_time_hours",
            "uptime_guarantee_pct", "notes", "plan_name"}


def create_router(db, get_current_user, require_role, create_audit_log, check_module_permission=None):
    router = APIRouter()

    async def _editable(contract_id: str, request: Request):
        """(user, contract) for someone who may change it (admin / manager, or whoever Permissions opened AMC editing to)."""
        user = await require_role("admin", "manager")(request)
        return user, await one(db, user, contract_id)

    async def _plant(user: Dict[str, Any], project_id: str) -> Dict[str, Any]:
        """What we already know about a plant we built, for the contract that will look after it."""
        project = await db.projects.find_one({"_id": oid(project_id, "Project"), "deleted_at": {"$exists": False}})
        if not project or not location_allowed(user, project.get("location_id")):
            raise HTTPException(status_code=404, detail="Project not found")
        if project.get("status") not in WON:
            raise HTTPException(status_code=400, detail="Only an approved or finished project can have a maintenance contract")
        if await db.amc_contracts.find_one({**covered(), "project_id": project_id}, {"_id": 1}):
            raise HTTPException(status_code=400, detail="This project already has an active AMC contract")
        customer, ps = project.get("customer") or {}, (project.get("custom_fields") or {}).get("proposed_solution") or {}
        place = project.get("location") if isinstance(project.get("location"), dict) else {}
        return {"project_id": project_id, "customer_id": customer.get("id"), "customer_name": customer.get("name") or "Customer", "contact": customer.get("phone"), "site_address": customer.get("address") or place.get("address"),
                "district": place.get("district") or project.get("district"), "state": place.get("state") or project.get("state"), "location_id": project.get("location_id"), "system_type": project_system_type(project),
                "system_type_other": ps.get("system_type_other") or "Solar plant", "system_capacity_kw": project_kw(project), "pump_hp": ps.get("pump_hp"),
                "commissioning_date": ist_day(project.get("commissioning_date")) or installed_day(project) or None, "tariff": ps.get("tariff_per_unit")}

    async def _save(user: Dict[str, Any], fields: Dict[str, Any], once: str) -> Dict[str, Any]:
        async with not_twice(db, once, "This contract"):
            c = await new_contract(db, user, fields)
        if fields.get("project_id"):          # nobody needs to offer this customer a contract any more
            await db.notifications.update_many({"kind": "amc_offer", "source_type": "project", "source_id": fields["project_id"], "status": "pending"}, {"$set": {"status": "resolved", "resolved_at": now_iso()}})
        await create_audit_log(user["id"], user["name"], "amc_contract_created", "amc_contract", str(c["_id"]), None, {"customer": c["customer_name"], "project_id": fields.get("project_id")})
        return (await view(db, [c]))[0]

    @router.get("/amc/contracts")
    async def list_contracts(request: Request, status: Optional[str] = None, system_type: Optional[str] = None,
                              district: Optional[str] = None, search: Optional[str] = None, location_id: Optional[str] = None):
        """status: active | upcoming | expired | renewed | cancelled — what the contract is today, not what it was when saved."""
        user = await get_current_user(request)
        query: Dict[str, Any] = dict(location_scope_filter(user, location_id))
        if system_type: query["system_type"] = system_type
        if district: query["district"] = district
        if search: query["customer_name"] = {"$regex": re.escape(search), "$options": "i"}
        rows = await view(db, await db.amc_contracts.find(query).sort("created_at", -1).to_list(None))
        return [r for r in rows if not status or status == "all" or r["status"] == status]

    @router.post("/amc/contracts")
    async def create_contract(payload: AMCContractCreate, request: Request):
        """A new contract. With a project, whatever wasn't typed comes from the project."""
        user = await require_role("admin", "manager")(request)
        doc = payload.model_dump()
        if doc.get("project_id"):
            known = await _plant(user, doc["project_id"])
            known.pop("tariff")
            doc.update({k: v for k, v in known.items() if doc.get(k) in (None, "", 0) and k != "system_type_other"})
        return await _save(user, doc, f"amc:{doc['customer_name']}:{doc.get('contact')}:{doc['start_date']}:{doc['annual_value']}")

    @router.post("/amc/contracts/from-project/{project_id}")
    async def create_from_project(project_id: str, request: Request):
        """A year's contract for a finished plant, starting today, priced like the Standard plan in AMC settings."""
        user = await require_role("admin", "manager")(request)
        plant = await _plant(user, project_id)
        plan = next(p for p in quote_plans(plant["system_capacity_kw"], merge_settings(await db.amc_settings.find_one({"key": "defaults"})), plant.pop("tariff"))["plans"] if p["key"] == "standard")
        if not plan["price"]:          # it used to be saved at ₹0, and then nothing could ever be billed on it
            raise HTTPException(status_code=400, detail="The project has no plant size, so there is no price. Use New contract and type the size and the yearly price.")
        return await _save(user, {**plant, "start_date": today_ist().isoformat(), "annual_value": plan["price"], "plan_key": plan["key"], "plan_name": plan["name"], "visits_per_year": plan["visits_per_year"],
                                  "inclusions": plan["includes"], "response_time_hours": plan["response_hours"], "uptime_guarantee_pct": 95}, f"amc:project:{project_id}")

    @router.get("/amc/contracts/{contract_id}")
    async def get_contract(contract_id: str, request: Request):
        from money import mode_of, pay_day
        user = await get_current_user(request)
        c = await one(db, user, contract_id)
        visits = await db.amc_service_visits.find({"contract_id": contract_id}).sort("scheduled_date", -1).to_list(None)
        pays = await db.payments.find({"amc_contract_id": contract_id}).to_list(None)
        result = (await view(db, [c]))[0]
        result["visit_history"] = [{**{k: v for k, v in vi.items() if k != "_id"}, "id": str(vi["_id"])} for vi in visits]
        result["payments"] = sorted(({"id": str(p["_id"]), "amount": p.get("amount"), "paid_on": pay_day(p), "mode": mode_of(p.get("payment_method")), "reference": p.get("reference") or "", "notes": p.get("notes") or "",
                                      "by": p.get("recorded_by_name"), "voided": bool(p.get("voided")), "void_reason": p.get("void_reason")} for p in pays), key=lambda p: p["paid_on"], reverse=True)
        return result

    @router.put("/amc/contracts/{contract_id}")
    async def update_contract(contract_id: str, payload: Dict[str, Any], request: Request):
        """Correct a contract. Its last day follows the start and the length; it can't be made worth less than was already paid."""
        from business_numbers import amc_gst_pct, contract_value
        from money import money, paid_by_contract
        user, c = await _editable(contract_id, request)
        upd = {k: v for k, v in payload.items() if k in EDITABLE}
        if not upd:
            raise HTTPException(status_code=400, detail="Nothing to change")
        if set(upd) - {"notes"}:
            if c.get("status") == "cancelled":
                raise HTTPException(status_code=400, detail="This contract is cancelled. It can't be changed")
            whole = check({"contract_type": "comprehensive", "billing_frequency": "annual", "duration_months": 12, **c, **upd})
            if {"start_date", "duration_months"} & set(upd) and (whole["start_date"], whole["duration_months"]) != (ist_day(c.get("start_date")), int(c.get("duration_months") or 12)):
                upd["end_date"] = whole["end_date"]
            for k in ("start_date", "duration_months", "customer_name"):
                if k in upd:
                    upd[k] = whole[k]
            got, value = (await paid_by_contract(db, [contract_id])).get(contract_id, 0.0), contract_value(whole, await amc_gst_pct(db))["total"]
            if got > value + 1 and {"annual_value", "duration_months", "gst_pct"} & set(upd):
                raise HTTPException(status_code=400, detail=f"{money(got)} was already received on this contract. It can't be worth less than that")
        before = {k: c.get(k) for k in upd}
        await db.amc_contracts.update_one({"_id": c["_id"]}, {"$set": {**upd, "updated_at": now_iso()}})
        await create_audit_log(user["id"], user["name"], "amc_contract_updated", "amc_contract", contract_id, before, upd)
        return {"message": "Contract updated", "end_date": upd.get("end_date") or c.get("end_date")}

    @router.post("/amc/contracts/{contract_id}/payments")
    async def receive_payment(contract_id: str, payload: PaymentIn, request: Request):
        """Money the customer paid for the contract. It shows in Accounts → Money in like every other receipt."""
        from money_moves import pay_amc
        user, c = await _editable(contract_id, request)
        await twice.receipt(db, payload.amount, payload.paid_on, c.get("customer_name"), payload.reference, payload.anyway)
        out = await pay_amc(db, user, c, payload.amount, payload.payment_method, payload.paid_on, payload.reference or "", payload.notes or "", **({"repeat_ok": True} if payload.anyway else {}))
        return {**out, "message": "Payment recorded"}

    async def _renew(user: Dict[str, Any], c: Dict[str, Any], body: RenewIn) -> Dict[str, Any]:
        """The next term, from the day after this one ends — or from today when it has already ended. Once only."""
        ends, today = to_day(c.get("end_date")), today_ist()
        start = body.start_date or max(ends + timedelta(days=1), today).isoformat() if ends else today.isoformat()
        keep = {k: v for k, v in c.items() if k in EDITABLE or k in ("customer_id", "plan_key")}
        fields = check({"contract_type": "comprehensive", "billing_frequency": "annual", **keep, "start_date": start, "duration_months": body.duration_months or c.get("duration_months") or 12,
                        **({"annual_value": body.annual_value} if body.annual_value is not None else {})})
        claimed = await db.amc_contracts.update_one({"_id": c["_id"], "status": "active"}, {"$set": {"status": "renewed", "renewal_status": "renewed", "updated_at": now_iso()}})
        if claimed.matched_count == 0:
            raise HTTPException(status_code=400, detail="This contract is cancelled" if c.get("status") == "cancelled" else "This contract was already renewed")
        try:
            new = await new_contract(db, user, {**fields, "previous_contract_id": str(c["_id"])})
        except Exception:
            await db.amc_contracts.update_one({"_id": c["_id"]}, {"$set": {"status": "active", "renewal_status": None}})
            raise
        await create_audit_log(user["id"], user["name"], "amc_contract_renewed", "amc_contract", str(c["_id"]), None, {"new_contract_id": str(new["_id"]), "from": new["start_date"], "to": new["end_date"]})
        return (await view(db, [new]))[0]

    @router.post("/amc/contracts/bulk-renew")
    async def bulk_renew(payload: Dict[str, Any], request: Request):
        user = await require_role("admin", "manager")(request)
        renewed, failed = [], []
        for cid in dict.fromkeys(str(x) for x in payload.get("contract_ids") or []):
            try:
                renewed.append((await _renew(user, await one(db, user, cid), RenewIn()))["id"])
            except HTTPException as e:
                failed.append({"id": cid, "reason": e.detail})
        return {"renewed": renewed, "count": len(renewed), "failed": failed}

    @router.post("/amc/contracts/{contract_id}/renew")
    async def renew_contract(contract_id: str, request: Request, payload: Optional[RenewIn] = None):
        user, c = await _editable(contract_id, request)
        return await _renew(user, c, payload or RenewIn())

    @router.post("/amc/contracts/{contract_id}/cancel")
    async def cancel_contract(contract_id: str, payload: Dict[str, Any], request: Request):
        user, _ = await _editable(contract_id, request)
        reason, now = str(payload.get("reason") or "").strip()[:500], now_iso()
        r = await db.amc_contracts.update_one({"_id": ObjectId(contract_id), "status": {"$ne": "cancelled"}}, {"$set": {
            "status": "cancelled", "renewal_status": "churned", "churn_reason": reason, "cancelled_at": now, "cancelled_by": user["name"], "updated_at": now}})
        if r.matched_count == 0:
            raise HTTPException(status_code=400, detail="This contract is already cancelled")
        dropped = await drop_visits(db, {"contract_id": contract_id}, "Contract cancelled", user["name"])
        await create_audit_log(user["id"], user["name"], "amc_contract_cancelled", "amc_contract", contract_id, None, {"reason": reason, "visits_cancelled": dropped})
        return {"message": "Contract cancelled" + (f"; {dropped} planned visit(s) dropped" if dropped else ""), "visits_cancelled": dropped}

    @router.delete("/amc/contracts/{contract_id}")
    async def delete_contract(contract_id: str, request: Request, confirm: Optional[str] = None):
        """Remove a CANCELLED contract for good — admins only (never managers).
        `confirm` must be the contract number. Its visits and reminders go too; the audit log keeps a copy."""
        from money import money, paid_by_contract
        user = await get_current_user(request)
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Only an admin can delete a contract for good")
        c = await one(db, user, contract_id)
        if c.get("status") != "cancelled":
            raise HTTPException(status_code=400, detail="Only cancelled contracts can be deleted. Cancel it first")
        if (confirm or "").strip().upper() != str(c.get("contract_number") or "").upper():
            raise HTTPException(status_code=400, detail=f"Type the contract number ({c.get('contract_number')}) to confirm")
        got = (await paid_by_contract(db, [contract_id])).get(contract_id, 0.0)
        if got:
            raise HTTPException(status_code=400, detail=f"{money(got)} was received on this contract. It stays, so the cash and bank books still say where that money came from")
        visits = await db.amc_service_visits.delete_many({"contract_id": contract_id})
        await db.notifications.delete_many({"contract_id": contract_id})
        await db.amc_contracts.update_many({"previous_contract_id": contract_id}, {"$set": {"previous_contract_id": None}})
        await db.amc_quotes.update_many({"contract_id": contract_id}, {"$set": {"contract_deleted": True}})
        await db.amc_contracts.delete_one({"_id": c["_id"]})
        await create_audit_log(user["id"], user["name"], "amc_contract_deleted", "amc_contract", contract_id, {**c, "_id": contract_id}, None,
                               f"Hard-deleted cancelled contract {c.get('contract_number')} ({visits.deleted_count} visits)")
        return {"ok": True, "deleted": c.get("contract_number"), "visits_deleted": visits.deleted_count}

    # ── Service visits ──
    @router.post("/amc/contracts/{contract_id}/visits")
    async def schedule_visit(contract_id: str, payload: Dict[str, Any], request: Request):
        user = await get_current_user(request)
        if user["role"] != "admin" and check_module_permission and not await check_module_permission(user, "module_amc", "create"):
            raise HTTPException(status_code=403, detail="Permission denied: module_amc.create")
        c = await one(db, user, contract_id)
        day = check_visit(c, payload.get("scheduled_date"))
        doc = {
            "contract_id": contract_id, "visit_number": await db.amc_service_visits.count_documents({"contract_id": contract_id}) + 1,
            "scheduled_date": day, "actual_date": None,
            "visit_type": payload.get("visit_type", "preventive"), "technician_id": payload.get("technician_id"),
            "technician_name": payload.get("technician_name"), "checklist": payload.get("checklist", []),
            "generation_reading": None, "issues_found": None, "parts_replaced": [],
            "customer_signature": None, "photos": [], "report_pdf_url": None,
            "duration_hours": None, "travel_km": None, "cost_incurred": 0,
            "customer_rating": None, "status": "scheduled", "created_by": user["name"], "created_at": now_iso(),
        }
        res = await db.amc_service_visits.insert_one(doc)
        doc.pop("_id", None)
        return {**doc, "id": str(res.inserted_id)}

    async def _visit(request: Request, visit_id: str):
        user = await get_current_user(request)
        v = await db.amc_service_visits.find_one({"_id": oid(visit_id, "Visit")})
        c = await db.amc_contracts.find_one({"_id": ObjectId(v["contract_id"])}) if v and ObjectId.is_valid(str(v.get("contract_id"))) else None
        if not v or (c and not location_allowed(user, c.get("location_id"))):
            raise HTTPException(status_code=404, detail="Visit not found")
        return user, v, c or {}

    @router.put("/amc/visits/{visit_id}/complete")
    async def complete_visit(visit_id: str, payload: Dict[str, Any], request: Request):
        user, v, _ = await _visit(request, visit_id)
        allowed = {"actual_date", "generation_reading", "issues_found", "parts_replaced", "customer_signature", "photos", "duration_hours",
                   "travel_km", "cost_incurred", "customer_rating", "checklist", "notes", "technician_name"}
        upd = {k: val for k, val in payload.items() if k in allowed}
        day = to_day(upd.get("actual_date") or today_ist().isoformat())
        if not day or day > today_ist():
            raise HTTPException(status_code=400, detail="The visit date must be a real day, not in the future")
        for k in ("duration_hours", "travel_km", "cost_incurred"):
            if upd.get(k) in (None, ""):
                upd.pop(k, None)
                continue
            try:
                upd[k] = float(upd[k])
            except (TypeError, ValueError):
                upd[k] = -1.0
            if not 0 <= upd[k] <= 1e7:
                raise HTTPException(status_code=400, detail=f"{k.replace('_', ' ').capitalize()}: enter a number, 0 or more")
        r = await db.amc_service_visits.update_one({"_id": v["_id"], "status": {"$nin": ["completed", "cancelled"]}},
                                                   {"$set": {**upd, "actual_date": day.isoformat(), "completed_by": user["name"], "completed_at": now_iso(), "status": "completed"}})
        if r.matched_count == 0:
            raise HTTPException(status_code=400, detail="This visit was cancelled" if v.get("status") == "cancelled" else "This visit is already marked done")
        await quiet(db, [visit_id])          # no reminder goes out for a visit that has happened
        return {"message": "Visit marked complete"}

    @router.put("/amc/visits/{visit_id}")
    async def move_visit(visit_id: str, payload: VisitEdit, request: Request):
        """Another day or another technician. Reminders already waiting follow the new day."""
        await require_role("admin", "manager")(request)
        user, v, c = await _visit(request, visit_id)
        upd = {k: x for k, x in payload.model_dump(exclude_unset=True).items() if x is not None}
        if "scheduled_date" in upd:
            upd["scheduled_date"] = check_visit(c, upd["scheduled_date"])
        if not upd:
            raise HTTPException(status_code=400, detail="Nothing to change")
        r = await db.amc_service_visits.update_one({"_id": v["_id"], "status": "scheduled"}, {"$set": {**upd, "updated_at": now_iso()}})
        if r.matched_count == 0:
            raise HTTPException(status_code=400, detail="Only a planned visit can be changed")
        if {"scheduled_date", "technician_id", "technician_name"} & set(upd):
            from amc_ops import remind
            await quiet(db, [visit_id])
            await remind(db, c, {**v, **upd, "id": visit_id}, v.get("lead_days"), user)
        await create_audit_log(user["id"], user["name"], "amc_visit_changed", "amc_contract", v["contract_id"], {k: v.get(k) for k in upd}, upd)
        return {"message": "Visit updated"}

    @router.post("/amc/visits/{visit_id}/cancel")
    async def cancel_visit(visit_id: str, payload: Dict[str, Any], request: Request):
        await require_role("admin", "manager")(request)
        user, v, _ = await _visit(request, visit_id)
        reason = str(payload.get("reason") or "").strip()[:300]
        if not await drop_visits(db, {"_id": v["_id"]}, reason or "Not needed", user["name"]):
            raise HTTPException(status_code=400, detail="Only a planned visit can be cancelled")
        await create_audit_log(user["id"], user["name"], "amc_visit_cancelled", "amc_contract", v["contract_id"], None, {"date": v.get("scheduled_date"), "reason": reason})
        return {"message": "Visit cancelled"}

    @router.get("/amc/visits")
    async def list_visits(request: Request, status: Optional[str] = None, contract_id: Optional[str] = None):
        user = await get_current_user(request)
        query: Dict[str, Any] = {}
        if status: query["status"] = status
        if contract_id: query["contract_id"] = contract_id
        loc = location_scope_filter(user)
        if loc:
            query["contract_id"] = {"$in": [str(c["_id"]) async for c in db.amc_contracts.find({**loc, **({"_id": oid(contract_id, "Contract")} if contract_id else {})}, {"_id": 1})]}
        docs = await db.amc_service_visits.find(query).sort("scheduled_date", 1).to_list(None)
        return [{**{k: v for k, v in d.items() if k != "_id"}, "id": str(d["_id"])} for d in docs]

    # ── Dashboard ──
    @router.get("/amc/dashboard")
    async def amc_dashboard(request: Request, location_id: Optional[str] = None):
        user = await get_current_user(request)
        loc_filter, today = location_scope_filter(user, location_id), today_ist()
        contracts = await view(db, await db.amc_contracts.find(loc_filter).to_list(None))
        active = [c for c in contracts if c["status"] == "active"]
        n = lambda v: float(v or 0)  # noqa: E731
        capacity_by_type: Dict[str, float] = {}
        count_by_type: Dict[str, int] = {}
        for c in active:
            st = c.get("system_type") or "others"
            count_by_type[st] = count_by_type.get(st, 0) + 1
            capacity_by_type[st] = capacity_by_type.get(st, 0) + n(c.get("system_capacity_kw"))
        pump_hp_total = sum(n(c.get("pump_hp")) for c in active if c.get("system_type") == "solar-pump")
        arr = sum(n(c.get("annual_value")) for c in active)

        def expiring(days):         # ending soon and not renewed yet
            return sum(1 for c in active if not c["renewed"] and c["days_left"] is not None and c["days_left"] <= days)
        renewed = sum(1 for c in contracts if c["renewed"])
        finished = renewed + sum(1 for c in contracts if c["status"] == "expired")          # of the terms that came to an end, how many went on
        total_billed, total_collected = (sum(c[k] for c in contracts) for k in ("total_billed", "total_collected"))
        ids = [c["id"] for c in contracts]
        visits = await db.amc_service_visits.find({"contract_id": {"$in": ids}}, {"status": 1, "actual_date": 1, "scheduled_date": 1}).to_list(None)
        planned = [v for v in visits if v.get("status") == "scheduled"]
        done = [v for v in visits if v.get("status") == "completed"]

        # penetration = share of finished plants (completed projects) under an active AMC
        finished_ids = {str(p["_id"]) async for p in db.projects.find({"status": "completed", "deleted_at": {"$exists": False}, **loc_filter}, {"_id": 1})}
        under = len({c.get("project_id") for c in active} & finished_ids)

        # ── more numbers: size, growth, service, sales ──
        total_kw = sum(n(c.get("system_capacity_kw")) for c in active)
        month0, year0 = month_start(today).isoformat(), today.replace(month=1, day=1).isoformat()
        firsts = [c for c in contracts if not c.get("previous_contract_id") and c["status"] != "cancelled"]
        soon30 = (today + timedelta(days=30)).isoformat()
        plan_mix: Dict[str, int] = {}
        for c in active:
            k = c.get("plan_name") or (c.get("contract_type") or "other").replace("-", " ").capitalize()
            plan_mix[k] = plan_mix.get(k, 0) + 1
        by_district: Dict[str, Dict[str, float]] = {}
        for c in active:
            d = c.get("district") or "Not set"
            row = by_district.setdefault(d, {"district": d, "contracts": 0, "kw": 0.0})
            row["contracts"] += 1
            row["kw"] += n(c.get("system_capacity_kw"))
        monthly = {k: {"month": k, "new": 0, "renewals": 0, "value": 0.0, "visits": 0} for k in months_back(today, 12)}
        for c in contracts:
            k = str(c.get("start_date") or "")[:7]
            if k in monthly and c["status"] not in ("cancelled", "upcoming"):
                monthly[k]["renewals" if c.get("previous_contract_id") else "new"] += 1
                monthly[k]["value"] += n(c.get("annual_value"))
        for v in done:
            k = str(v.get("actual_date") or "")[:7]
            if k in monthly:
                monthly[k]["visits"] += 1
        year_ago = (today - timedelta(days=365)).isoformat()
        quotes = await db.amc_quotes.find(loc_filter, {"status": 1, "calc": 1, "recommended_plan": 1, "created_at": 1}).to_list(None)
        open_q = [q for q in quotes if q.get("status") in ("draft", "sent")]
        rec_total = lambda q: next((p.get("total", 0) for p in (q.get("calc") or {}).get("plans", []) if p.get("key") == q.get("recommended_plan")), 0)  # noqa: E731
        q12 = [q for q in quotes if ist_day(q.get("created_at")) >= year_ago]
        won12, lost12 = (sum(1 for q in q12 if q.get("status") == s) for s in ("accepted", "declined"))
        tickets_open = await db.support_tickets.count_documents({
            "amc_contract_id": {"$in": ids}, "status": {"$in": ["open", "assigned", "in_progress", "pending_customer", "reopened"]}})

        return {
            "capacity_by_type": capacity_by_type, "pump_hp_total": round(pump_hp_total, 1),
            "active_contracts": len(active), "arr": round(arr, 2), "mrr": round(arr / 12, 2),
            "expiring_30": expiring(30), "expiring_60": expiring(60), "expiring_90": expiring(90),
            "expired": sum(1 for c in contracts if c["status"] == "expired"), "upcoming": sum(1 for c in contracts if c["status"] == "upcoming"),
            "renewal_rate_pct": round(renewed / finished * 100, 1) if finished else 0, "total_billed": round(total_billed, 2),
            "total_collected": round(total_collected, 2), "outstanding": round(sum(c["outstanding"] for c in contracts), 2),
            "visits_due": sum(c["visits_remaining"] for c in active), "overdue_visits": sum(1 for v in planned if str(v.get("scheduled_date") or "9999") < today.isoformat()),
            "penetration_pct": round(under / len(finished_ids) * 100, 1) if finished_ids else 0, "commissioned_projects": len(finished_ids),
            "capacity_kw": round(total_kw, 1),
            "total_kw": round(total_kw, 1), "count_by_type": count_by_type,
            "avg_kw_per_contract": round(total_kw / len(active), 1) if active else 0,
            "value_per_kw": round(arr / total_kw) if total_kw else 0,
            "avg_contract_value": round(arr / len(active)) if active else 0,
            "contracts_total": len(contracts), "renewed": renewed,
            "cancelled": sum(1 for c in contracts if c["status"] == "cancelled"),
            "new_this_month": sum(1 for c in firsts if month0 <= str(c.get("start_date") or "") <= today.isoformat()),
            "new_this_year": sum(1 for c in firsts if year0 <= str(c.get("start_date") or "") <= today.isoformat()),
            "visits_done_month": sum(1 for v in done if str(v.get("actual_date") or "") >= month0),
            "visits_done_year": sum(1 for v in done if str(v.get("actual_date") or "") >= year0),
            "visits_next_30": sum(1 for v in planned if today.isoformat() <= str(v.get("scheduled_date") or "") <= soon30),
            "collection_pct": round(min(total_collected / total_billed, 1) * 100, 1) if total_billed else 0,
            "plan_mix": plan_mix,
            "top_districts": sorted(({**r, "kw": round(r["kw"], 1)} for r in by_district.values()), key=lambda r: (-r["kw"], -r["contracts"]))[:6],
            "monthly": [{**r, "value": round(r["value"])} for r in monthly.values()],
            "quotes_open": len(open_q), "quotes_open_value": round(sum(rec_total(q) for q in open_q)),
            "quotes_12m": len(q12), "quotes_won_12m": won12, "quote_win_pct": round(won12 / (won12 + lost12) * 100, 1) if won12 + lost12 else 0,
            "tickets_open": tickets_open,
        }

    @router.get("/amc/recurring-revenue-report")
    async def recurring_revenue_report(request: Request, location_id: Optional[str] = None):
        user = await require_role("admin", "manager")(request)
        contracts = await view(db, await db.amc_contracts.find(location_scope_filter(user, location_id)).to_list(None))
        active = [c for c in contracts if c["status"] == "active"]
        arr = sum(float(c.get("annual_value") or 0) for c in active)
        by_type: Dict[str, float] = {}
        by_district: Dict[str, float] = {}
        for c in active:
            for d, k in ((by_type, c.get("contract_type") or "other"), (by_district, c.get("district") or "Unknown")):
                d[k] = d.get(k, 0) + float(c.get("annual_value") or 0)
        return {
            "title": "Recurring Revenue Report",
            "summary": {"arr": round(arr, 2), "mrr": round(arr / 12, 2), "renewed": sum(1 for c in contracts if c["renewed"]), "churned": sum(1 for c in contracts if c["status"] in ("cancelled", "expired")),
                        "avg_contract_value": round(arr / len(active), 2) if active else 0, "active_contracts": len(active)},
            "by_contract_type": by_type, "by_district": by_district,
            "rows": [{"contract_number": c.get("contract_number"), "customer": c.get("customer_name"), "annual_value": c.get("annual_value", 0), "status": c["status"], "end_date": c.get("end_date"),
                      "billed": c["total_billed"], "collected": c["total_collected"], "outstanding": c["outstanding"]} for c in contracts],
        }

    return router
