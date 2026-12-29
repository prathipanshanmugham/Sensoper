"""Match with Odoo: the comparison, what people decide about a difference, and the switch that counts Odoo's money here. See odoo_match.py."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import money
import odoo_match
from core import check_module_permission, create_audit_log, db, get_current_user, require_role
from dates import now_iso, to_day, today_ist
from guard import oid
from locations import location_allowed
from money_moves import pay_amc, pay_credit, pay_project
from project_numbers import _f

router = APIRouter()


class DecideIn(BaseModel):
    odoo: Optional[str] = Field(None, max_length=80)          # the id of Odoo's side (bill:12, pay:7 …)
    here: Optional[str] = Field(None, max_length=80)          # the id of ours (sale:…, credit:…, in:…)
    say: str                                                   # same | not_same | fine | undo
    note: Optional[str] = Field("", max_length=300)


class SettingsIn(BaseModel):
    count: Optional[bool] = None
    start: Optional[str] = None


class RecordIn(BaseModel):
    payment: int                                               # the Odoo payment
    here: str                                                  # our bill it pays: sale:… | project:… | credit:… | amc:…


class AddIn(BaseModel):
    bill: int                                                  # the Odoo invoice


async def _user(request: Request, action: str = "view") -> Dict[str, Any]:
    user = await get_current_user(request)
    if not await check_module_permission(user, "module_credits", action):
        raise HTTPException(status_code=403, detail="You can't change the accounts" if action != "view" else "You can't see the accounts")
    return user


def _seen(user: Dict[str, Any], r: Dict[str, Any]) -> bool:
    return all(location_allowed(user, (r.get(k) or {}).get("location_id")) for k in ("odoo", "here"))


@router.get("/odoo-match")
async def look(request: Request, section: Optional[str] = None, start: Optional[str] = None):
    """Every section's counts, and the rows of one of them (or of all with section=all)."""
    user = await _user(request)
    s = await odoo_match.settings(db)
    if start and not to_day(start):
        raise HTTPException(status_code=400, detail="Pick a real date")
    start = start or s["from"]
    rows = {k: [r for r in v if _seen(user, r)] for k, v in (await odoo_match.compare(db, start)).items()}
    show = {k: v for k, v in rows.items() if section in (k, "all")}
    boss = user["role"] == "admin"
    return {"settings": {**s, "from": start}, "sections": [{"key": k, "label": label, "on": k in rows, **(odoo_match.summary(rows[k]) if k in rows else {})} for k, label in odoo_match.SECTIONS.items()], "rows": show,
            "glance": await odoo_match.glance(db, start) if boss else None, "checked": (await odoo_match.last_run(db) or {}).get("at")}


@router.put("/odoo-match/settings")
async def change(body: SettingsIn, request: Request):
    """The day the comparison starts, and whether what is only in Odoo counts in Accounts here (admins)."""
    user = await require_role("admin")(request)
    upd: Dict[str, Any] = {}
    if body.start is not None:
        d = to_day(body.start)
        if not d or d > today_ist():
            raise HTTPException(status_code=400, detail="Pick a day in the past")
        upd["match_from"] = d.isoformat()
    if body.count is not None:
        upd["count_books"] = body.count
    if upd:
        await db.odoo_settings.update_one({"_id": "main"}, {"$set": upd}, upsert=True)
        await create_audit_log(user["id"], user["name"], "update", "odoo_match", "settings", None, upd)
    return await odoo_match.settings(db)


@router.post("/odoo-match/decide")
async def decide(body: DecideIn, request: Request):
    """same: these two are one. not_same: they aren't. fine: a difference that is right as it is. undo: forget what was said."""
    user = await _user(request, "edit")
    if body.say not in ("same", "not_same", "fine", "undo") or not (body.odoo or body.here) or (body.say in ("same", "not_same") and not (body.odoo and body.here)):
        raise HTTPException(status_code=400, detail="Say which two records you mean")
    q = {"odoo": body.odoo or "", "here": body.here or ""}
    if body.say == "undo":
        gone = await db.odoo_links.delete_many(q)
        return {"message": "Undone" if gone.deleted_count else "Nothing to undo"}
    if body.say == "same":          # one record is one other record
        await db.odoo_links.delete_many({"say": "same", "$or": [{"odoo": q["odoo"]}, {"here": q["here"]}]})
    await db.odoo_links.update_one(q, {"$set": {**q, "say": body.say, "note": (body.note or "").strip(), "by": user.get("name"), "at": now_iso()}}, upsert=True)
    await create_audit_log(user["id"], user["name"], f"odoo_{body.say}", "odoo_match", q["odoo"] or q["here"], None, {**q, "note": body.note})
    return {"message": {"same": "Matched", "not_same": "Kept apart", "fine": "Left as it is"}[body.say]}


