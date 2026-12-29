"""Labour & Subcontractor / Internal Team management (Iteration 46 Change 1).

Every installation is subcontracted (or done by an internal crew modelled the
same way) — this module tracks who they are, their rate card, project
assignments priced off that rate card, retention held/released, and payments
against a running balance. Payments write into the SAME `account_entries`
ledger the Accounts module already uses for other payables (entry_type
`partner_payment`) rather than a parallel bookkeeping system.
"""
from __future__ import annotations
import re
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone
from pydantic import BaseModel
from bson import ObjectId
from fastapi import APIRouter, Body, HTTPException, Request

from dates import to_day, today_ist
from guard import not_twice, oid as _id
from locations import location_allowed
from project_numbers import installed_day, project_kw, project_system_type
import twice


# ═══════════ Models ═══════════

class RateCardEntry(BaseModel):
    activity: str
    unit: str
    rate: float
    effective_from: str


class PartnerCreate(BaseModel):
    partner_type: str = "external_subcontractor"   # external_subcontractor | internal_team
    name: str
    company_name: Optional[str] = ""
    contact_person: Optional[str] = ""
    phone: Optional[str] = ""
    email: Optional[str] = ""
    address: Optional[str] = ""
    gstin: Optional[str] = ""
    pan: Optional[str] = ""
    specialities: Optional[List[str]] = []          # on-grid|off-grid|hybrid|pump|electrical|civil
    service_districts: Optional[List[str]] = []
    team_size: Optional[int] = 0
    status: Optional[str] = "active"                # active|inactive|blacklisted
    onboarded_date: Optional[str] = None
    documents: Optional[List[Dict[str, Any]]] = []
    rate_card: Optional[List[RateCardEntry]] = []
    retention_pct: Optional[float] = 10
    non_solicit_acknowledged: Optional[bool] = False
    payment_terms: Optional[str] = ""


class PartnerUpdate(BaseModel):
    partner_type: Optional[str] = None
    name: Optional[str] = None
    company_name: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    gstin: Optional[str] = None
    pan: Optional[str] = None
    specialities: Optional[List[str]] = None
    service_districts: Optional[List[str]] = None
    team_size: Optional[int] = None
    status: Optional[str] = None
    status_change_reason: Optional[str] = None   # required when inactivating a partner with active jobs
    force_status_change: Optional[bool] = False
    documents: Optional[List[Dict[str, Any]]] = None
    retention_pct: Optional[float] = None
    non_solicit_acknowledged: Optional[bool] = None
    payment_terms: Optional[str] = None


class SpecialityTag(BaseModel):
    tag: str


class RateCardEdit(BaseModel):
    """Edit an existing rate-card row by its index. Historical rates (already used by past
    assignments) must stay intact — the edit rewrites the entry in place, so operators use
    this only to fix a typo on a rate that hasn't yet been used. If a rate has already
    priced an assignment, the correct action is to append a new versioned row via
    POST /rate-card, not edit an old one."""
    index: int
    activity: str
    unit: str
    rate: float
    effective_from: str


class AssignmentActivity(BaseModel):
    activity: str
    quantity: float


class AssignmentCreate(BaseModel):
    project_id: str
    activities: List[AssignmentActivity]
    assigned_date: Optional[str] = None
    expected_completion: Optional[str] = None


class AssignmentUpdate(BaseModel):
    status: Optional[str] = None                   # assigned|in_progress|completed|payment_pending|closed
    actual_completion: Optional[str] = None
    quality_rating: Optional[float] = None
    quality_notes: Optional[str] = None
    delay_reason: Optional[str] = None
    expected_completion: Optional[str] = None
    photos_before: Optional[List[str]] = None
    photos_after: Optional[List[str]] = None


class PaymentCreate(BaseModel):
    assignment_id: str
    amount: float
    mode: str = "bank_transfer"
    reference: Optional[str] = ""
    type: str = "advance"                           # advance|milestone|final  (retention_release uses its own endpoint)
    notes: Optional[str] = ""
    date: Optional[str] = None
    anyway: bool = False                            # it looks like one that is entered already, and it is another one (twice.py)


class RetentionRelease(BaseModel):
    mode: str = "bank"
    reference: Optional[str] = ""
    date: Optional[str] = None


class PaymentVoidIn(BaseModel):
    reason: str = ""


# ═══════════ Helpers ═══════════

def _clean(d: Dict[str, Any]) -> Dict[str, Any]:
    d = dict(d)
    d["id"] = str(d.pop("_id"))
    return d


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


LIVE_ASSIGNMENT_STATUSES = ("assigned", "in_progress")


