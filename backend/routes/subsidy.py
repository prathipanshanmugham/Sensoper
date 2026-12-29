"""Subsidy and net meter papers, project by project. The steps are in paperwork.py."""

from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import paperwork
from core import check_module_permission, create_audit_log, db, get_current_user, project_in_scope, require_role, role_ok
from dates import days_between, fy_start, now_iso, to_day, today_ist
from guard import oid
from locations import location_scope_filter
from money import clean_mode
from money_moves import pay_project
from project_numbers import WON, _f, project_subsidy, subsidy_paid_to_us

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
    track: Optional[str] = None                 # home | meter | pump | none; left out = worked out from the project
    feasibility_date: Optional[str] = None
    meter_application_date: Optional[str] = None
    commissioned_on: Optional[str] = None
    claim_date: Optional[str] = None
    owner_id: Optional[str] = None              # who looks after the papers


class StepIn(BaseModel):
    project_id: str
    step: str
    day: Optional[str] = None                   # today when left out
    undo: bool = False
    application_number: Optional[str] = Field(None, max_length=60)
    amount: Optional[float] = None              # approved / received
    record_payment: bool = False                # received and paid to us: put it in the accounts too
    mode: str = "bank"
    note: Optional[str] = Field("", max_length=500)


class NoteIn(BaseModel):
    project_id: str
    note: Optional[str] = Field("", max_length=500)
    look_on: Optional[str] = None               # look at it again on this day; "" = no day
    rejected: bool = False


class PaperSettingsIn(BaseModel):
    days: Dict[str, int] = {}
    owner_id: Optional[str] = None


@router.get("/subsidy/tracking/{project_id}")
async def get_subsidy_tracking(project_id: str, request: Request):
    user = await get_current_user(request)
    project = await project_in_scope(user, project_id)
    doc = await paperwork.record(db, project_id)
    quoted = {"quoted_amount": project_subsidy(project), "paid_to": "company" if subsidy_paid_to_us(project) else "customer",      # what the quotation promised, and who gets it
              "paper": {**paperwork.look(project, doc, await paperwork.settings(db)), "who_label": paperwork.WHO, "won": project.get("status") in WON}}
    if not doc:
        return {"project_id": project_id, "status": "not_started", **quoted}
    both = to_day((doc or {}).get("application_date")) and to_day(doc.get("disbursement_date"))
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


async def _may_change(request: Request, project_id: str) -> tuple:
    """(user, project). The papers belong to the project: changing them is changing the project (Permissions → Projects, edit), on a
    project this login can see — its branch, and for staff the ones they made or whose papers they look after."""
    user = await get_current_user(request)
    if user["role"] != "admin" and not await check_module_permission(user, "module_projects", "edit"):
        raise HTTPException(status_code=403, detail="Your role can’t change projects. An admin can change this in Settings → Permissions.")
    if not project_id:
        raise HTTPException(status_code=400, detail="Say which project this belongs to")
    project = await project_in_scope(user, project_id)
    if user["role"] == "staff" and project.get("created_by") != user["id"]:
        doc = await db.subsidy_tracking.find_one({"project_id": project_id}, {"owner_id": 1}) or {}
        if (doc.get("owner_id") or (await paperwork.settings(db))["owner_id"]) != user["id"]:
            raise HTTPException(status_code=403, detail="Access denied")
    return user, project


async def _save(project_id: str, user: Dict[str, Any], upd: Dict[str, Any], line: Optional[str] = None) -> Dict[str, Any]:
    now = now_iso()
    upd = {**upd, "updated_at": now, "updated_by": user.get("id")}
    old = await db.subsidy_tracking.find_one({"project_id": project_id}) or {}
    upd.setdefault("status", paperwork.status_of({**old, **upd}))
    await db.subsidy_tracking.update_one({"project_id": project_id}, {"$set": upd, "$setOnInsert": {"created_at": now}, **({"$push": {"log": paperwork.log_line(user, line)}} if line else {})}, upsert=True)
    return await paperwork.record(db, project_id)