@router.post("/odoo-match/add-due")
async def add_due(body: AddIn, request: Request):
    """An invoice that is only in Odoo becomes a customer due here, with what was paid on it in Odoo so far."""
    user = await _user(request, "create")
    b = await db.odoo_bills.find_one({"odoo.id": body.bill, "kind": "invoice", "state": "posted"})
    if not b or not location_allowed(user, b.get("location_id")):
        raise HTTPException(status_code=404, detail="That invoice isn't in Odoo any more. Sync again")
    key = f"bill:{body.bill}"
    rows = (await odoo_match.compare(db, b["day"], ("sales",))).get("sales", [])
    if not any(r["odoo"] and r["odoo"]["id"] == key and r["state"] in ("only_odoo", "order") for r in rows):
        raise HTTPException(status_code=409, detail="This invoice is here already. Reload the page")
    now = now_iso()
    left = round(_f(b["left"]), 2)
    doc = {"customer_name": b["partner"], "customer_phone": b.get("phone") or "", "invoice_ref": b.get("number") or "", "total_amount": b["total"], "paid_amount": b["paid"], "amount_paid": b["paid"], "balance": left, "bill_date": b["day"],
           "due_date": b.get("due_on") or "", "status": "open" if left >= 1 else "closed", "notes": "From Odoo", "location_id": b.get("location_id"), "created_by": user["id"], "created_by_name": user["name"], "created_at": now, "odoo_bill_id": body.bill}
    r = await db.customer_credits.insert_one(doc)
    await db.odoo_links.update_one({"odoo": key, "here": f"credit:{r.inserted_id}"}, {"$set": {"say": "same", "by": user["name"], "at": now, "note": ""}}, upsert=True)
    await create_audit_log(user["id"], user["name"], "create", "customer_credit", str(r.inserted_id), None, {k: doc[k] for k in ("customer_name", "invoice_ref", "total_amount", "balance")}, "From Odoo")
    return {"id": str(r.inserted_id), "message": f"{b['partner']} owes {money.money(left)} here now"}


@router.post("/odoo-match/record-payment")
async def record_payment(body: RecordIn, request: Request):
    """A payment entered in Odoo, on a bill that is here too: recorded on our bill, on the day it was paid."""
    user = await _user(request, "create")
    p = await db.odoo_payments.find_one({"odoo.id": body.payment, "way": "in", "done": True})
    kind, _, id_ = body.here.partition(":")
    coll = {"sale": db.sales, "project": db.projects, "credit": db.customer_credits, "amc": db.amc_contracts}.get(kind)
    if not p or coll is None:
        raise HTTPException(status_code=404, detail="That payment isn't in Odoo any more. Sync again")
    target = await coll.find_one({"_id": oid(id_, "That bill")})
    if not target or not location_allowed(user, target.get("location_id")):
        raise HTTPException(status_code=404, detail="That bill was not found")
    if await db.payments.find_one({"odoo_payment": body.payment, "voided": {"$ne": True}}, {"_id": 1}) or await db.credit_payments.find_one({"odoo_payment": body.payment, "voided": {"$ne": True}}, {"_id": 1}) \
            or await db.sales.find_one({"payments": {"$elemMatch": {"odoo_payment": body.payment, "voided": {"$ne": True}}}}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="This payment is recorded here already")
    args = (p["amount"], p.get("wallet") or "bank", p["day"], p.get("ref") or p.get("number") or "", f"From Odoo, {p.get('number') or ''}".strip(", "))
    extra = {"odoo_payment": body.payment}
    if kind == "credit":
        out = await pay_credit(db, user, target, *args, **extra)
    elif kind == "project":
        out = await pay_project(db, user, target, *args, **extra)
    elif kind == "amc":
        out = await pay_amc(db, user, target, *args, **extra)
    else:
        from sales import record_sale_payment
        done = await record_sale_payment(db, target, {"amount": args[0], "mode": args[1], "paid_on": args[2], "reference": args[3], "notes": args[4], "received_by": user["id"], "received_by_name": user["name"], **extra})
        out = {"id": done["id"], "balance": done["balance_due"]}
    return {**out, "message": f"{money.money(p['amount'])} recorded" + (f": {money.money(out['balance'])} still due" if _f(out.get("balance")) >= 1 else ". Nothing left to pay")}
