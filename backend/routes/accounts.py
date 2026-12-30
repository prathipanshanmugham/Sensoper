"""Accounts: money in, money out, cash in hand, the bank balance, what customers owe, and GST.

What the figures add up to is worked out in money.py; recording a payment is in money_moves.py."""

import math
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import fixed_costs
import gst_check
import money
import odoo_match
import project_costs
import twice
from cash_book import cash_summary_card
from core import check_module_permission, create_audit_log, db, features, get_current_user, project_in_scope, role_ok
from dates import add_months, fy_start, month_end, month_start, now_iso, today_ist
from gst_book import gst_months
from guard import not_twice, oid
from locations import location_allowed, location_scope_filter
from money_moves import pay_amc, pay_credit, pay_project, void_payment
from project_numbers import _f

router = APIRouter()

MONEY_TYPES = set(money.OUT_ENTRIES) | {"money_in"}
PRIVATE = {"salary": "Company payment", "advance": "Company payment", "loan": "Company receipt", "loan_interest": "Company payment", "loan_principal": "Company payment", "capital": "Company receipt", "payout": "Company payment"}


class AccountEntryCreate(BaseModel):
    entry_type: str     # see money.ENTRY_TYPES
    entry_date: str     # YYYY-MM-DD
    amount: float
    description: Optional[str] = ""
    marketing_channel: Optional[str] = None       # marketing_expense: google_ads|meta|referral|organic|hoardings|local_events|whatsapp|print|tv_radio|other
    campaign_name: Optional[str] = None
    target_district: Optional[str] = None
    paid_by: Optional[str] = None                 # cash|bank|upi|card|cheque — moves cash in hand or the bank balance
    category: Optional[str] = None                # money_in: interest|loan|capital|refund|advance|scrap|other
    direction: Optional[str] = None               # transfer: cash_to_bank|bank_to_cash|bank_to_od|od_to_bank|cash_to_od|od_to_cash
    vendor_name: Optional[str] = None             # vendor_payment
    po_number: Optional[str] = None
    project_id: Optional[str] = None              # a running cost that was for one project's site
    cost_type: Optional[str] = None               # what it was: see project_costs.COST_TYPES (worked out from the words when left out)
    location_id: Optional[str] = None             # the branch it is for; "all" = shared by every branch; left out = the branch of who enters it
    anyway: bool = False                          # it looks like one that is entered already, and it is another one


class AccountEntryUpdate(BaseModel):
    entry_type: Optional[str] = None
    entry_date: Optional[str] = None
    amount: Optional[float] = None
    description: Optional[str] = None
    marketing_channel: Optional[str] = None
    campaign_name: Optional[str] = None
    target_district: Optional[str] = None
    paid_by: Optional[str] = None
    category: Optional[str] = None
    direction: Optional[str] = None
    vendor_name: Optional[str] = None
    po_number: Optional[str] = None
    project_id: Optional[str] = None              # "" takes it off the project
    cost_type: Optional[str] = None
    location_id: Optional[str] = None


class ReceiveIn(BaseModel):
    against: str                        # credit | sale | project | amc | other
    id: Optional[str] = None            # the due's id; not for "other"
    amount: float
    mode: str = "cash"
    paid_on: Optional[str] = None       # today when left out
    reference: Optional[str] = ""
    notes: Optional[str] = ""
    payer: Optional[str] = "customer"   # project: customer | subsidy
    category: Optional[str] = None      # other: interest | loan | capital | refund | advance | scrap | other
    anyway: bool = False


class VoidIn(BaseModel):
    kind: str                           # credit | sale | project | amc | other_in
    id: str
    item: Optional[int] = None          # sale: which of its payments
    reason: str = ""


class ToReceiptIn(BaseModel):
    against: str = "other"
    id: Optional[str] = None
    mode: str = "bank"
    category: Optional[str] = None
    notes: Optional[str] = ""
    anyway: bool = False


async def _reader(request: Request) -> Dict[str, Any]:
    user = await get_current_user(request)
    if not role_ok(request, user, "admin", "manager", "staff"):
        raise HTTPException(status_code=403, detail="Forbidden")
    return user