def _rate_for_activity(partner: Dict[str, Any], activity: str, at_date: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Most recent rate-card entry for `activity` with effective_from <= at_date (versioned rates —
    a past assignment keeps the rate that was in effect when it was priced)."""
    at_date = at_date or _now()[:10]
    candidates = [r for r in (partner.get("rate_card") or []) if r.get("activity") == activity and (r.get("effective_from") or "") <= at_date]
    if not candidates:
        return None
    return max(candidates, key=lambda r: r.get("effective_from") or "")


ASSIGNMENT_STATUSES = ("assigned", "in_progress", "completed", "payment_pending", "closed", "cancelled")
ACTIVE_JOBS = ("assigned", "in_progress", "payment_pending")


def _num(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def job_money(a: Dict[str, Any], payments: List[Dict[str, Any]]) -> Dict[str, float]:
    """A job's money from its own payments: what was paid, the retention still held, what can be paid now, and all that is left.
    (These used to be running totals on the job, and two payments at once could overwrite each other.)"""
    gross = 0.0 if a.get("status") == "cancelled" else _num(a.get("gross_amount"))
    paid = sum(_num(p.get("amount")) for p in payments if not p.get("voided"))
    held = 0.0 if a.get("retention_released") else min(_num(a.get("retention_held")), gross)
    return {"paid": round(paid, 2), "advance_paid": round(sum(_num(p.get("amount")) for p in payments if not p.get("voided") and p.get("type") == "advance"), 2),
            "retention_open": round(held, 2), "payable_now": round(max(gross - held - paid, 0), 2), "balance_due": round(max(gross - paid, 0), 2)}


async def _pays_of(db, q: Dict[str, Any], key: str) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    async for p in db.partner_payments.find(q):
        out.setdefault(str(p.get(key)), []).append(p)
    return out


def _stats(assignments: List[Dict[str, Any]], payments: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_job: Dict[str, List[Dict[str, Any]]] = {}
    for p in payments:
        by_job.setdefault(str(p.get("assignment_id")), []).append(p)
    money = [job_money(a, by_job.get(str(a["_id"]), [])) for a in assignments]
    return {
        "active_job_count": sum(1 for a in assignments if a.get("status") in ACTIVE_JOBS),
        "total_assignments": len(assignments),
        "lifetime_business": round(sum(_num(a.get("gross_amount")) for a in assignments if a.get("status") != "cancelled"), 2),
        "total_paid": round(sum(m["paid"] for m in money), 2),
        "retention_held_open": round(sum(m["retention_open"] for m in money), 2),
        "running_balance": round(sum(m["payable_now"] for m in money), 2),
    }


async def _partner_stats(db, partner_id: str) -> Dict[str, Any]:
    return _stats(await db.partner_assignments.find({"partner_id": partner_id}).to_list(None), await db.partner_payments.find({"partner_id": partner_id}).to_list(None))


def create_router(db, get_current_user, require_role, create_audit_log):
    router = APIRouter()

    # ── Partner directory ──
    @router.get("/partners")
    async def list_partners(request: Request, partner_type: Optional[str] = None, speciality: Optional[str] = None,
                             specialities: Optional[str] = None,
                             district: Optional[str] = None, districts: Optional[str] = None,
                             status: Optional[str] = None, search: Optional[str] = None,
                             min_rating: Optional[float] = None, sort: Optional[str] = None):
        await get_current_user(request)
        q: Dict[str, Any] = {"active": {"$ne": False}, "deleted": {"$ne": True}}
        if partner_type: q["partner_type"] = partner_type
        if speciality: q["specialities"] = speciality
        if specialities:
            tags = [t.strip() for t in specialities.split(",") if t.strip()]
            if tags:
                q["specialities"] = {"$all": tags}   # AND across tags — "Plumbing AND Electrical"
        if district: q["service_districts"] = district
        if districts:
            wanted = [d.strip() for d in districts.split(",") if d.strip()]
            if wanted:
                q["service_districts"] = {"$in": wanted}   # OR across districts — "Erode or Namakkal or Karur"
        if status: q["status"] = status
        if search: q["name"] = {"$regex": re.escape(search), "$options": "i"}
        if min_rating is not None:
            q["rating"] = {"$gte": float(min_rating)}
        docs = await db.partners.find(q).sort("name", 1).to_list(None)
        # two look-ups for the whole list (it used to be two for every partner — 1,688 for 844 of them)
        jobs: Dict[str, List[Dict[str, Any]]] = {}
        async for a in db.partner_assignments.find({}, {"partner_id": 1, "status": 1, "gross_amount": 1, "retention_held": 1, "retention_released": 1}):
            jobs.setdefault(str(a.get("partner_id")), []).append(a)
        pays = await _pays_of(db, {}, "partner_id")
        out = [{**_clean(d), **_stats(jobs.get(str(d["_id"]), []), pays.get(str(d["_id"]), []))} for d in docs]
        if sort == "rating_desc":
            out.sort(key=lambda r: r.get("rating", 0) or 0, reverse=True)
        elif sort == "rating_asc":
            out.sort(key=lambda r: r.get("rating", 0) or 0)
        elif sort == "business_desc":
            out.sort(key=lambda r: r.get("lifetime_business", 0) or 0, reverse=True)
        elif sort == "district_asc":
            out.sort(key=lambda r: ((sorted(r.get("service_districts") or ["zzz"])[0]).lower(), (r.get("name") or "").lower()))
        return out

    @router.get("/partners/meta/districts")
    async def partner_districts(request: Request):
        await get_current_user(request)
        vals = await db.partners.distinct("service_districts", {"active": {"$ne": False}})
        return sorted({v.strip() for v in vals if isinstance(v, str) and v.strip()}, key=str.lower)

    @router.post("/partners")
    async def create_partner(payload: PartnerCreate, request: Request):
        user = await require_role("admin", "manager")(request)
        doc = payload.dict()
        if doc["partner_type"] == "internal_team":
            doc["company_name"] = ""; doc["gstin"] = ""; doc["pan"] = ""
        doc["rate_card"] = [r if isinstance(r, dict) else r.dict() for r in (doc.get("rate_card") or [])]
        doc["rating"] = 0
        doc["active"] = True
        doc["onboarded_date"] = doc.get("onboarded_date") or _now()[:10]
        doc["created_at"] = _now()
        result = await db.partners.insert_one(doc)
        await create_audit_log(user["id"], user["name"], "create", "partner", str(result.inserted_id), None, {"name": doc["name"]})
        return _clean({**doc, "_id": result.inserted_id})

    @router.get("/partners/project-scope/{project_id}")
    async def project_scope_hint(project_id: str, request: Request):
        """Read-only helper — pulls quantities from the SAME project data the
        material kit/BOM already use, so assignment quantities aren't re-entered."""
        await get_current_user(request)
        try:
            project = await db.projects.find_one({"_id": ObjectId(project_id)})
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid project id")
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        cf = project.get("custom_fields") or {}
        pump = cf.get("pump_sizing") or {}
        return {
            "system_type": project_system_type(project),
            "system_size_kw": project_kw(project),
            "structure_sqft": cf.get("site_measurements", {}).get("roof_area_sqft"),
            "cable_length_m": cf.get("site_measurements", {}).get("cable_run_m"),
            "pump_hp": pump.get("pump_hp"),
        }

    @router.get("/partners/{partner_id}")
    async def get_partner(partner_id: str, request: Request):
        await get_current_user(request)
        try:
            doc = await db.partners.find_one({"_id": ObjectId(partner_id)})
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid partner id")
        if not doc:
            raise HTTPException(status_code=404, detail="Partner not found")
        assignments = await db.partner_assignments.find({"partner_id": partner_id}).sort("assigned_date", -1).to_list(2000)
        payments = await db.partner_payments.find({"partner_id": partner_id}).sort("date", -1).to_list(2000)
        project_ids = [a["project_id"] for a in assignments if a.get("project_id")]
        projects = {}
        if project_ids:
            oids = [ObjectId(p) for p in project_ids if ObjectId.is_valid(p)]
            async for p in db.projects.find({"_id": {"$in": oids}}):
                projects[str(p["_id"])] = p.get("customer", {}).get("name") or p.get("reference_number") or str(p["_id"])[-6:]
        assignment_rows = []
        for a in assignments:
            row = {**_clean(a), **job_money(a, [p for p in payments if str(p.get("assignment_id")) == str(a["_id"])])}
            row["project_name"] = projects.get(a.get("project_id"), a.get("project_id"))
            assignment_rows.append(row)
        completed_with_dates = [a for a in assignments if a.get("actual_completion") and a.get("expected_completion")]
        on_time = [a for a in completed_with_dates if a["actual_completion"] <= a["expected_completion"]]
        rated = [a.get("quality_rating") for a in assignments if a.get("quality_rating")]
        scorecard = {
            "on_time_rate": round(len(on_time) / len(completed_with_dates) * 100, 1) if completed_with_dates else None,
            "avg_quality_rating": round(sum(rated) / len(rated), 2) if rated else None,
            "active_jobs": sum(1 for a in assignments if a.get("status") in ("assigned", "in_progress", "payment_pending")),
            "total_value_handled": round(sum(a.get("gross_amount", 0) or 0 for a in assignments), 2),
        }
        stats = await _partner_stats(db, partner_id)
        out = _clean(doc)
        out.update(stats)
        out["scorecard"] = scorecard
        out["assignments"] = assignment_rows
        out["payments"] = [_clean(p) for p in payments]
        out["rating_trend"] = [{"assignment_id": str(a["_id"]) if "_id" in a else a.get("id"), "date": a.get("actual_completion") or a.get("assigned_date"), "rating": a.get("quality_rating")} for a in assignments if a.get("quality_rating")]
        return out

    @router.put("/partners/{partner_id}")
    async def update_partner(partner_id: str, payload: PartnerUpdate, request: Request):
        user = await require_role("admin", "manager")(request)
        try:
            oid = ObjectId(partner_id)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid partner id")
        existing = await db.partners.find_one({"_id": oid})
        if not existing:
            raise HTTPException(status_code=404, detail="Partner not found")
        update = {k: v for k, v in payload.dict(exclude_unset=True).items() if v is not None}
        force = update.pop("force_status_change", False)
        reason = update.pop("status_change_reason", None)
        # Guard: partner_type switch. internal → external must carry GSTIN + company name (needed to pay against invoices);
        # external → internal keeps the old GSTIN/company fields stored (hidden in UI) so a switch back loses nothing.
        new_type = update.get("partner_type")
        if new_type and new_type != existing.get("partner_type"):
            if new_type == "external_subcontractor":
                gstin = (update.get("gstin") or existing.get("gstin") or "").strip()
                company = (update.get("company_name") or existing.get("company_name") or "").strip()
                missing = [f for f, v in (("gstin", gstin), ("company_name", company)) if not v]
                if missing:
                    raise HTTPException(status_code=400, detail=f"Switching to external subcontractor requires: {', '.join(missing)}. An external partner without a GSTIN cannot be paid correctly against invoices.")
            update["partner_type_changed_at"] = _now()
            update["partner_type_changed_by"] = user.get("name")
        # Guard: inactivating/blacklisting a partner with in-progress assignments requires override + reason
        new_status = update.get("status")
        if new_status and new_status in ("inactive", "blacklisted") and existing.get("status") == "active":
            active_count = await db.partner_assignments.count_documents({
                "partner_id": partner_id, "status": {"$in": ["assigned", "in_progress"]}
            })
            if active_count > 0 and not force:
                raise HTTPException(
                    status_code=400,
                    detail=f"This partner has {active_count} active assignment(s). Set force_status_change=true with a status_change_reason to override. The job(s) will remain but no new assignments can be created.",
                )
            if active_count > 0 and not reason:
                raise HTTPException(status_code=400, detail="A reason is required when overriding an active-assignment status change")
            if active_count > 0:
                update["status_override_reason"] = reason
                update["status_override_by"] = user.get("name")
                update["status_override_at"] = _now()
        update["updated_at"] = _now()
        await db.partners.update_one({"_id": oid}, {"$set": update})
        await create_audit_log(user["id"], user["name"], "update", "partner", partner_id, _clean(existing), update)
        return _clean(await db.partners.find_one({"_id": oid}))

    @router.post("/partners/{partner_id}/rate-card")
    async def add_rate_card_entry(partner_id: str, entry: RateCardEntry, request: Request):
        user = await require_role("admin", "manager")(request)
        try:
            oid = ObjectId(partner_id)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid partner id")
        existing = await db.partners.find_one({"_id": oid})
        if not existing:
            raise HTTPException(status_code=404, detail="Partner not found")
        # Versioned — append, never overwrite, so past assignments keep their original rate
        await db.partners.update_one({"_id": oid}, {"$push": {"rate_card": entry.dict()}, "$set": {"updated_at": _now()}})
        await create_audit_log(user["id"], user["name"], "update", "partner_rate_card", partner_id, None, entry.dict())
        return _clean(await db.partners.find_one({"_id": oid}))

    @router.put("/partners/{partner_id}/rate-card")
    async def edit_rate_card_row(partner_id: str, payload: RateCardEdit, request: Request):
        """Rewrite a rate-card row in place (only for typo fixes; historical assignments keep the
        rate they were priced at when created, since assignments already stored the rate on their line)."""
        user = await require_role("admin", "manager")(request)
        try:
            oid = ObjectId(partner_id)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid partner id")
        existing = await db.partners.find_one({"_id": oid})
        if not existing:
            raise HTTPException(status_code=404, detail="Partner not found")
        rate_card = existing.get("rate_card") or []
        if payload.index < 0 or payload.index >= len(rate_card):
            raise HTTPException(status_code=400, detail="Rate-card row index out of range")
        old = rate_card[payload.index]
        rate_card[payload.index] = {"activity": payload.activity, "unit": payload.unit,
                                     "rate": payload.rate, "effective_from": payload.effective_from}
        await db.partners.update_one({"_id": oid}, {"$set": {"rate_card": rate_card, "updated_at": _now()}})
        await create_audit_log(user["id"], user["name"], "update", "partner_rate_card_edit", partner_id, old, rate_card[payload.index])
        return _clean(await db.partners.find_one({"_id": oid}))

    @router.delete("/partners/{partner_id}")
    async def delete_partner(partner_id: str, request: Request, payload: Optional[Dict[str, Any]] = Body(None), reason: Optional[str] = None):
        """Iter 52: soft delete with guardrails — blocked while live assignments exist, reason mandatory, full snapshot in the audit log."""
        user = await require_role("admin")(request)
        try:
            oid = ObjectId(partner_id)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid partner id")
        existing = await db.partners.find_one({"_id": oid})
        if not existing or existing.get("deleted"):
            raise HTTPException(status_code=404, detail="Partner not found")
        reason_text = ((payload or {}).get("reason") or reason or "").strip()
        if len(reason_text) < 3:
            raise HTTPException(status_code=400, detail="A reason (at least 3 characters) is required to delete a partner")
        live = await db.partner_assignments.count_documents({"partner_id": partner_id, "status": {"$in": list(LIVE_ASSIGNMENT_STATUSES)}})
        if live:
            raise HTTPException(status_code=409, detail=f"Cannot delete: {live} active assignment(s) still open. Complete or cancel them first")
        unpaid = await db.partner_assignments.count_documents({"partner_id": partner_id, "status": {"$ne": "cancelled"}, "retention_held": {"$gt": 0}, "retention_released": {"$ne": True}})
        if unpaid:
            raise HTTPException(status_code=409, detail=f"Cannot delete: retention is still held on {unpaid} assignment(s). Release it first")
        now = _now()
        snapshot = _clean(existing)
        await db.partners.update_one({"_id": oid}, {"$set": {"deleted": True, "active": False, "status": "inactive", "deleted_at": now,
                                                              "deleted_by": user["id"], "deleted_by_name": user["name"], "delete_reason": reason_text}})
        await create_audit_log(user["id"], user["name"], "partner_deleted", "partner", partner_id, old_data=snapshot,
                               new_data={"reason": reason_text, "deleted_at": now}, details=f"Partner '{existing.get('name')}' deleted: {reason_text}")
        return {"message": "Partner deleted", "reason": reason_text}

    # ── Assignments ──
    @router.post("/partners/{partner_id}/assignments")
    async def create_assignment(partner_id: str, payload: AssignmentCreate, request: Request):
        user = await require_role("admin", "manager")(request)
        partner = await db.partners.find_one({"_id": _id(partner_id, "Partner")})
        if not partner or partner.get("deleted"):
            raise HTTPException(status_code=404, detail="Partner not found")
        if (partner.get("status") or "active") != "active":
            raise HTTPException(status_code=400, detail=f"{partner.get('name')} is {partner['status']}. Make them active before giving them a job")
        project = await db.projects.find_one({"_id": _id(payload.project_id, "Project"), "deleted_at": {"$exists": False}})
        if not project or not location_allowed(user, project.get("location_id")):
            raise HTTPException(status_code=404, detail="Project not found")
        if project.get("status") not in ("submitted", "approved", "completed"):
            raise HTTPException(status_code=400, detail="This quotation isn't approved yet. A job is given for an approved project")
        if not payload.activities:
            raise HTTPException(status_code=400, detail="Add at least one activity")
        bad = next((x.activity for x in payload.activities if not 0 < x.quantity <= 1e6), None)
        if bad:
            raise HTTPException(status_code=400, detail=f"{bad}: the quantity must be more than 0")
        assigned_date = (to_day(payload.assigned_date) or today_ist()).isoformat()
        if payload.expected_completion and (to_day(payload.expected_completion) is None or payload.expected_completion[:10] < assigned_date):
            raise HTTPException(status_code=400, detail="The expected completion can't be before the day it is given")

        priced_activities = []
        for act in payload.activities:
            rc = _rate_for_activity(partner, act.activity, assigned_date)
            if not rc:
                raise HTTPException(status_code=400, detail=f"No rate-card entry found for activity '{act.activity}' effective on {assigned_date}")
            amount = round(act.quantity * rc["rate"], 2)
            priced_activities.append({"activity": act.activity, "quantity": act.quantity, "rate": rc["rate"], "unit": rc.get("unit"), "amount": amount})

        gross_amount = round(sum(a["amount"] for a in priced_activities), 2)
        retention_pct = partner.get("retention_pct", 10) or 0
        retention_held = round(gross_amount * retention_pct / 100, 2)

        doc = {
            "partner_id": partner_id, "project_id": payload.project_id,
            "assigned_date": assigned_date, "expected_completion": payload.expected_completion,
            "actual_completion": None,
            "activities": priced_activities, "gross_amount": gross_amount,
            "retention_held": retention_held, "retention_released": False, "retention_release_date": None,
            "advance_paid": 0, "balance_due": gross_amount,
            "status": "assigned", "quality_rating": None, "quality_notes": "",
            "delay_days": None, "delay_reason": "",
            "photos_before": [], "photos_after": [],
            "created_at": _now(),
        }
        async with not_twice(db, f"job:{partner_id}:{payload.project_id}:{gross_amount}", "This job"):
            result = await db.partner_assignments.insert_one(doc)
        await create_audit_log(user["id"], user["name"], "create", "partner_assignment", str(result.inserted_id), None,
                                {"partner_id": partner_id, "project_id": payload.project_id, "gross_amount": gross_amount})
        return _clean({**doc, "_id": result.inserted_id})

    @router.get("/partners/assignments/by-project/{project_id}")
    async def list_assignments_for_project(project_id: str, request: Request):
        """Assignments for a single project, for the inline "Assign Partner" card on Project Details."""
        await get_current_user(request)
        assignments = await db.partner_assignments.find({"project_id": project_id}).sort("assigned_date", -1).to_list(500)
        partner_ids = list({a["partner_id"] for a in assignments if a.get("partner_id")})
        oids = [ObjectId(p) for p in partner_ids if ObjectId.is_valid(p)]
        partners = {str(p["_id"]): p["name"] for p in await db.partners.find({"_id": {"$in": oids}}).to_list(500)} if oids else {}
        pays = await _pays_of(db, {"assignment_id": {"$in": [str(a["_id"]) for a in assignments]}}, "assignment_id")
        return [{**_clean(a), **job_money(a, pays.get(str(a["_id"]), [])), "partner_name": partners.get(a.get("partner_id"), a.get("partner_id"))} for a in assignments]

    @router.get("/partners/assignments/{assignment_id}")
    async def get_assignment(assignment_id: str, request: Request):
        await get_current_user(request)
        try:
            doc = await db.partner_assignments.find_one({"_id": ObjectId(assignment_id)})
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid assignment id")
        if not doc:
            raise HTTPException(status_code=404, detail="Assignment not found")
        return _clean(doc)

    @router.put("/partners/assignments/{assignment_id}")
    async def update_assignment(assignment_id: str, payload: AssignmentUpdate, request: Request):
        user = await require_role("admin", "manager")(request)
        try:
            oid = ObjectId(assignment_id)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid assignment id")
        existing = await db.partner_assignments.find_one({"_id": oid})
        if not existing:
            raise HTTPException(status_code=404, detail="Assignment not found")
        update = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
        if update.get("status") and update["status"] not in ASSIGNMENT_STATUSES:
            raise HTTPException(status_code=400, detail=f"Status must be one of: {', '.join(ASSIGNMENT_STATUSES)}")
        if update.get("quality_rating") is not None and not 0 <= update["quality_rating"] <= 5:
            raise HTTPException(status_code=400, detail="The rating is out of 5")
        if update.get("status") == "cancelled" and await db.partner_payments.find_one({"assignment_id": assignment_id, "voided": {"$ne": True}}, {"_id": 1}):
            raise HTTPException(status_code=400, detail="Money was paid on this job. Remove those payments first, or close it instead of cancelling")
        if update.get("status") == "completed" and not (update.get("actual_completion") or existing.get("actual_completion")):
            update["actual_completion"] = today_ist().isoformat()
        for k in ("actual_completion", "expected_completion"):
            if k in update and to_day(update[k]) is None:
                raise HTTPException(status_code=400, detail="Enter a real date (YYYY-MM-DD)")
        exp, act = to_day(update.get("expected_completion") or existing.get("expected_completion")), to_day(update.get("actual_completion") or existing.get("actual_completion"))
        if exp and act:
            update["delay_days"] = max((act - exp).days, 0)
        update["updated_at"] = _now()
        await db.partner_assignments.update_one({"_id": oid}, {"$set": update})
        await create_audit_log(user["id"], user["name"], "update", "partner_assignment", assignment_id, _clean(existing), update)
        fresh = await db.partner_assignments.find_one({"_id": oid})
        # Rolling rating average on the partner record whenever a rating is (re)recorded
        if update.get("quality_rating") is not None:
            all_rated = await db.partner_assignments.find({"partner_id": existing["partner_id"], "quality_rating": {"$ne": None}}).to_list(2000)
            avg = round(sum(a["quality_rating"] for a in all_rated) / len(all_rated), 2) if all_rated else 0
            await db.partners.update_one({"_id": ObjectId(existing["partner_id"])}, {"$set": {"rating": avg}})
        return _clean(fresh)

    async def _pay(user, assignment: Dict[str, Any], amount: float, kind: str, mode: Any, day: Any, reference: str, notes: str, again: bool = False) -> Dict[str, Any]:
        """One payment to a subcontractor: on the job, and out of cash in hand or the bank."""
        from money import clean_day, clean_mode
        partner = await db.partners.find_one({"_id": ObjectId(assignment["partner_id"])}, {"name": 1}) if ObjectId.is_valid(str(assignment.get("partner_id"))) else None
        project = await db.projects.find_one({"_id": ObjectId(assignment["project_id"])}, {"reference_number": 1, "customer.name": 1, "location_id": 1}) if ObjectId.is_valid(str(assignment.get("project_id"))) else None
        aid, now = str(assignment["_id"]), _now()
        doc = {"partner_id": assignment["partner_id"], "assignment_id": aid, "date": clean_day(day, "The payment date"), "amount": round(amount, 2), "mode": clean_mode(mode, "bank"), "reference": reference or "",
               "type": kind, "notes": notes or "", "recorded_by": user["name"], "created_at": now}
        async with not_twice(db, f"pay:partner:{aid}:{doc['amount']}:{doc['mode']}:{doc['date']}:{kind}", "This payment", again=again):
            r = await db.partner_payments.insert_one(doc)
        who = (partner or {}).get("name") or "Subcontractor"
        what = {"advance": "advance", "milestone": "stage payment", "final": "final payment", "retention_release": "retention released"}.get(kind, "payment")
        # Same ledger the Accounts module uses for other payables — not a parallel system.
        await db.account_entries.insert_one({
            "entry_type": "partner_payment", "entry_date": doc["date"], "amount": doc["amount"], "paid_by": doc["mode"],
            "description": f"{who}: {what}" + (f", {(project.get('customer') or {}).get('name') or project.get('reference_number')}" if project else ""),
            "partner_id": assignment["partner_id"], "reference_id": str(r.inserted_id), "location_id": (project or {}).get("location_id"),
            "entered_by_id": user["id"], "entered_by": user.get("name", ""), "created_at": now, **({"repeat_ok": True} if again else {}),
        })
        return {**doc, "_id": r.inserted_id}

    async def _settle(assignment_id: str) -> Dict[str, Any]:
        """Keeps the job's own copy of its balance and its status in step with its payments (other screens and exports read them)."""
        a = await db.partner_assignments.find_one({"_id": ObjectId(assignment_id)})
        m = job_money(a, await db.partner_payments.find({"assignment_id": assignment_id}).to_list(None))
        upd: Dict[str, Any] = {"balance_due": m["balance_due"], "advance_paid": m["advance_paid"]}
        if a.get("status") not in ("cancelled",):
            if m["balance_due"] < 1 and a.get("actual_completion"):
                upd["status"] = "closed"
            elif a.get("status") == "closed" and m["balance_due"] >= 1:
                upd["status"] = "payment_pending"
        await db.partner_assignments.update_one({"_id": a["_id"]}, {"$set": upd})
        return {**a, **upd, **m}

    @router.post("/partners/assignments/{assignment_id}/release-retention")
    async def release_retention(assignment_id: str, request: Request, payload: RetentionRelease = Body(default=RetentionRelease())):
        """Pays out what was held back, once the plant is running: its commissioning date (or the net meter date) is on record."""
        user = await require_role("admin", "manager")(request)
        assignment = await db.partner_assignments.find_one({"_id": _id(assignment_id, "Assignment")})
        if not assignment:
            raise HTTPException(status_code=404, detail="Assignment not found")
        if assignment.get("retention_released"):
            raise HTTPException(status_code=400, detail="Retention already released for this assignment")
        if not _num(assignment.get("retention_held")):
            raise HTTPException(status_code=400, detail="No retention held on this assignment")
        sub = await db.subsidy_tracking.find_one({"project_id": assignment["project_id"]}) or {}
        project = await db.projects.find_one({"_id": ObjectId(assignment["project_id"])}) if ObjectId.is_valid(str(assignment.get("project_id"))) else None
        if not sub.get("net_meter_installation_date") and not (project and (project.get("commissioning_date") or installed_day(project))):
            raise HTTPException(status_code=400, detail="Retention can only be released after commissioning. Record the net meter installation date, or the project's commissioning date, first.")
        r = await db.partner_assignments.update_one({"_id": assignment["_id"], "retention_released": {"$ne": True}}, {"$set": {"retention_released": True, "retention_release_date": today_ist().isoformat()}})
        if r.matched_count == 0:
            raise HTTPException(status_code=400, detail="Retention already released for this assignment")
        amount = _num(assignment["retention_held"])
        try:
            await _pay(user, assignment, amount, "retention_release", payload.mode, payload.date, payload.reference or "", "Retention released after commissioning")
        except Exception:
            await db.partner_assignments.update_one({"_id": assignment["_id"]}, {"$set": {"retention_released": False, "retention_release_date": None}})
            raise
        await create_audit_log(user["id"], user["name"], "update", "partner_retention_release", assignment_id, None, {"amount": amount})
        return _clean(await _settle(assignment_id))

    # ── Payments ──
    @router.post("/partners/{partner_id}/payments")
    async def record_payment(partner_id: str, payload: PaymentCreate, request: Request):
        from money import clean_amount, money
        user = await require_role("admin", "manager")(request)
        if payload.type == "retention_release":
            raise HTTPException(status_code=400, detail="Use POST /partners/assignments/{id}/release-retention for retention payments")
        if payload.type not in ("advance", "milestone", "final"):
            raise HTTPException(status_code=400, detail="A payment is an advance, a stage payment or the final one")
        assignment = await db.partner_assignments.find_one({"_id": _id(payload.assignment_id, "Assignment")})
        if not assignment or assignment.get("partner_id") != partner_id:
            raise HTTPException(status_code=404, detail="Assignment not found for this partner")
        if assignment.get("status") == "cancelled":
            raise HTTPException(status_code=400, detail="This job was cancelled. Nothing is due on it")
        amount = clean_amount(payload.amount)
        m = job_money(assignment, await db.partner_payments.find({"assignment_id": payload.assignment_id}).to_list(None))
        if amount > m["payable_now"] + 1:
            raise HTTPException(status_code=400, detail=f"{money(amount)} is more than the {money(m['payable_now'])} that can be paid now" + (f" ({money(m['retention_open'])} is held back until commissioning)" if m["retention_open"] else ""))
        await twice.subcontractor(db, partner_id, amount, payload.date, payload.reference, payload.anyway)
        doc = await _pay(user, assignment, amount, payload.type, payload.mode, payload.date, payload.reference or "", payload.notes or "", payload.anyway)
        await _settle(payload.assignment_id)
        await create_audit_log(user["id"], user["name"], "create", "partner_payment", str(doc["_id"]), None, {k: v for k, v in doc.items() if k != "_id"})
        return _clean(doc)

    @router.post("/partners/payments/{payment_id}/void")
    async def void_partner_payment(payment_id: str, payload: PaymentVoidIn, request: Request):
        """A payment entered by mistake: crossed out on the job and taken out of Accounts."""
        user = await require_role("admin", "manager")(request)
        reason = payload.reason.strip()[:300]
        if not reason:
            raise HTTPException(status_code=400, detail="Say why this payment is being removed")
        p = await db.partner_payments.find_one({"_id": _id(payment_id, "Payment")})
        if not p or p.get("voided"):
            raise HTTPException(status_code=404, detail="Payment not found")
        await db.partner_payments.update_one({"_id": p["_id"]}, {"$set": {"voided": True, "voided_by": user["name"], "voided_at": _now(), "void_reason": reason}})
        gone = await db.account_entries.delete_one({"entry_type": "partner_payment", "reference_id": payment_id})
        if not gone.deleted_count:      # paid before entries carried the payment's id
            await db.account_entries.delete_one({"entry_type": "partner_payment", "amount": p.get("amount"), "created_at": p.get("created_at")})
        if p.get("type") == "retention_release":
            await db.partner_assignments.update_one({"_id": ObjectId(p["assignment_id"])}, {"$set": {"retention_released": False, "retention_release_date": None}})
        await _settle(p["assignment_id"])
        await create_audit_log(user["id"], user["name"], "delete", "partner_payment", payment_id, _clean(p), None, reason)
        return {"message": "Payment removed"}

    @router.get("/partners/{partner_id}/payments")
    async def list_payments(partner_id: str, request: Request, assignment_id: Optional[str] = None):
        await get_current_user(request)
        q: Dict[str, Any] = {"partner_id": partner_id}
        if assignment_id: q["assignment_id"] = assignment_id
        docs = await db.partner_payments.find(q).sort("date", -1).to_list(2000)
        return [_clean(d) for d in docs]

    @router.get("/partners/{partner_id}/scorecard")
    async def get_scorecard(partner_id: str, request: Request):
        await get_current_user(request)
        assignments = await db.partner_assignments.find({"partner_id": partner_id}).to_list(2000)
        completed_with_dates = [a for a in assignments if a.get("actual_completion") and a.get("expected_completion")]
        on_time = [a for a in completed_with_dates if a["actual_completion"] <= a["expected_completion"]]
        rated = [a.get("quality_rating") for a in assignments if a.get("quality_rating")]
        return {
            "on_time_rate": round(len(on_time) / len(completed_with_dates) * 100, 1) if completed_with_dates else None,
            "avg_quality_rating": round(sum(rated) / len(rated), 2) if rated else None,
            "active_jobs": sum(1 for a in assignments if a.get("status") in ("assigned", "in_progress", "payment_pending")),
            "total_value_handled": round(sum(a.get("gross_amount", 0) or 0 for a in assignments), 2),
        }

    # ── Speciality tag admin (Iter 47) ──
    # The tag list is stored in `speciality_tags`. Admin can add/rename/retire tags — the actual
    # values on partner records aren't rewritten when a tag is retired, only the filter dropdown loses it.
    @router.get("/partners/tags/all")
    async def list_speciality_tags(request: Request):
        await get_current_user(request)
        docs = await db.speciality_tags.find({"active": {"$ne": False}}).sort("tag", 1).to_list(500)
        return [{"id": str(d["_id"]), "tag": d["tag"]} for d in docs]

    @router.post("/partners/tags")
    async def add_speciality_tag(payload: SpecialityTag, request: Request):
        user = await require_role("admin")(request)
        tag = payload.tag.strip()
        if not tag:
            raise HTTPException(status_code=400, detail="Tag cannot be empty")
        existing = await db.speciality_tags.find_one({"tag": {"$regex": f"^{re.escape(tag)}$", "$options": "i"}})
        if existing:
            if not existing.get("active", True):
                await db.speciality_tags.update_one({"_id": existing["_id"]}, {"$set": {"active": True}})
                return {"id": str(existing["_id"]), "tag": existing["tag"]}
            raise HTTPException(status_code=400, detail="Tag already exists")
        res = await db.speciality_tags.insert_one({"tag": tag, "active": True, "created_at": _now(),
                                                     "created_by": user.get("name")})
        return {"id": str(res.inserted_id), "tag": tag}

    @router.put("/partners/tags/{tag_id}")
    async def rename_speciality_tag(tag_id: str, payload: SpecialityTag, request: Request):
        user = await require_role("admin")(request)
        try:
            oid = ObjectId(tag_id)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid tag id")
        existing = await db.speciality_tags.find_one({"_id": oid})
        if not existing:
            raise HTTPException(status_code=404, detail="Tag not found")
        new_tag = payload.tag.strip()
        old_tag = existing["tag"]
        await db.speciality_tags.update_one({"_id": oid}, {"$set": {"tag": new_tag}})
        # Also rename on every partner record that carries the old tag, so filters keep working.
        await db.partners.update_many({"specialities": old_tag}, {"$set": {"specialities.$": new_tag}})
        await create_audit_log(user["id"], user["name"], "update", "speciality_tag", tag_id, {"tag": old_tag}, {"tag": new_tag})
        return {"id": tag_id, "tag": new_tag}

    @router.delete("/partners/tags/{tag_id}")
    async def retire_speciality_tag(tag_id: str, request: Request):
        user = await require_role("admin")(request)
        try:
            oid = ObjectId(tag_id)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid tag id")
        await db.speciality_tags.update_one({"_id": oid}, {"$set": {"active": False}})
        await create_audit_log(user["id"], user["name"], "delete", "speciality_tag", tag_id)
        return {"message": "Tag retired"}

    return router
