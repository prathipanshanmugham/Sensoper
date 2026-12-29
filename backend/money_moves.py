"""Recording money: a payment on a due (a customer credit, a direct sale, a project, a maintenance contract), undoing one that
was entered by mistake, and the small jobs around dues. What the figures add up to is worked out in money.py."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException

from business_numbers import amc_gst_pct, contract_value
from dates import ist_day, now_iso
from guard import not_twice
from money import CREDIT_OPEN, clean_amount, clean_day, clean_mode, credit_paid, mode_of, money, paid_by_contract, paid_by_project, pay_day
from project_numbers import _f, project_price, project_subsidy, subsidy_paid_to_us

DEAD_PROJECT = ("rejected",)


async def _log(db, user, action, entity, entity_id, old=None, new=None, details=None):
    from core import create_audit_log
    await create_audit_log(user.get("id"), user.get("name"), action, entity, str(entity_id), old, new, details)


def _too_much(amount: float, due: float, what: str) -> None:
    if amount > due + 1:
        raise HTTPException(status_code=400, detail=f"{money(amount)} is more than the {money(max(due, 0))} still due{what}")


# ───────────── customer credits ─────────────
async def pay_credit(db, user: Dict[str, Any], credit: Dict[str, Any], amount: Any, mode: Any = "cash", day: Any = None, reference: str = "", notes: str = "", repeat_ok: bool = False, **extra) -> Dict[str, Any]:
    """A payment on a customer due. A due that came from a direct sale is paid on the sale itself, so the two always agree."""
    amount, mode, day = clean_amount(amount), clean_mode(mode), clean_day(day, "The payment date")
    if credit.get("status") not in CREDIT_OPEN:
        raise HTTPException(status_code=400, detail=f"This due is already {str(credit.get('status') or 'closed').replace('_', ' ')}. Nothing is left to pay on it")
    if credit.get("reference_type") == "sale" and ObjectId.is_valid(str(credit.get("reference_id"))):
        sale = await db.sales.find_one({"_id": ObjectId(str(credit["reference_id"]))})
        if sale:
            from sales import record_sale_payment
            out = await record_sale_payment(db, sale, {"amount": amount, "mode": mode, "paid_on": day, "reference": reference or notes, "received_by": user.get("id"), "received_by_name": user.get("name"), "repeat_ok": repeat_ok, **extra})
            return {"id": out["id"], "balance": max(out["balance_due"], 0), "kind": "sale"}
    before = credit_paid(credit)
    _too_much(amount, round(_f(credit.get("total_amount")) - before, 2), "")
    paid = round(before + amount, 2)
    balance = round(max(_f(credit.get("total_amount")) - paid, 0), 2)
    now = now_iso()
    async with not_twice(db, f"pay:credit:{credit['_id']}:{amount}:{mode}:{day}", "This payment", again=repeat_ok):
        r = await db.customer_credits.update_one({"_id": credit["_id"], "amount_paid": credit.get("amount_paid"), "status": {"$in": list(CREDIT_OPEN)}},
                                                 {"$set": {"amount_paid": paid, "balance": balance, "status": "closed" if balance < 1 else "open", "updated_at": now,
                                                           **({"closed_at": now, "balance": 0} if balance < 1 else {})}})
        if not r.matched_count:
            raise HTTPException(status_code=409, detail="Someone else just changed this due. Reload the page and enter the payment again")
        doc = {"credit_id": str(credit["_id"]), "amount": amount, "payment_method": mode, "paid_on": day, "reference": reference or "", "notes": notes or "",
               "recorded_by": user.get("name"), "recorded_by_id": user.get("id"), "created_at": now, **({"repeat_ok": True} if repeat_ok else {}), **extra}
        new = await db.credit_payments.insert_one(doc)
    await _log(db, user, "payment_received", "customer_credit", credit["_id"], None, {k: doc[k] for k in ("amount", "payment_method", "paid_on", "reference")}, credit.get("customer_name"))
    return {"id": str(new.inserted_id), "balance": 0.0 if balance < 1 else balance, "kind": "credit"}


# ───────────── projects ─────────────
async def project_money(db, project: Dict[str, Any]) -> Dict[str, Any]:
    """Price, received and still due on a project, for its page and before a payment is accepted."""
    pid = str(project["_id"])
    got = (await paid_by_project(db, [pid])).get(pid) or {"customer": 0.0, "subsidy": 0.0}
    price = project_price(project)
    ours = round(min(project_subsidy(project), price), 2) if subsidy_paid_to_us(project) else 0.0
    customer = round(price - ours, 2)
    return {"price": price, "customer_total": customer, "customer_paid": round(got["customer"], 2), "customer_due": round(customer - got["customer"], 2),
            "subsidy_total": ours, "subsidy_paid": round(got["subsidy"], 2), "subsidy_due": round(ours - got["subsidy"], 2),
            "received": round(got["customer"] + got["subsidy"], 2), "due": round(price - got["customer"] - got["subsidy"], 2)}


async def pay_project(db, user: Dict[str, Any], project: Dict[str, Any], amount: Any, mode: Any = "cash", day: Any = None, reference: str = "", notes: str = "", payer: str = "customer",
                      **extra) -> Dict[str, Any]:
    amount, mode, day = clean_amount(amount), clean_mode(mode), clean_day(day, "The payment date")
    if project.get("status") in DEAD_PROJECT:
        raise HTTPException(status_code=400, detail="This quotation was rejected. Reopen it before entering a payment")
    m = await project_money(db, project)
    payer = "subsidy" if payer == "subsidy" else "customer"
    if payer == "subsidy" and m["subsidy_total"] <= 0:
        raise HTTPException(status_code=400, detail="This project's subsidy is paid to the customer, not to us. Enter what the customer paid")
    if m["price"] > 0:       # before the price is worked out an advance can be any amount
        _too_much(amount, m["subsidy_due"] if payer == "subsidy" else m["customer_due"], " on this project")
    doc = {"project_id": str(project["_id"]), "amount": amount, "payment_method": mode, "paid_on": day, "reference": reference or "", "notes": notes or "", "payer": payer,
           "recorded_by": user.get("id"), "recorded_by_name": user.get("name"), "created_at": now_iso(), **extra}
    async with not_twice(db, f"pay:project:{doc['project_id']}:{amount}:{mode}:{day}:{payer}", "This payment", again=bool(extra.get("repeat_ok"))):
        r = await db.payments.insert_one(doc)
    await _log(db, user, "payment_received", "project", project["_id"], None, {k: doc[k] for k in ("amount", "payment_method", "paid_on", "reference", "payer")}, project.get("reference_number"))
    return {"id": str(r.inserted_id), "balance": round(max(m["due"] - amount, 0), 2), "kind": "project"}


# ───────────── maintenance contracts ─────────────
async def pay_amc(db, user: Dict[str, Any], contract: Dict[str, Any], amount: Any, mode: Any = "cash", day: Any = None, reference: str = "", notes: str = "", **extra) -> Dict[str, Any]:
    amount, mode, day = clean_amount(amount), clean_mode(mode), clean_day(day, "The payment date")
    if contract.get("status") == "cancelled":
        raise HTTPException(status_code=400, detail="This contract is cancelled. Nothing is due on it")
    cid = str(contract["_id"])
    total = contract_value(contract, await amc_gst_pct(db))["total"]
    paid = (await paid_by_contract(db, [cid])).get(cid, 0.0)
    if total > 0:
        _too_much(amount, round(total - paid, 2), " on this contract")
    doc = {"amc_contract_id": cid, "amount": amount, "payment_method": mode, "paid_on": day, "reference": reference or "", "notes": notes or "", "payer": "customer",
           "recorded_by": user.get("id"), "recorded_by_name": user.get("name"), "created_at": now_iso(), **extra}
    async with not_twice(db, f"pay:amc:{cid}:{amount}:{mode}:{day}", "This payment", again=bool(extra.get("repeat_ok"))):
        r = await db.payments.insert_one(doc)
    await _log(db, user, "payment_received", "amc_contract", cid, None, {k: doc[k] for k in ("amount", "payment_method", "paid_on", "reference")}, contract.get("contract_number"))
    return {"id": str(r.inserted_id), "balance": round(max(total - paid - amount, 0), 2), "kind": "amc"}


# ───────────── undo ─────────────
async def void_payment(db, user: Dict[str, Any], kind: str, id_: str, item: Optional[int], reason: str, in_scope) -> Dict[str, Any]:
    """A payment entered by mistake: it stays on record, crossed out, and no longer counts anywhere. `in_scope(location_id)`
    says whether this login may touch that branch."""
    reason = (reason or "").strip()[:300]
    if not reason:
        raise HTTPException(status_code=400, detail="Say why this payment is being removed")
    mark = {"voided": True, "voided_by": user.get("name"), "voided_at": now_iso(), "void_reason": reason}
    if not ObjectId.is_valid(str(id_)):
        raise HTTPException(status_code=404, detail="Payment not found")
    _id = ObjectId(str(id_))

    if kind in ("project", "amc"):
        p = await db.payments.find_one({"_id": _id})
        owner = None
        if p:
            coll, key = (db.amc_contracts, "amc_contract_id") if p.get("amc_contract_id") else (db.projects, "project_id")
            owner = await coll.find_one({"_id": ObjectId(str(p[key]))}, {"location_id": 1}) if ObjectId.is_valid(str(p.get(key))) else {}
        if not p or p.get("voided") or not in_scope((owner or {}).get("location_id")):
            raise HTTPException(status_code=404, detail="Payment not found")
        if await db.commission_links.find_one({"payment_id": str(_id)}, {"_id": 1}):
            raise HTTPException(status_code=400, detail="A sales commission was already approved on this payment. Remove it in Payroll → Commission first")
        await db.payments.update_one({"_id": _id}, {"$set": mark})
        amount = _f(p.get("amount"))
    elif kind == "credit":
        p = await db.credit_payments.find_one({"_id": _id})
        c = await db.customer_credits.find_one({"_id": ObjectId(str(p["credit_id"]))}) if p and ObjectId.is_valid(str(p.get("credit_id"))) else None
        if not p or p.get("voided") or not c or not in_scope(c.get("location_id")):
            raise HTTPException(status_code=404, detail="Payment not found")
        if c.get("reference_type") == "sale":
            raise HTTPException(status_code=400, detail="This payment belongs to a direct sale. Remove it on the sale")
        amount = _f(p.get("amount"))
        paid = round(max(credit_paid(c) - amount, 0), 2)
        r = await db.customer_credits.update_one({"_id": c["_id"], "amount_paid": c.get("amount_paid")},
                                                 {"$set": {"amount_paid": paid, "balance": round(_f(c.get("total_amount")) - paid, 2), "status": "open", "updated_at": now_iso()}, "$unset": {"closed_at": ""}})
        if not r.matched_count:
            raise HTTPException(status_code=409, detail="Someone else just changed this due. Reload the page and try again")
        await db.credit_payments.update_one({"_id": _id}, {"$set": mark})
    elif kind == "sale":
        s = await db.sales.find_one({"_id": _id})
        pays: List[Dict[str, Any]] = [dict(x) for x in (s or {}).get("payments") or []]
        if not s or not in_scope(s.get("location_id")) or item is None or not 0 <= item < len(pays) or pays[item].get("voided"):
            raise HTTPException(status_code=404, detail="Payment not found")
        if s.get("status") in ("cancelled", "returned"):
            raise HTTPException(status_code=400, detail=f"This sale is {s['status']}, its payments can't be changed")
        amount = _f(pays[item].get("amount"))
        pays[item].update(mark)
        from sales import settle_sale
        await settle_sale(db, s, pays)
    else:
        raise HTTPException(status_code=400, detail="Unknown kind of payment")
    await _log(db, user, "payment_removed", kind, id_, {"amount": amount}, None, reason)
    return {"message": f"{money(amount)} removed", "amount": amount}


# ───────────── dues ─────────────
def credit_out(c: Dict[str, Any], due_on: str, today: str) -> Dict[str, Any]:
    """A customer due as the screens read it: one status word (open, overdue, closed, written_off, cancelled) worked out now."""
    paid = credit_paid(c)
    status = str(c.get("status") or "open")
    if status in CREDIT_OPEN:
        status = "overdue" if due_on and due_on < today else "open"
    return {**{k: v for k, v in c.items() if k != "_id"}, "id": str(c.get("_id") or c.get("id")), "amount_paid": round(paid, 2), "balance": round(max(_f(c.get("total_amount")) - paid, 0), 2)
            if status in ("open", "overdue") else 0.0, "status": status, "due_on": due_on}


async def credit_payments(db, credit: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The payments on a due, newest first — the sale's own payments when the due came from a direct sale."""
    if credit.get("reference_type") == "sale" and ObjectId.is_valid(str(credit.get("reference_id"))):
        s = await db.sales.find_one({"_id": ObjectId(str(credit["reference_id"]))}, {"payments": 1, "created_at": 1})
        if s:
            rows = [{"id": str(s["_id"]), "kind": "sale", "item": i, "amount": _f(p.get("amount")), "payment_method": mode_of(p.get("mode")), "paid_on": ist_day(p.get("paid_on") or p.get("date") or s.get("created_at")),
                     "reference": p.get("reference") or "", "notes": "", "recorded_by": p.get("received_by_name") or "", "voided": bool(p.get("voided")), "void_reason": p.get("void_reason")}
                    for i, p in enumerate(s.get("payments") or [])]
            return sorted(rows, key=lambda r: (r["paid_on"], r["item"]), reverse=True)
    rows = [{"id": str(p["_id"]), "kind": "credit", "item": None, "amount": _f(p.get("amount")), "payment_method": mode_of(p.get("payment_method")), "paid_on": pay_day(p), "reference": p.get("reference") or "",
             "notes": p.get("notes") or "", "recorded_by": p.get("recorded_by") or "", "voided": bool(p.get("voided")), "void_reason": p.get("void_reason"), "created_at": p.get("created_at")}
            async for p in db.credit_payments.find({"credit_id": str(credit["_id"])})]
    return sorted(rows, key=lambda r: (r["paid_on"], r["created_at"] or ""), reverse=True)