def _entry(values: Dict[str, Any]) -> Dict[str, Any]:
    """One entry, checked: a known type, a real past date, an amount above ₹0 (a cash count can be ₹0; a bank balance can be
    below it), and only the fields that belong to the type."""
    t = values.get("entry_type")
    if t not in money.ENTRY_TYPES:
        raise HTTPException(status_code=400, detail=f"entry_type must be one of {sorted(money.ENTRY_TYPES)}")
    if not values.get("entry_date"):
        raise HTTPException(status_code=400, detail="Enter the date")
    out = {"entry_type": t, "entry_date": money.clean_day(values["entry_date"]), "description": (values.get("description") or "").strip()[:500]}
    if t in money.COUNTS:
        amount = float(values.get("amount") or 0)
        if not math.isfinite(amount) or abs(amount) > 1e10 or (amount < 0 and t == "cash_on_hand"):
            raise HTTPException(status_code=400, detail="Cash in hand can't be below ₹0" if amount < 0 else "Enter the amount as a number")
        out["amount"] = round(amount, 2)
    else:
        out["amount"] = money.clean_amount(values.get("amount"))
    if t in MONEY_TYPES:
        out["paid_by"] = money.clean_mode(values.get("paid_by"), "cash" if t in ("operational_expense", "marketing_expense") else "bank")
    if t == "marketing_expense":
        out.update({"marketing_channel": values.get("marketing_channel") or "other", "campaign_name": values.get("campaign_name") or "", "target_district": values.get("target_district") or ""})
    if t == "money_in":
        cat = values.get("category") or "other"
        if cat not in money.IN_CATEGORIES:
            raise HTTPException(status_code=400, detail=f"Say what the money was: {', '.join(money.IN_CATEGORIES.values())}")
        out["category"] = cat
    if t == "transfer":
        out["direction"] = values.get("direction") or "cash_to_bank"
        if out["direction"] not in money.TRANSFERS:
            raise HTTPException(status_code=400, detail="Say where the money was taken from and where it went: cash, bank or overdraft")
    if t == "vendor_payment":
        out.update({"vendor_name": (values.get("vendor_name") or "").strip()[:200], "po_number": (values.get("po_number") or "").strip()[:60]})
        if not out["vendor_name"] and not out["description"]:
            raise HTTPException(status_code=400, detail="Say which supplier was paid")
    if t in project_costs.ENTRIES:
        pid = str(values.get("project_id") or "").strip()
        out.update({"project_id": pid or None, "cost_type": project_costs.clean_type(values.get("cost_type"), out["description"]) if pid else None})
    return out


async def _its_branch(user: Dict[str, Any], doc: Dict[str, Any], asked: Optional[str]) -> None:
    if asked is None:
        return
    if asked in ("", "all"):
        doc.update({"location_id": None, "shared": True})          # said so, unlike one where nobody thought of the branch
        return
    if not location_allowed(user, asked) or not await db.locations.find_one({"_id": oid(asked, "Branch"), "active": {"$ne": False}}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="Pick one of your branches")
    doc.update({"location_id": asked, "shared": False})


async def _its_project(user: Dict[str, Any], doc: Dict[str, Any]) -> None:
    """A cost entered for a project belongs to that project's branch."""
    if doc.get("project_id"):
        p = await project_in_scope(user, doc["project_id"])
        if not p:
            raise HTTPException(status_code=404, detail="That project was not found")
        doc["location_id"] = p.get("location_id") or doc.get("location_id")