@router.get("/subsidy/board")
async def papers_board(request: Request, location_id: Optional[str] = None):
    """Subsidy and net meter of every won project: the step it is at, whose turn it is, and what waits too long."""
    user = await get_current_user(request)
    query: Dict[str, Any] = location_scope_filter(user, location_id)
    s = await paperwork.settings(db)
    if user["role"] == "staff" and s["owner_id"] != user["id"]:
        mine = [ObjectId(d["project_id"]) async for d in db.subsidy_tracking.find({"owner_id": user["id"]}, {"project_id": 1}) if ObjectId.is_valid(d["project_id"])]
        query = {**query, "$or": [{"created_by": user["id"]}, {"_id": {"$in": mine}}]}
    rows = await paperwork.board(db, query)
    return {"rows": rows, "summary": paperwork.summary(rows, fy_start(today_ist()).isoformat()), "who": paperwork.WHO, "settings": s, "steps": [{"key": k, "label": v[2], "who": v[3]} for k, v in paperwork.STEPS.items()], "can_edit": user["role"] == "admin" or await check_module_permission(user, "module_projects", "edit")}


@router.post("/subsidy/step")
async def do_step(body: StepIn, request: Request):
    """One step is done (or wasn't after all). Its date, the application number or the amount go with it."""
    user, project = await _may_change(request, body.project_id)
    old = await db.subsidy_tracking.find_one({"project_id": body.project_id}) or {}
    track = paperwork.track_of(project, old)
    if body.step not in paperwork.TRACKS[track][1] or not paperwork.STEPS[body.step][0]:
        raise HTTPException(status_code=400, detail="This project doesn't have that step" if body.step != "installed" else "Mark the project as finished; that is this step")
    field, label = paperwork.STEPS[body.step][:2]
    if body.undo:
        doc = await _save(body.project_id, user, {field: None, **({"disbursed_amount": None} if body.step == "received" else {}), **({"diary_off": True} if body.step == "meter_applied" else {})}, f"Not done after all: {label.lower()}")
        return {"message": "Taken back", "paper": paperwork.look(project, doc, await paperwork.settings(db))}
    day = to_day(body.day) if body.day else today_ist()
    if not day or day > today_ist():
        raise HTTPException(status_code=400, detail="Pick the day it was done, today or earlier")
    if body.amount is not None and not 0 <= _f(body.amount) <= 1e10:
        raise HTTPException(status_code=400, detail="Enter an amount, 0 or more")
    amount = _f(body.amount) or _f(old.get("disbursed_amount") if body.step == "received" else 0) or _f(old.get("approved_amount")) or _f(old.get("claimed_amount")) or _f(old.get("eligible_amount")) or project_subsidy(project)
    upd: Dict[str, Any] = {field: day.isoformat(), "look_on": None, "status": None}
    if body.application_number is not None and body.application_number.strip():
        upd["application_number"] = body.application_number.strip()
    if track != "meter" and amount:
        upd |= {"eligible_amount": _f(old.get("eligible_amount")) or project_subsidy(project) or amount}
        upd |= {"claimed_amount": _f(old.get("claimed_amount")) or amount} if body.step in ("applied", "requested") else {}
        upd |= {"approved_amount": amount} if body.step in ("approved", "sanctioned") else {}
        upd |= {"disbursed_amount": amount, "approved_amount": _f(old.get("approved_amount")) or amount} if body.step == "received" else {}
    paid = None
    if body.step == "received" and body.record_payment and subsidy_paid_to_us(project):
        paid = await pay_project(db, user, project, amount, clean_mode(body.mode, "bank"), day.isoformat(), "", "Subsidy", payer="subsidy")
    upd["status"] = paperwork.status_of({**old, **upd, "status": None})
    doc = await _save(body.project_id, user, upd, ". ".join(x for x in (label, (body.note or "").strip()) if x))
    return {"message": f"{label}, {day.strftime('%d %b')}" + (". Added to the accounts" if paid else ""), "paper": paperwork.look(project, doc, await paperwork.settings(db))}