async def move_credit_to_project(db, user: Dict[str, Any], credit: Dict[str, Any], project: Dict[str, Any]) -> Dict[str, Any]:
    """The due and the project are the same money: its payments move onto the project and the due closes, so it is owed once."""
    if credit.get("reference_type") == "sale":
        raise HTTPException(status_code=400, detail="This due belongs to a direct sale, not to a project")
    if credit.get("status") in ("cancelled", "moved"):
        raise HTTPException(status_code=400, detail="This due was already closed")
    if project.get("status") in DEAD_PROJECT:
        raise HTTPException(status_code=400, detail="That quotation was rejected. Pick the project the work was done under")
    cid, now = str(credit["_id"]), now_iso()
    moved = 0.0
    async for p in db.credit_payments.find({"credit_id": cid, "voided": {"$ne": True}}):
        await db.payments.insert_one({"project_id": str(project["_id"]), "amount": _f(p.get("amount")), "payment_method": mode_of(p.get("payment_method")), "paid_on": pay_day(p),
                                      "reference": p.get("reference") or "", "notes": p.get("notes") or "", "payer": "customer", "recorded_by": p.get("recorded_by_id"), "recorded_by_name": p.get("recorded_by"),
                                      "created_at": p.get("created_at") or now, "from_credit_id": cid})
        moved += _f(p.get("amount"))
    await db.credit_payments.update_many({"credit_id": cid, "voided": {"$ne": True}}, {"$set": {"voided": True, "voided_at": now, "voided_by": user.get("name"), "void_reason": f"Moved to project {project.get('reference_number')}"}})
    await db.customer_credits.update_one({"_id": credit["_id"]}, {"$set": {"status": "moved", "balance": 0, "project_id": str(project["_id"]), "moved_to": project.get("reference_number"), "updated_at": now}})
    await _log(db, user, "due_moved_to_project", "customer_credit", cid, {"total_amount": credit.get("total_amount"), "amount_paid": credit.get("amount_paid")}, {"project": project.get("reference_number"), "payments_moved": round(moved, 2)})
    return {"message": f"Moved to {project.get('reference_number')}" + (f" with {money(moved)} already paid" if moved else ""), "payments_moved": round(moved, 2)}


async def write_off(db, user: Dict[str, Any], credit: Dict[str, Any], reason: str) -> Dict[str, Any]:
    """Give up what is left on a due (a discount, or money that won't come). It stops being owed; what was paid stays."""
    reason = (reason or "").strip()[:300]
    if not reason:
        raise HTTPException(status_code=400, detail="Say why this is being written off")
    if credit.get("status") not in CREDIT_OPEN:
        raise HTTPException(status_code=400, detail="Nothing is left to pay on this due")
    if credit.get("reference_type") == "sale":
        raise HTTPException(status_code=400, detail="This due belongs to a direct sale. Edit the sale's discount, or return it")
    left = round(_f(credit.get("total_amount")) - credit_paid(credit), 2)
    await db.customer_credits.update_one({"_id": credit["_id"]}, {"$set": {"status": "written_off", "balance": 0, "written_off": left, "write_off_reason": reason, "written_off_by": user.get("name"), "written_off_at": now_iso()}})
    await _log(db, user, "due_written_off", "customer_credit", credit["_id"], {"balance": left}, None, reason)
    return {"message": f"{money(left)} written off", "written_off": left}

