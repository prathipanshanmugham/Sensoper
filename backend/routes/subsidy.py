"""Subsidy applications, project by project."""

from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core import check_module_permission, db, get_current_user, project_in_scope, role_ok
from dates import days_between, now_iso, to_day, today_ist
from locations import location_scope_filter
from project_numbers import _f, project_subsidy, subsidy_paid_to_us

router = APIRouter()
STUCK_DAYS = 60          # an application with no decision for longer than this


# ═══════════ SUBSIDY TRACKING (Iter 39 Change 2c) ═══════════

class SubsidyTracking(BaseModel):
    project_id: str
    scheme: Optional[str] = "pm_surya_ghar"    # pm_surya_ghar|pm_kusum_b|pm_kusum_c|state_scheme|none
    eligible_amount: Optional[float] = 0
    claimed_amount: Optional[float] = 0
    approved_amount: Optional[float] = 0
    disbursed_amount: Optional[float] = 0
    status: Optional[str] = "eligible"          # eligible|application_pending|applied|under_review|approved|disbursed|rejected|not_applicable
    application_number: Optional[str] = None
    application_date: Optional[str] = None
    approval_date: Optional[str] = None
    disbursement_date: Optional[str] = None
    discom_inspection_date: Optional[str] = None
    inspection_status: Optional[str] = None
    net_meter_installation_date: Optional[str] = None
    rejection_reason: Optional[str] = None
    documents: Optional[List[str]] = []
    notes: Optional[str] = None


@router.get("/subsidy/tracking/{project_id}")
async def get_subsidy_tracking(project_id: str, request: Request):
    user = await get_current_user(request)
    project = await project_in_scope(user, project_id)
    quoted = {"quoted_amount": project_subsidy(project), "paid_to": "company" if subsidy_paid_to_us(project) else "customer"}      # what the quotation promised, and who gets it
    doc = await db.subsidy_tracking.find_one({"project_id": project_id})
    if not doc:
        return {"project_id": project_id, "status": "not_started", **quoted}
    both = to_day(doc.get("application_date")) and to_day(doc.get("disbursement_date"))
    return {**quoted, **{k: v for k, v in doc.items() if k != "_id"}, "days_to_disburse": max(days_between(doc["application_date"], doc["disbursement_date"]), 0) if both else None}


DATE_OF = {"applied": "application_date", "approved": "approval_date", "disbursed": "disbursement_date"}


def _filled(project: Dict[str, Any], old: Dict[str, Any], body: Dict[str, Any]) -> Dict[str, Any]:
    """What a one-tap step leaves out: its date (today) and its amount (what was approved, claimed or quoted before). Without
    this a subsidy marked as paid counted as ₹0 in every report."""
    st, new = body.get("status"), dict(body)

    def have(k):
        return new[k] if new.get(k) not in (None, "") else old.get(k)
    amount = _f(have("eligible_amount")) or project_subsidy(project)
    steps = {"claimed_amount": ("applied", "under_review", "approved", "disbursed"), "approved_amount": ("approved", "disbursed"), "disbursed_amount": ("disbursed",)}
    if amount and have("eligible_amount") in (None, "", 0):
        new["eligible_amount"] = amount
    for k, when in steps.items():
        if st in when and body.get(k) is None and not _f(old.get(k)) and amount:
            new[k] = amount
        amount = _f(have(k)) or amount
    if st in DATE_OF and not have(DATE_OF[st]):
        new[DATE_OF[st]] = today_ist().isoformat()
    return new


@router.post("/subsidy/tracking")
async def upsert_subsidy_tracking(payload: SubsidyTracking, request: Request):
    user = await get_current_user(request)
    # The subsidy card sits on the project page: changing it is changing the project (Permissions → Projects, edit),
    # on a project this login can see — its branch, and for staff their own projects, as on the project page
    if user["role"] != "admin" and not await check_module_permission(user, "module_projects", "edit"):
        raise HTTPException(status_code=403, detail="Your role can’t change projects. An admin can change this in Settings → Permissions.")
    if not payload.project_id:
        raise HTTPException(status_code=400, detail="Say which project this subsidy belongs to")
    project = await project_in_scope(user, payload.project_id)
    if user["role"] == "staff" and project.get("created_by") != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    body = payload.model_dump(exclude_unset=True)
    for k in ("eligible_amount", "claimed_amount", "approved_amount", "disbursed_amount"):
        if body.get(k) is not None and not 0 <= _f(body[k]) <= 1e10:
            raise HTTPException(status_code=400, detail=f"{k.replace('_', ' ').capitalize()}: enter an amount, 0 or more")
    for k in ("application_date", "approval_date", "disbursement_date", "discom_inspection_date", "net_meter_installation_date"):
        if body.get(k) and to_day(body[k]) is None:
            raise HTTPException(status_code=400, detail=f"{k.replace('_', ' ').capitalize()}: enter it as YYYY-MM-DD")
    body = _filled(project, await db.subsidy_tracking.find_one({"project_id": payload.project_id}) or {}, body)
    body["updated_at"] = now_iso()
    body["updated_by"] = user.get("id")
    await db.subsidy_tracking.update_one(
        {"project_id": payload.project_id},
        {"$set": body, "$setOnInsert": {"created_at": body["updated_at"]}},
        upsert=True,
    )
    return {"message": "saved"}


@router.get("/subsidy/analytics")
async def subsidy_analytics(request: Request):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin", "manager"):
        raise HTTPException(403, "Forbidden")
    names = {str(p["_id"]): (p.get("customer") or {}).get("name") or p.get("reference_number") async for p in
             db.projects.find({**location_scope_filter(user), "deleted_at": {"$exists": False}}, {"customer.name": 1, "reference_number": 1})}
    docs = [d for d in await db.subsidy_tracking.find({}).to_list(None) if str(d.get("project_id")) in names]
    money = lambda k: round(sum(_f(d.get(k)) for d in docs), 2)  # noqa: E731
    eligible, disbursed = money("eligible_amount"), money("disbursed_amount")
    by_scheme, by_status, reasons = defaultdict(float), Counter(), Counter()
    stuck, days = [], []
    for d in docs:
        st = d.get("status") or "eligible"
        by_scheme[d.get("scheme") or "unknown"] += _f(d.get("disbursed_amount"))
        by_status[st] += 1
        if st == "rejected":
            reasons[" ".join(str(d.get("rejection_reason") or "Not said").split()).capitalize()] += 1
        waited = days_between(d.get("application_date"), today_ist()) if st in ("applied", "under_review") else 0
        if waited > STUCK_DAYS:
            stuck.append({"project_id": d.get("project_id"), "customer": names[str(d["project_id"])], "status": st, "days": waited, "amount": _f(d.get("claimed_amount")) or _f(d.get("eligible_amount"))})
        if to_day(d.get("application_date")) and to_day(d.get("disbursement_date")):
            days.append(max(days_between(d["application_date"], d["disbursement_date"]), 0))
    return {
        "total_eligible": eligible, "total_claimed": money("claimed_amount"), "total_approved": money("approved_amount"), "total_disbursed": disbursed,
        "by_scheme": dict(by_scheme), "by_status": dict(by_status), "stuck_applications": sorted(stuck, key=lambda r: -r["days"])[:50],
        "rejection_count": by_status["rejected"], "rejection_reasons": [{"reason": k, "count": n} for k, n in reasons.most_common(20)],
        "avg_days_to_disburse": round(sum(days) / len(days), 1) if days else None, "conversion_pct": round(disbursed / eligible * 100, 1) if eligible else 0, "count": len(docs),
    }