def _out(d: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("entry_type", "entry_date", "amount", "description", "marketing_channel", "campaign_name", "target_district", "paid_by", "category", "direction", "vendor_name", "po_number", "project_id", "cost_type", "location_id",
            "entered_by_id", "entered_by", "created_at", "partner_id", "reference_id", "fixed_cost_id", "fixed_for")
    return {"id": str(d["_id"]), "label": money.ENTRY_LABEL.get(d.get("entry_type"), d.get("entry_type")), **{k: d.get(k) for k in keys}, "amount": d.get("amount", 0), "description": d.get("description", "")}


# ───────────── entries ─────────────
@router.get("/accounts")
async def list_accounts(request: Request, entry_type: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None):
    await _reader(request)
    q: Dict[str, Any] = {}
    if entry_type:
        q["entry_type"] = {"$in": entry_type.split(",")} if "," in entry_type else entry_type
    if date_from or date_to:
        q["entry_date"] = {k: v for k, v in (("$gte", date_from), ("$lte", date_to)) if v}
    docs = await db.account_entries.find(q).sort([("entry_date", -1), ("created_at", -1)]).limit(2000).to_list(2000)
    return [_out(d) for d in docs]


@router.post("/accounts")
async def create_account_entry(entry: AccountEntryCreate, request: Request):
    user = await get_current_user(request)
    doc = {**_entry(entry.model_dump()), "location_id": user.get("branch_id"), "entered_by_id": user["id"], "entered_by": user.get("name", ""), "created_at": now_iso()}
    await _has_overdraft(doc)
    await _its_branch(user, doc, entry.location_id)
    await _its_project(user, doc)
    if doc["entry_type"] == "transfer" and "od" in money.TRANSFERS[doc["direction"]]:
        return await _overdraft_transfer(user, doc)
    if doc["entry_type"] == "money_in":
        await twice.receipt(db, doc["amount"], doc["entry_date"], doc["description"], "", entry.anyway)
    else:
        await twice.spending(db, doc, entry.anyway)
    due = await fixed_costs.recognise(db, doc, entry.anyway)
    if entry.anyway:
        doc["repeat_ok"] = True
    key = f"entry:{user['id']}:{doc['entry_type']}:{doc['entry_date']}:{doc['amount']}:{doc['description']}"
    async with not_twice(db, key, "This entry", 8, again=entry.anyway):
        result = await db.account_entries.insert_one(doc)
    await create_audit_log(user["id"], user.get("name", ""), "create", "account_entry", str(result.inserted_id), None, doc)
    return {"id": str(result.inserted_id), "message": f"Saved. It is {due['name']} for {due['label']}, on the Fixed costs list" if due else "Account entry created", "fixed": due}


async def _has_overdraft(doc: Dict[str, Any]) -> None:
    if doc.get("paid_by") == "od" and not await money.open_overdrafts(db):
        raise HTTPException(status_code=400, detail="No overdraft is set up. An admin adds it on the Loans page first")


async def _overdraft_transfer(user: Dict[str, Any], doc: Dict[str, Any]) -> Dict[str, Any]:
    """Money between the overdraft and the bank account or the cash box: kept in the overdraft's own history, so Loans shows it too."""
    limits = await money.open_overdrafts(db)
    if not limits:
        raise HTTPException(status_code=400, detail="No overdraft is set up. An admin adds it on the Loans page first")
    a, b = money.TRANSFERS[doc["direction"]]
    made = await features.loans.record(limits[0], "drawdown" if a == "od" else "repayment", doc["amount"], doc["entry_date"], user, b if a == "od" else a, None, doc["description"] or money.moved_words(a, b))
    await create_audit_log(user["id"], user.get("name", ""), f"loan_{made['kind']}", "loan", made["loan_id"], None, {"amount": made["amount"], "date": made["date"], "via": made["via"]})
    return {"id": str(made["_id"]), "message": "Saved"}


async def _entry_for(user: Dict[str, Any], entry_id: str) -> Dict[str, Any]:
    e = await db.account_entries.find_one({"_id": oid(entry_id, "Entry")})
    if not e or not location_allowed(user, e.get("location_id")):
        raise HTTPException(status_code=404, detail="Entry not found")
    return e


@router.put("/accounts/{entry_id}")
async def update_account_entry(entry_id: str, updates: AccountEntryUpdate, request: Request):
    user = await get_current_user(request)
    existing = await _entry_for(user, entry_id)
    if user["role"] == "staff" and existing.get("entered_by_id") != user["id"]:
        raise HTTPException(status_code=403, detail="Staff can only edit their own entries")
    if existing.get("entry_type") == "partner_payment" and existing.get("partner_id"):
        raise HTTPException(status_code=400, detail="This was paid on the Subcontractors page. Correct it there, so the balance stays right")
    changed = {k: v for k, v in updates.model_dump(exclude_unset=True).items() if v is not None}
    doc = _entry({**existing, **changed})
    await _has_overdraft(doc)
    await _its_branch(user, doc, updates.location_id)
    await _its_project(user, doc)
    if doc["entry_type"] == "transfer" and "od" in money.TRANSFERS[doc["direction"]]:
        raise HTTPException(status_code=400, detail="Delete this one and enter the overdraft transfer again")
    await db.account_entries.update_one({"_id": existing["_id"]}, {"$set": {**doc, "updated_at": now_iso()}})
    await create_audit_log(user["id"], user.get("name", ""), "update", "account_entry", entry_id, {k: existing.get(k) for k in doc}, doc)
    return {"message": "Account entry updated"}


@router.delete("/accounts/{entry_id}")
async def delete_account_entry(entry_id: str, request: Request):
    user = await get_current_user(request)
    existing = await _entry_for(user, entry_id)
    if not role_ok(request, user, "admin", "manager"):
        raise HTTPException(status_code=403, detail="Only admin/manager can delete account entries")
    if existing.get("entry_type") == "partner_payment" and existing.get("partner_id"):
        raise HTTPException(status_code=400, detail="This was paid on the Subcontractors page. Remove the payment there, so the balance stays right")
    await db.account_entries.delete_one({"_id": existing["_id"]})
    if existing.get("payroll_deposit"):          # the payroll page then asks for it again
        await db.payroll_runs.update_one({"month": existing.get("payroll_month")}, {"$unset": {f"deposits.{existing['payroll_deposit']}": ""}})
    await create_audit_log(user["id"], user.get("name", ""), "delete", "account_entry", entry_id, existing, None)
    return {"message": "Deleted"}


# ───────────── the pictures ─────────────
def _seen_by(user: Dict[str, Any], rows: List[Dict[str, Any]], what: str = "what") -> List[Dict[str, Any]]:
    """Salaries, loans and investors have admin-only pages, so their rows carry only the amount for everyone else."""
    if user.get("role") == "admin":
        return rows
    hidden = {money.KIND_LABEL.get(k, k) for k in PRIVATE} | set(PRIVATE)
    return [{**r, what: "Company payment or receipt (admin only)", "link": None, "by": "", "reference": None, "ref": ""} if r.get("kind") in hidden else r for r in rows]


def _by(rows: List[Dict[str, Any]], key: str, label) -> List[Dict[str, Any]]:
    out: Dict[str, float] = {}
    for r in rows:
        out[r[key]] = out.get(r[key], 0.0) + r["amount"]
    return sorted(({"key": k, "label": label(k), "value": round(v, 2)} for k, v in out.items()), key=lambda x: -x["value"])


def _total(rows: List[Dict[str, Any]]) -> float:
    return round(sum(r["amount"] for r in rows), 2)


@router.get("/accounts/ways")
async def ways_to_pay(request: Request):
    """Can a payment go through an overdraft account? The forms offer it only when there is one. And what a site's cost can be."""
    await get_current_user(request)
    return {"overdraft": bool(await money.open_overdrafts(db)), "cost_types": [{"key": k, "label": label} for k, (label, _) in project_costs.COST_TYPES.items()]}


@router.get("/accounts/overview")
async def accounts_overview(request: Request, location_id: Optional[str] = None):
    """Cash, bank, the overdraft's limit, used and left, what is owed, and this month's and the last six months' money in and out."""
    user = await _reader(request)
    loc = location_scope_filter(user, location_id)
    today = today_ist()
    first = add_months(month_start(today), -5)
    ins, outs = await money.receipts(db, loc, first.isoformat()), await money.outflows(db, loc, first.isoformat())
    months = []
    for n in range(6):
        m = add_months(first, n)
        a, b = m.isoformat(), month_end(m).isoformat()
        mi, mo = [r for r in ins if a <= r["day"] <= b], [r for r in outs if a <= r["day"] <= b]
        months.append({"month": a[:7], "label": m.strftime("%b"), "in": _total(mi), "out": _total(mo), "costs": _total([r for r in mo if r["cost"]])})
    this = month_start(today).isoformat()
    mi, mo = [r for r in ins if r["day"] >= this], [r for r in outs if r["day"] >= this]
    recent = sorted([{**r, "dir": "in"} for r in ins] + [{**r, "dir": "out"} for r in outs], key=lambda r: (r["day"], r["at"]), reverse=True)[:8]
    old = await _old_balance_entries()
    limits = await money.overdrafts(db) if user["role"] == "admin" or await check_module_permission(user, "module_loans", "view") else []
    apart = (await odoo_match.last_run(db) or {}).get("open", 0) if user["role"] == "admin" else 0
    return {"cash": await money.book(db, "cash"), "bank": await money.book(db, "bank"), "overdrafts": limits, "owed": money.owed_summary(await money.dues(db, loc)),
            "month": {"label": today.strftime("%B"), "in": _total(mi), "out": _total(mo), "costs": _total([r for r in mo if r["cost"]]),
                      "by_in": _by(mi, "kind", lambda k: money.KIND_LABEL.get(k, k)), "by_out": _by(mo, "kind", lambda k: money.KIND_LABEL.get(k, k))},
            "months": months, "recent": _seen_by(user, recent), "looks_like_receipts": len(old), "odoo_differs": apart, "bank_counted": any(m["bank"] for m in [{"bank": await money.latest_count(db, "bank")}])}


async def _old_balance_entries() -> List[Dict[str, Any]]:
    """Balance entries whose words say they were money received ("Kumar balance amount", "Interest amount") — typed as a balance
    because there was nowhere else to enter them."""
    words = ("received", "payment", "paid", "advance", "balance amount", "site amount", "intrest amount", "interest amount", "credited", "collection")
    rows = await db.account_entries.find({"entry_type": {"$in": list(money.COUNTS)}}).sort("entry_date", -1).to_list(500)
    right = {str(d["id"]) async for d in db.data_check_ok.find({"check": "old_receipts"}, {"id": 1})}        # an admin said "this is right"
    return [r for r in rows if any(w in str(r.get("description") or "").lower() for w in words) and str(r["_id"]) not in right]


@router.get("/accounts/money-in")
async def accounts_money_in(request: Request, date_from: Optional[str] = None, date_to: Optional[str] = None, location_id: Optional[str] = None):
    """Every rupee received in the period (this month when no dates are given), newest first."""
    user = await _reader(request)
    start, end = date_from or month_start(today_ist()).isoformat(), date_to or today_ist().isoformat()
    rows = await money.receipts(db, location_scope_filter(user, location_id), start, end)
    return {"start": start, "end": end, "total": _total(rows), "income": _total([r for r in rows if r["income"]]), "by_mode": _by(rows, "mode", lambda k: money.MODE_LABEL.get(k, k)),
            "by_kind": _by(rows, "kind", lambda k: money.KIND_LABEL.get(k, k)),
            "rows": _seen_by(user, [{**r, "kind_label": money.KIND_LABEL.get(r["kind"], r["kind"]), "mode_label": money.MODE_LABEL.get(r["mode"], r["mode"])} for r in reversed(rows)])}


@router.get("/accounts/money-out")
async def accounts_money_out(request: Request, date_from: Optional[str] = None, date_to: Optional[str] = None, location_id: Optional[str] = None):
    """Every rupee paid out in the period (this month when no dates are given), newest first."""
    user = await _reader(request)
    start, end = date_from or month_start(today_ist()).isoformat(), date_to or today_ist().isoformat()
    rows = await money.outflows(db, location_scope_filter(user, location_id), start, end)
    of = await money._by_id(db.projects, [r.get("project_id") for r in rows], {"customer.name": 1, "reference_number": 1})
    for r in rows:
        if r.get("project_id"):
            r["project"] = project_costs.label(of.get(r["project_id"]) or {}) or None
    return {"start": start, "end": end, "total": _total(rows), "costs": _total([r for r in rows if r["cost"]]), "by_mode": _by(rows, "mode", lambda k: money.MODE_LABEL.get(k, k)),
            "by_kind": _by(rows, "kind", lambda k: money.KIND_LABEL.get(k, k)),
            "rows": _seen_by(user, [{**r, "kind_label": money.KIND_LABEL.get(r["kind"], r["kind"]), "mode_label": money.MODE_LABEL.get(r["mode"], r["mode"])} for r in reversed(rows)])}


@router.get("/accounts/dues")
async def accounts_dues(request: Request, location_id: Optional[str] = None):
    """What customers owe: every unpaid bill once, whichever part of the business it came from."""
    user = await _reader(request)
    rows = await money.dues(db, location_scope_filter(user, location_id))
    return {"rows": rows, "summary": money.owed_summary(rows), "credit_days": await money.credit_days(db)}


@router.get("/accounts/gst")
async def accounts_gst(request: Request, location_id: Optional[str] = None, months: int = 6):
    user = await _reader(request)
    return {"months": await gst_months(db, location_scope_filter(user, location_id), min(max(months, 1), 24)), "fy": fy_start(today_ist()).isoformat(), "to_fix": await gst_check.count(db) if user["role"] == "admin" else 0}


@router.get("/accounts/cash-book")
async def accounts_cash_book(request: Request, wallet: str = "cash"):
    """Cash in hand (or the bank balance), worked out: the last count, then every movement since."""
    user = await _reader(request)
    if wallet not in ("cash", "bank"):
        raise HTTPException(status_code=400, detail="wallet must be cash or bank")
    b = await money.book(db, wallet, with_lines=True)
    b["lines"] = _seen_by(user, b["lines"])
    return b


@router.get("/accounts/summary")
async def accounts_summary(request: Request):
    """Latest entry per type and month-to-date totals (cash in hand and the bank balance are worked out)."""
    await get_current_user(request)
    summary: Dict[str, Any] = {}
    for t in sorted(money.ENTRY_TYPES):
        last = await db.account_entries.find_one({"entry_type": t}, sort=[("entry_date", -1), ("created_at", -1)])
        summary[t] = {"amount": last.get("amount", 0), "entry_date": last.get("entry_date"), "description": last.get("description", ""), "entered_by": last.get("entered_by", ""),
                      "updated_at": last.get("updated_at") or last.get("created_at")} if last else {"amount": 0, "entry_date": None, "description": "", "entered_by": "", "updated_at": None}
    summary["cash_on_hand"], summary["account_balance"] = await cash_summary_card(db), await cash_summary_card(db, "bank")
    first = month_start(today_ist()).isoformat()
    for t in ("operational_expense", "marketing_expense", "gst_input", "gst_paid"):
        summary[f"{t}_mtd"] = round(sum([_f(d.get("amount")) async for d in db.account_entries.find({"entry_type": t, "entry_date": {"$gte": first}}, {"amount": 1})]), 2)
    summary["gst_net_mtd"] = (await gst_months(db, {}, 1))[0]["net"]
    return summary


# ───────────── receiving money ─────────────
async def _target(user: Dict[str, Any], against: str, id_: Optional[str]) -> Dict[str, Any]:
    coll = {"credit": db.customer_credits, "sale": db.sales, "project": db.projects, "amc": db.amc_contracts}.get(against)
    if coll is None:
        raise HTTPException(status_code=400, detail="Pick what the money is for")
    doc = await coll.find_one({"_id": oid(id_, "That bill")})
    if not doc or not location_allowed(user, doc.get("location_id")):
        raise HTTPException(status_code=404, detail="That bill was not found")
    return doc


async def _receive(user: Dict[str, Any], against: str, id_: Optional[str], amount: Any, mode: Any, day: Any, reference: str, notes: str, payer: str = "customer", category: Optional[str] = None,
                   anyway: bool = False) -> Dict[str, Any]:
    await _has_overdraft({"paid_by": money.mode_of(mode)})
    mark = {"repeat_ok": True} if anyway else {}
    if against == "other":
        doc = {**_entry({"entry_type": "money_in", "entry_date": day or today_ist().isoformat(), "amount": amount, "description": notes or reference, "paid_by": mode, "category": category}),
               "location_id": user.get("branch_id"), "entered_by_id": user["id"], "entered_by": user.get("name", ""), "created_at": now_iso(), **mark}
        await twice.receipt(db, doc["amount"], doc["entry_date"], doc["description"], reference, anyway)
        async with not_twice(db, f"in:{user['id']}:{doc['amount']}:{doc['entry_date']}:{doc['description']}", "This receipt", again=anyway):
            r = await db.account_entries.insert_one(doc)
        await create_audit_log(user["id"], user.get("name", ""), "create", "account_entry", str(r.inserted_id), None, doc)
        return {"id": str(r.inserted_id), "kind": "other_in", "balance": None}
    target = await _target(user, against, id_)
    await twice.receipt(db, amount, day, target.get("customer_name") or (target.get("customer") or {}).get("name"), reference, anyway)
    if against == "credit":
        return await pay_credit(db, user, target, amount, mode, day, reference, notes, repeat_ok=anyway)
    if against == "project":
        return await pay_project(db, user, target, amount, mode, day, reference, notes, payer, **mark)
    if against == "amc":
        return await pay_amc(db, user, target, amount, mode, day, reference, notes, **mark)
    if target.get("source") == "odoo":
        raise HTTPException(status_code=400, detail="This sale was confirmed in Odoo, its payments are handled in Odoo")
    from sales import record_sale_payment
    out = await record_sale_payment(db, target, {"amount": amount, "mode": mode, "paid_on": day, "reference": reference or notes, "received_by": user["id"], "received_by_name": user.get("name"), **mark})
    return {"id": out["id"], "kind": "sale", "balance": out["balance_due"]}


@router.post("/accounts/receive")
async def receive_money(payload: ReceiveIn, request: Request):
    """Money received — on a due, a sale, a project or a maintenance contract, or anything else (interest, a loan …)."""
    user = await get_current_user(request)
    out = await _receive(user, payload.against, payload.id, payload.amount, payload.mode, payload.paid_on, (payload.reference or "").strip()[:200], (payload.notes or "").strip()[:500],
                         payload.payer or "customer", payload.category, payload.anyway)
    left = out.get("balance")
    return {**out, "message": f"{money.money(money.clean_amount(payload.amount))} received" + (f": {money.money(left)} still due" if left else ". Nothing left to pay" if left == 0 else "")}


@router.post("/accounts/receipts/void")
async def void_receipt(payload: VoidIn, request: Request):
    """Removes a payment entered by mistake. It stays on the record, crossed out."""
    user = await get_current_user(request)
    if payload.kind == "other_in":
        return await delete_account_entry(payload.id, request)
    return await void_payment(db, user, payload.kind, payload.id, payload.item, payload.reason, lambda where: location_allowed(user, where))


@router.get("/accounts/old-receipts")
async def old_receipts(request: Request):
    """Balance entries that look like money received (see _old_balance_entries)."""
    await _reader(request)
    return [_out(d) for d in await _old_balance_entries()]


@router.post("/accounts/{entry_id}/to-receipt")
async def entry_to_receipt(entry_id: str, payload: ToReceiptIn, request: Request):
    """An older balance entry that was really money received: records it as a payment on that day and takes the entry off, so it
    no longer counts as the cash or bank balance."""
    user = await get_current_user(request)
    e = await _entry_for(user, entry_id)
    if e.get("entry_type") not in money.COUNTS:
        raise HTTPException(status_code=400, detail="Only a cash or bank balance entry can be turned into a receipt")
    if _f(e.get("amount")) <= 0:
        raise HTTPException(status_code=400, detail="This entry has no amount to record")
    out = await _receive(user, payload.against, payload.id, e["amount"], payload.mode, e.get("entry_date"), "", payload.notes or e.get("description") or "", "customer", payload.category, payload.anyway)
    await db.account_entries.delete_one({"_id": e["_id"]})
    await create_audit_log(user["id"], user.get("name", ""), "balance_entry_to_receipt", "account_entry", entry_id, e, {"against": payload.against, "id": payload.id})
    return {**out, "message": f"Recorded as {money.money(_f(e['amount']))} received on {e.get('entry_date')}"}