@router.post("/subsidy/note")
async def add_note(body: NoteIn, request: Request):
    """What the EB or the portal said, and when to look at it again. `rejected`: the application was refused."""
    user, project = await _may_change(request, body.project_id)
    note = (body.note or "").strip()
    given = body.model_fields_set
    if body.look_on and (not to_day(body.look_on) or to_day(body.look_on) < today_ist()):
        raise HTTPException(status_code=400, detail="Pick a day from today on")
    if body.rejected and not note:
        raise HTTPException(status_code=400, detail="Say what reason they gave")
    if not note and "look_on" not in given:
        raise HTTPException(status_code=400, detail="Write what happened")
    upd: Dict[str, Any] = {"look_on": body.look_on or None} if "look_on" in given else {}
    if body.rejected:
        upd |= {"status": "rejected", "rejection_reason": note, "rejected_on": today_ist().isoformat(), "application_date": None, "look_on": None}
    doc = await _save(body.project_id, user, upd, f"Rejected: {note}" if body.rejected else note or f"Look again on {body.look_on}")
    return {"message": "Marked as rejected" if body.rejected else "Saved", "paper": paperwork.look(project, doc, await paperwork.settings(db))}


@router.put("/subsidy/settings")
async def paper_settings(body: PaperSettingsIn, request: Request):
    """How many days each step may take, and who looks after the papers when a project doesn't say (admins)."""
    user = await require_role("admin")(request)
    days = {k: int(v) for k, v in body.days.items() if k in paperwork.STEPS and 1 <= int(v) <= 365}
    upd: Dict[str, Any] = {f"days.{k}": v for k, v in days.items()}
    if "owner_id" in body.model_fields_set:
        upd |= await _owner(body.owner_id)
    if upd:
        await db.paperwork_settings.update_one({"_id": "main"}, {"$set": upd}, upsert=True)
        await create_audit_log(user["id"], user["name"], "update", "paperwork_settings", "main", None, upd)
    return await paperwork.settings(db)


async def _owner(uid: Optional[str]) -> Dict[str, Any]:
    if not uid:
        return {"owner_id": None, "owner_name": None}
    u = await db.users.find_one({"_id": oid(uid, "Person"), "active": {"$ne": False}}, {"name": 1})
    if not u:
        raise HTTPException(status_code=404, detail="That person was not found")
    return {"owner_id": uid, "owner_name": u.get("name")}


@router.post("/subsidy/tracking")
async def upsert_subsidy_tracking(payload: SubsidyTracking, request: Request):
    user, project = await _may_change(request, payload.project_id)
    body = payload.model_dump(exclude_unset=True)
    for k in ("eligible_amount", "claimed_amount", "approved_amount", "disbursed_amount"):
        if body.get(k) is not None and not 0 <= _f(body[k]) <= 1e10:
            raise HTTPException(status_code=400, detail=f"{k.replace('_', ' ').capitalize()}: enter an amount, 0 or more")
    for k in paperwork.DATES:
        if body.get(k) and to_day(body[k]) is None:
            raise HTTPException(status_code=400, detail=f"{k.replace('_', ' ').capitalize()}: enter it as YYYY-MM-DD")
    if body.get("track") not in (None, "", *paperwork.TRACKS):
        raise HTTPException(status_code=400, detail="Pick which papers this project needs")
    if "owner_id" in body:
        body |= await _owner(body["owner_id"])
    old = await db.subsidy_tracking.find_one({"project_id": payload.project_id}) or {}
    if "status" in body or any(_f(body.get(k)) for k in ("eligible_amount", "claimed_amount", "approved_amount", "disbursed_amount")):
        body = _filled(project, old, body)
    elif any(k in body for k in paperwork.DATES):          # dates typed by hand: the stage follows them
        body["status"] = paperwork.status_of({**old, **body, "status": None if old.get("status") != "rejected" else "rejected"})
    await _save(payload.project_id, user, body)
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
