"""A project's life: draft → submitted → approved → completed (or rejected, and back to draft to be corrected).

Every way of changing the status goes through move(), so the dates the reports read are always set, an order without a price or
a GST rate can't slip through, and a project with a GST invoice or money on it can't quietly stop being an order."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException

from dates import now_iso
from money import money, paid_by_project
from project_numbers import WON, _f, estimate_profit, package_price, price_of, price_problems, project_kw, project_price, project_system_type

LABEL = {"draft": "Draft", "submitted": "Waiting for approval", "approved": "Approved", "rejected": "Rejected", "completed": "Completed"}


async def live_invoice(db, project_id: str) -> Optional[Dict[str, Any]]:
    """The project's GST invoice, if one was made and not cancelled."""
    return await db.project_invoices.find_one({"project_id": str(project_id), "invoice_number": {"$exists": True}, "status": {"$ne": "cancelled"}})


async def received(db, project_id: str) -> float:
    got = (await paid_by_project(db, [str(project_id)])).get(str(project_id)) or {}
    return round(sum(got.values()), 2)


async def holds_records(db, project_id: str) -> List[str]:
    """What would be lost or left hanging if the project went away."""
    out = []
    inv = await live_invoice(db, project_id)
    if inv:
        out.append(f"GST invoice {inv['invoice_number']}")
    got = await received(db, project_id)
    if got:
        out.append(f"{money(got)} received")
    return out


async def move(db, user: Dict[str, Any], project: Dict[str, Any], to: str, reason: str = "", extra: Optional[Dict[str, Any]] = None, anyway: bool = False) -> Dict[str, Any]:
    """Moves the project to a status and returns what was written. `anyway` lets an admin approve one with an open question about
    its price (it is noted in the history)."""
    old = project.get("status") or "draft"
    if to not in LABEL:
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of: {', '.join(LABEL)}")
    if to == old:
        raise HTTPException(status_code=400, detail=f"This project is already {LABEL[to].lower()}")
    pid, now = str(project["_id"]), now_iso()
    problems = price_problems(project) if to in WON and old not in WON else []
    if problems and not (anyway and user.get("role") == "admin"):
        raise HTTPException(status_code=400, detail=" ".join(problems) + (" Correct it first." if user.get("role") != "admin" else " Correct it first, or approve it anyway."))
    if to == "submitted" and len(re.sub(r"\D", "", str((project.get("customer") or {}).get("phone") or ""))) < 6:
        raise HTTPException(status_code=400, detail="Enter the customer's phone number first")
    if old in WON and to not in WON:
        inv = await live_invoice(db, pid)
        if inv:
            raise HTTPException(status_code=400, detail=f"GST invoice {inv['invoice_number']} was made for this project. Cancel the invoice first")
        got = await received(db, pid)
        if got and to == "rejected":
            raise HTTPException(status_code=400, detail=f"{money(got)} was received on this project. Remove or move the payments first")

    upd: Dict[str, Any] = {"status": to, "updated_at": now, **(extra or {})}
    gone: Dict[str, str] = {}
    if to == "submitted":
        upd["submitted_at"] = now
        gone["rejection_reason"] = ""
        if not project.get("terms_id") or project.get("terms_auto"):          # nobody chose: the ones in use today go on it and stay, whatever is written later
            t = await db.terms_conditions.find_one({"is_active": True, "language": "en", "category": {"$in": ["quotation", None, ""]}}, {"_id": 1})
            if t:
                upd.update({"terms_id": str(t["_id"]), "terms_auto": True})
    elif to == "approved":
        upd.setdefault("won_at", project.get("won_at") or project.get("approved_at") or now)      # the first approval is when the order was won
        if old != "completed":
            upd.update({"approved_by": user["id"], "approved_by_name": user["name"], "approved_at": now})
        gone.update({"rejection_reason": "", "reapproval_reason": "", **({"completed_at": ""} if old == "completed" else {})})
    elif to == "completed":
        upd.setdefault("completed_at", now)
        upd.setdefault("won_at", project.get("won_at") or project.get("approved_at") or now)
        if not project.get("approved_at"):
            upd.update({"approved_by": user["id"], "approved_by_name": user["name"], "approved_at": now})
    elif to == "rejected":
        upd.update({"rejected_by": user["id"], "rejected_by_name": user["name"], "rejected_at": now, "rejection_reason": reason or "No reason provided"})
        gone["won_at"] = ""
    elif to == "draft" and old == "completed":
        gone["completed_at"] = ""
    note = {"from": old, "to": to, "at": now, "by": user["name"], **({"reason": reason} if reason else {}), **({"approved_anyway": problems} if problems else {})}
    r = await db.projects.update_one({"_id": project["_id"], "status": project.get("status")}, {"$set": upd, **({"$unset": gone} if gone else {}), "$push": {"status_history": note}})
    if r.matched_count == 0:
        raise HTTPException(status_code=409, detail="Someone else just changed this project. Reload the page")
    from crm import follow_project          # the lead it came from moves with it
    await follow_project(db, project, to, project_price(project), user.get("name") or "Sensoper")
    return upd


# ───────────── does an edit need a fresh yes? ─────────────
def what_changed(before: Dict[str, Any], after: Dict[str, Any]) -> List[str]:
    """The changes to an approved order that the approver would want to know about, in words. Corrections to the address, phone or
    notes don't count."""
    out = []
    a, b = project_price(before), project_price(after)
    if abs(a - b) >= 1:
        out.append(f"price {money(a)} → {money(b)}")
    pa, pb = estimate_profit(before.get("cost_estimation") or {}, True if package_price(before) else None), estimate_profit(after.get("cost_estimation") or {}, True if package_price(after) else None)
    if not out and pa["known"] and pa["profit"] - pb["profit"] >= 1:
        out.append(f"profit {money(pa['profit'])} → {money(pb['profit'])}")
    ka, kb = project_kw(before), project_kw(after)
    if abs(ka - kb) >= 0.01:
        out.append(f"size {ka:g} kW → {kb:g} kW")
    if project_system_type(before) != project_system_type(after):
        out.append(f"type {project_system_type(before)} → {project_system_type(after)}")
    key = lambda p: sorted((str(i.get("name")), _f(i.get("quantity"))) for i in p.get("selected_items") or [])     # noqa: E731
    if key(before) != key(after):
        out.append("the list of materials")
    return out


async def check_invoiced(db, project: Dict[str, Any], new_estimate: Dict[str, Any]) -> None:
    """A price can't drift away from an invoice that was already made."""
    if abs(price_of(project.get("cost_estimation") or {}) - price_of(new_estimate)) < 1:
        return
    inv = await live_invoice(db, str(project["_id"]))
    if inv:
        raise HTTPException(status_code=400, detail=f"GST invoice {inv['invoice_number']} was made at the old price. Cancel the invoice first, then change the price and invoice again")


async def find(db, project_id: str) -> Dict[str, Any]:
    p = await db.projects.find_one({"_id": ObjectId(str(project_id)), "deleted_at": {"$exists": False}}) if ObjectId.is_valid(str(project_id)) else None
    if not p:
        raise HTTPException(status_code=404, detail="Project not found")
    return p
