"""Money: what came in, what went out, cash in hand, the bank balance and what customers owe — worked out from the records
themselves, so every screen shows the same rupees and correcting a record corrects them all.

Money in   customer payments (direct sales, projects, dues, maintenance contracts, settled online orders) and other money
           received (interest, a loan, capital …) entered in Accounts
Money out  expenses, supplier and subcontractor payments, GST paid, salaries paid through Payroll, loan payments, refunds
Cash/bank  the last count (or bank balance) someone entered, plus everything received and less everything paid in that way
           since. Entering a new count starts the sum again from it, so a count always wins over the arithmetic.
Overdraft  a third place money is paid from (`od`): the limit, how much of it is used, and what is left to use. The last bank
           statement, plus what was paid from it and less what came into it since. It is never part of the bank balance.
Dues       one row per unpaid bill: customer credit, a finished or invoiced project, a maintenance contract, a sale with a
           balance. Approved projects still being installed are listed separately ("to collect on running projects").
"""
from __future__ import annotations

import math
import re
from contextvars import ContextVar
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from bson import ObjectId
from fastapi import HTTPException

from business_numbers import AMC_FIELDS, amc_gst_pct, contract_value, sale_day
from dates import add_months, between, days_between, ist_day, to_day, today_ist, utc_floor
from project_numbers import FIELDS, WON, _f, installed_day, project_price, project_subsidy, subsidy_paid_to_us, won_day

# ───────────── how it was paid ─────────────
MODES = ("cash", "upi", "bank", "card", "cheque", "od")
MODE_LABEL = {"cash": "Cash", "upi": "UPI", "bank": "Bank transfer", "card": "Card", "cheque": "Cheque", "od": "Overdraft account", "other": "Not noted"}
_MODE_WORDS = {"bank_transfer": "bank", "banktransfer": "bank", "transfer": "bank", "neft": "bank", "rtgs": "bank", "imps": "bank", "online": "bank", "netbanking": "bank",
               "gpay": "upi", "googlepay": "upi", "phonepe": "upi", "paytm": "upi", "credit_card": "card", "debit_card": "card", "check": "cheque", "dd": "cheque", "overdraft": "od", "od_account": "od"}


def mode_of(v: Any) -> str:
    """One word per way of paying: the screens used bank, bank_transfer and NEFT for the same thing."""
    s = re.sub(r"[\s-]+", "_", str(v or "").strip().lower())
    s = _MODE_WORDS.get(s) or _MODE_WORDS.get(s.replace("_", "")) or s
    return s if s in MODES else "other"


def wallet_of(mode: str) -> str:
    """Cash changes cash in hand, the overdraft account its own used amount; everything else goes through the bank."""
    return mode if mode in ("cash", "od") else "bank"


def clean_mode(v: Any, default: str = "cash") -> str:
    m = mode_of(v or default)
    if m == "other":
        raise HTTPException(status_code=400, detail="Paid by must be cash, UPI, bank, card, cheque or od (the overdraft account)")
    return m


def clean_amount(v: Any, what: str = "amount") -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        x = 0.0
    if not math.isfinite(x) or x <= 0:
        raise HTTPException(status_code=400, detail=f"Enter the {what} (more than ₹0)")
    if x > 1e10:
        raise HTTPException(status_code=400, detail="That amount is too large. Check for a typing slip")
    return round(x, 2)


def clean_day(v: Any, what: str = "The date") -> str:
    """A past or present India date; today when left out."""
    if not v:
        return today_ist().isoformat()
    d = to_day(v)
    if not d:
        raise HTTPException(status_code=400, detail=f"{what} must be a date (YYYY-MM-DD)")
    if d > today_ist():
        raise HTTPException(status_code=400, detail=f"{what} can't be in the future")
    if d < date(2015, 1, 1):
        raise HTTPException(status_code=400, detail=f"{what} looks too long ago. Check the year")
    return d.isoformat()


def money(v: float) -> str:
    from quick_calc import inr
    paise = round(abs(v) - math.floor(abs(v) + 1e-9), 2)
    return f"{'−' if v < 0 else ''}₹{inr(math.floor(abs(v) + 1e-9))}" + (f"{paise:.2f}"[1:] if paise >= 0.005 else "")


# ───────────── entries people type in Accounts ─────────────
COUNTS = {"cash_on_hand": "cash", "account_balance": "bank"}
EXPENSES = {"operational_expense": "Running costs", "marketing_expense": "Marketing", "partner_payment": "Subcontractors"}
OUT_ENTRIES = {**EXPENSES, "vendor_payment": "Suppliers", "gst_payment": "GST paid", "other_payment": "Other payments"}
WALLETS = {"cash": "Cash", "bank": "Bank", "od": "Overdraft"}
TRANSFERS = {f"{a}_to_{b}": (a, b) for a in WALLETS for b in WALLETS if a != b}          # money moved between our own accounts
IN_CATEGORIES = {"interest": "Interest", "loan": "Loan received", "capital": "Owner's money put in", "refund": "Refund from a supplier", "advance": "Customer advance",
                 "scrap": "Scrap or old items sold", "other": "Other"}
NOT_INCOME = ("loan", "capital")                 # money that came in but wasn't earned
ENTRY_TYPES = set(COUNTS) | set(OUT_ENTRIES) | {"money_in", "transfer", "gst_input", "gst_paid"}
ENTRY_LABEL = {**OUT_ENTRIES, "cash_on_hand": "Cash counted", "account_balance": "Bank balance", "money_in": "Money received", "transfer": "Between our accounts",
               "gst_input": "GST input (manual)", "gst_paid": "GST on sales (manual)"}
# older partner payments and expenses carry no `paid_by`
DEFAULT_PAID_BY = {"operational_expense": None, "marketing_expense": None}


def entry_mode(e: Dict[str, Any]) -> str:
    v = e.get("paid_by")
    if v:
        return mode_of(v)
    return "bank" if e.get("entry_type") in ("partner_payment", "gst_payment", "vendor_payment", "money_in", "other_payment") else "other"


def _in_branch(loc: Dict[str, Any], location_id: Any) -> bool:
    """Does a record of this branch pass the branch filter? (the same rule as the Mongo filter, for records joined in code)"""
    if not loc:
        return True
    if "location_id" in loc:
        return str(location_id or "") == str(loc["location_id"])
    allowed = {str(x) for part in loc.get("$or") or [] if isinstance(part.get("location_id"), dict) for x in part["location_id"].get("$in") or []}
    return not location_id or str(location_id) in allowed


def _line(kind, day, at, amount, mode, what, ref=None, link=None, loc=None, by=None, id_=None, income=True, cost=False, **extra) -> Dict[str, Any]:
    return {"kind": kind, "day": day, "at": at or "", "amount": round(amount, 2), "mode": mode, "what": what, "ref": ref, "link": link, "location_id": str(loc or ""),
            "by": by or "", "id": str(id_ or ""), "income": income, "cost": cost, **extra}


# ───────────── money in ─────────────
async def receipts(db, loc: Optional[Dict[str, Any]] = None, start: Optional[str] = None, end: Optional[str] = None, ours_only: bool = False) -> List[Dict[str, Any]]:
    """Every rupee received from `start` to `end`, on the day it was received. With "count Odoo's money" on (Match with Odoo), the
    payments that are only in Odoo are in it too; `ours_only` leaves them out."""
    loc = loc or {}
    rows: List[Dict[str, Any]] = []
    floor = utc_floor(start) if start else None

    # direct sales. A cancelled sale was entered by mistake, so its payments never happened; a returned one was really paid
    # (and shows again as a refund).
    async for s in db.sales.find({**loc, "status": {"$ne": "cancelled"}, "payments.0": {"$exists": True}},
                                 {"payments": 1, "sale_date": 1, "created_at": 1, "invoice_number": 1, "customer.name": 1, "customer.phone": 1, "location_id": 1, "sold_by_name": 1}):
        who = (s.get("customer") or {}).get("name") or "Customer"
        for i, p in enumerate(s.get("payments") or []):
            if p.get("voided"):
                continue
            day = ist_day(p.get("paid_on") or p.get("date") or s.get("created_at") or s.get("sale_date"))
            if between(day, start, end):
                at = p.get("recorded_at") or (p.get("date") if len(str(p.get("date") or "")) > 10 else None) or s.get("created_at")
                rows.append(_line("sale", day, at, _f(p.get("amount")), mode_of(p.get("mode")), who, s.get("invoice_number"), f"/dashboard/sales?sale={s['_id']}",
                                  s.get("location_id"), p.get("received_by_name") or s.get("sold_by_name"), s["_id"], item=i, phone=(s.get("customer") or {}).get("phone"), reference=p.get("reference"), repeat_ok=bool(p.get("repeat_ok")), odoo_payment=p.get("odoo_payment")))

    # projects and maintenance contracts
    pays = await db.payments.find({"voided": {"$ne": True}, **({"$or": [{"paid_on": {"$gte": start}}, {"created_at": {"$gte": floor}}]} if start else {})}).to_list(None)
    pays = [p for p in pays if between(pay_day(p), start, end)]
    projects = await _by_id(db.projects, [p.get("project_id") for p in pays], {"customer.name": 1, "customer.phone": 1, "reference_number": 1, "location_id": 1})
    contracts = await _by_id(db.amc_contracts, [p.get("amc_contract_id") for p in pays], {"customer_name": 1, "contact": 1, "contract_number": 1, "location_id": 1})
    for p in pays:
        if p.get("amc_contract_id"):
            c = contracts.get(str(p["amc_contract_id"])) or {}
            tel = c.get("contact")
            who, ref, link, where, kind = c.get("customer_name"), c.get("contract_number"), f"/dashboard/amc?contract={p['amc_contract_id']}", c.get("location_id"), "amc"
        else:
            pr = projects.get(str(p.get("project_id"))) or {}
            tel = (pr.get("customer") or {}).get("phone")
            who, ref, link, where, kind = (pr.get("customer") or {}).get("name"), pr.get("reference_number"), f"/dashboard/projects/{p.get('project_id')}", pr.get("location_id"), "project"
        if _in_branch(loc, where):
            rows.append(_line(kind, pay_day(p), p.get("created_at"), _f(p.get("amount")), mode_of(p.get("payment_method")), who or "Customer", ref, link, where,
                              p.get("recorded_by_name"), p["_id"], phone=tel, reference=p.get("reference") or p.get("notes"), payer=p.get("payer") or "customer", repeat_ok=bool(p.get("repeat_ok")), odoo_payment=p.get("odoo_payment")))

    # customer dues entered by hand (the ones made by a sale are paid on the sale itself, counted above)
    cps = await db.credit_payments.find({"voided": {"$ne": True}, **({"$or": [{"paid_on": {"$gte": start}}, {"created_at": {"$gte": floor}}]} if start else {})}).to_list(None)
    cps = [p for p in cps if between(pay_day(p), start, end)]
    credits = await _by_id(db.customer_credits, [p.get("credit_id") for p in cps], {"customer_name": 1, "customer_phone": 1, "invoice_ref": 1, "invoice_number": 1, "reference_type": 1, "location_id": 1})
    for p in cps:
        c = credits.get(str(p.get("credit_id")))
        if c is None or c.get("reference_type") == "sale" or not _in_branch(loc, c.get("location_id")):
            continue
        rows.append(_line("credit", pay_day(p), p.get("created_at"), _f(p.get("amount")), mode_of(p.get("payment_method")), c.get("customer_name") or "Customer",
                          c.get("invoice_ref") or c.get("invoice_number"), "/dashboard/credits?section=dues", c.get("location_id"), p.get("recorded_by"), p["_id"],
                          phone=c.get("customer_phone"), reference=p.get("reference") or p.get("notes"), repeat_ok=bool(p.get("repeat_ok")), odoo_payment=p.get("odoo_payment")))

    # online orders, on the day the marketplace paid out
    async for o in db.ecommerce_orders.find({**loc, "payment_status": "settled", "order_status": {"$nin": ["cancelled", "returned", "refunded"]}},
                                            {"settlement_date": 1, "net_payout": 1, "platform_order_id": 1, "location_id": 1, "updated_at": 1}):
        day = ist_day(o.get("settlement_date") or o.get("updated_at"))
        if between(day, start, end) and _f(o.get("net_payout")) > 0:
            rows.append(_line("online", day, o.get("updated_at"), _f(o["net_payout"]), "bank", "Marketplace payout", o.get("platform_order_id"), "/dashboard/ecommerce", o.get("location_id"), None, o["_id"]))

    # typed in Accounts, loan drawdowns, investors' money
    async for e in db.account_entries.find({"entry_type": "money_in", **_date_q("entry_date", start, end)}):
        if _in_branch(loc, e.get("location_id")):
            cat = e.get("category") or "other"
            rows.append(_line("other_in", e.get("entry_date") or "", e.get("created_at"), _f(e.get("amount")), entry_mode(e), e.get("description") or IN_CATEGORIES.get(cat, "Money received"),
                              None, "/dashboard/credits?section=in", e.get("location_id"), e.get("entered_by"), e["_id"], income=cat not in NOT_INCOME, category=cat, repeat_ok=bool(e.get("repeat_ok"))))
    if not loc:
        async for p in db.loan_payments.find({"kind": "drawdown", **_date_q("date", start, end)}):
            rows.append(_line("loan", str(p.get("date"))[:10], p.get("created_at"), _f(p.get("amount")), _known(p.get("via")), "Taken from the overdraft", p.get("reference"), "/dashboard/loans", None, p.get("by"), p["_id"], income=False))
        async for p in db.investor_ledger.find({"type": "investment", **_date_q("date", start, end)}):
            rows.append(_line("capital", str(p.get("date"))[:10], p.get("created_at"), _f(p.get("amount")), _known(p.get("mode")), "Investor money", p.get("reference"), "/dashboard/investors", None,
                              p.get("created_by_name"), p["_id"], income=False))
    for p in [] if ours_only else (await only_in_odoo(db))["received"]:
        if _in_branch(loc, p.get("location_id")) and between(p["day"], start, end):
            rows.append(_line("odoo_in", p["day"], p["day"], p["amount"], p.get("wallet") or "bank", p["who"], p.get("number"), "/dashboard/odoo-match?tab=received", p.get("location_id"), "Odoo", f"odoo-{p['odoo_id']}", reference=p.get("ref")))
    rows.sort(key=lambda r: (r["day"], r["at"]))
    return rows


# one page asks for receipts, payments and dues several times: what is only in Odoo is worked out once for it (live_sync.py starts a
# new box with every GET; anything else works it out each time)
one_request: ContextVar[Optional[Dict[str, Any]]] = ContextVar("one_request", default=None)


async def only_in_odoo(db) -> Dict[str, List[Dict[str, Any]]]:
    """{bills, received, paid} that are in Odoo and not here — empty unless "count Odoo's money" is on (odoo_match.py)."""
    box = one_request.get()
    if box is not None and "odoo" in box:
        return box["odoo"]
    s = await db.odoo_settings.find_one({"_id": "main"}, {"count_books": 1})
    out: Dict[str, List[Dict[str, Any]]] = {"bills": [], "received": [], "paid": []}
    if (s or {}).get("count_books"):
        import odoo_match
        out = await odoo_match.uncounted(db, (await odoo_match.settings(db))["from"])
    if box is not None:
        box["odoo"] = out
    return out


def pay_day(p: Dict[str, Any]) -> str:
    """The day a customer paid (older payments only have the time they were typed in)."""
    return ist_day(p.get("paid_on")) or ist_day(p.get("created_at"))


def _known(mode: Any, default: str = "bank") -> str:
    m = mode_of(mode)
    return default if m == "other" else m


def _date_q(field: str, start: Optional[str], end: Optional[str]) -> Dict[str, Any]:
    q = {k: v for k, v in (("$gte", start), ("$lte", f"{end}T23:59:59" if end else None)) if v}
    return {field: q} if q else {}


async def _by_id(coll, ids: Iterable[Any], fields: Dict[str, int]) -> Dict[str, Dict[str, Any]]:
    oids = list({ObjectId(str(i)) for i in ids if i and ObjectId.is_valid(str(i))})
    return {str(d["_id"]): d async for d in coll.find({"_id": {"$in": oids}}, fields)} if oids else {}


# ───────────── money out ─────────────
async def outflows(db, loc: Optional[Dict[str, Any]] = None, start: Optional[str] = None, end: Optional[str] = None, ours_only: bool = False) -> List[Dict[str, Any]]:
    """Every rupee paid out. `cost` marks what the business spent to run (expenses, subcontractors, salaries, loan interest);
    paying a supplier, a loan's principal, GST or a refund moves money but isn't a running cost."""
    loc = loc or {}
    rows: List[Dict[str, Any]] = []
    async for e in db.account_entries.find({"entry_type": {"$in": list(OUT_ENTRIES)}, **_date_q("entry_date", start, end)}):
        if not _in_branch(loc, e.get("location_id")):
            continue
        t = e["entry_type"]
        rows.append(_line(t, e.get("entry_date") or "", e.get("created_at"), _f(e.get("amount")), entry_mode(e), e.get("description") or OUT_ENTRIES[t], e.get("vendor_name"),
                          "/dashboard/credits?section=out", e.get("location_id"), e.get("entered_by"), e["_id"], cost=t in EXPENSES, repeat_ok=bool(e.get("repeat_ok")), project_id=e.get("project_id"),
                          fixed=f"{e['fixed_cost_id']} {e.get('fixed_for')}" if e.get("fixed_cost_id") else None))
    fields = {"refunds": 1, "status": 1, "returned_at": 1, "return_refund_amount": 1, "return_refund_mode": 1, "amount_paid": 1, "invoice_number": 1, "customer.name": 1, "location_id": 1}
    async for s in db.sales.find({**loc, "status": {"$ne": "cancelled"}, "refunds.0": {"$exists": True}}, fields):
        for r in s["refunds"]:
            if between(ist_day(r.get("paid_on")), start, end):
                rows.append(_refund(s, ist_day(r.get("paid_on")), r.get("recorded_at"), _f(r.get("amount")), _known(r.get("mode"), "cash"), r.get("by")))
    async for s in db.sales.find({**loc, "status": "returned", "source": {"$ne": "odoo"}, "refunds.0": {"$exists": False}}, fields):      # returns from before refunds had their own line
        day, back = ist_day(s.get("returned_at")), refund_of(s)
        if back > 0 and between(day, start, end):
            rows.append(_refund(s, day, s.get("returned_at"), back, _known(s.get("return_refund_mode"), "cash"), None))
    if not loc:       # company-wide only: salaries, loans and investors aren't kept by branch
        async for r in db.payroll_runs.find({"status": "paid"}, {"paid_on": 1, "paid_mode": 1, "totals": 1, "month": 1, "paid_by": 1, "updated_at": 1, "released": 1, "lines.user_id": 1, "lines.net": 1, "lines.hold": 1, "lines.pay_mode": 1}):
            for day, mode, amt, who, people in _salaries(r):
                if amt > 0 and between(day, start, end):
                    rows.append(_line("salary", day, r.get("updated_at"), amt, mode, who, None, "/dashboard/hr?tab=pay", None, r.get("paid_by"), r["_id"], cost=True, people=people))
        # an advance is pay given early: the salary later is that much less (cash in hand never showed it)
        async for a in db.pay_advances.find({"paid_by": {"$nin": [None, ""]}, **_date_q("given_on", start, end)}):
            rows.append(_line("advance", str(a.get("given_on"))[:10], a.get("created_at"), _f(a.get("amount")), mode_of(a.get("paid_by")), f"Salary advance, {a.get('user_name') or ''}", None, "/dashboard/hr?tab=pay", None, a.get("created_by"), a["_id"], cost=True, people={str(a.get("user_id") or ""): _f(a.get("amount"))}))
        rows += await _loan_rows(db, start, end)
        async for p in db.investor_ledger.find({"type": {"$in": ["payout", "capital_return"]}, **_date_q("date", start, end)}):
            rows.append(_line("payout", str(p.get("date"))[:10], p.get("created_at"), _f(p.get("amount")), _known(p.get("mode")),
                              "Investor payout" if p.get("type") == "payout" else "Capital returned to an investor", p.get("reference"), "/dashboard/investors", None, p.get("created_by_name"), p["_id"]))
    for p in [] if ours_only else (await only_in_odoo(db))["paid"]:
        if _in_branch(loc, p.get("location_id")) and between(p["day"], start, end):
            rows.append(_line("odoo_out", p["day"], p["day"], p["amount"], p.get("wallet") or "bank", p["who"], p.get("number"), "/dashboard/odoo-match?tab=paid", p.get("location_id"), "Odoo", f"odoo-{p['odoo_id']}"))
    rows.sort(key=lambda r: (r["day"], r["at"]))
    return rows


def _salaries(r: Dict[str, Any]) -> List[tuple]:
    """(day, way of paying, amount, what, {person: amount}) of one month's pay. Whoever is paid in cash comes out of the cash, even when the others
    were paid from the bank; a salary held back counts on the day it was paid after all."""
    day, usual, month, late = ist_day(r.get("paid_on")), _known(r.get("paid_mode")), f"Salaries {r.get('month')}", r.get("released") or []
    lines, by_mode = [l for l in r.get("lines") or [] if not l.get("hold") and l.get("user_id") not in {x.get("user_id") for x in late}], {}
    people: Dict[str, Dict[str, float]] = {}
    for l in lines:
        own = str(l.get("pay_mode") or "bank")
        mode = usual if own == "bank" else mode_of(own)
        by_mode[mode] = by_mode.get(mode, 0.0) + max(0.0, _f(l.get("net")))
        people.setdefault(mode, {})[str(l.get("user_id") or "")] = max(0.0, _f(l.get("net")))
    if not r.get("lines"):
        t = r.get("totals") or {}
        by_mode = {usual: _f(t.get("to_pay") if t.get("to_pay") is not None else t.get("net"))}
    return [(day, m, round(a, 2), month, people.get(m) or {}) for m, a in by_mode.items()] + [(ist_day(x.get("paid_on")), mode_of(x.get("mode")), _f(x.get("amount")), f"Salary {r.get('month')}, {x.get('name') or ''}", {str(x.get("user_id") or ""): _f(x.get("amount"))}) for x in late]


async def _loan_rows(db, start, end) -> List[Dict[str, Any]]:
    """A loan payment is split: the interest and charges are a cost, the principal only pays back what was borrowed."""
    from loans import apply_payments
    by_loan: Dict[str, List[Dict[str, Any]]] = {}
    async for p in db.loan_payments.find({}):
        by_loan.setdefault(str(p.get("loan_id")), []).append(p)
    loans_ = await _by_id(db.loans, by_loan, {"lender": 1, "interest_rate": 1, "disbursed_amount": 1, "principal": 1, "disbursal_date": 1, "loan_type": 1})
    out = []
    for lid, ps in by_loan.items():
        for p in apply_payments(loans_.get(lid) or {}, ps)["payments"]:
            day = str(p.get("date") or "")[:10]
            if p.get("kind") in ("drawdown", "balance") or not between(day, start, end):
                continue
            interest = _f(p.get("amount")) if p.get("kind") == "charges" else _f(p.get("interest_part"))
            name = (loans_.get(lid) or {}).get("lender") or "Loan"
            for amt, cost, what in ((interest, True, f"Loan interest: {name}"), (_f(p.get("amount")) - interest, False, f"Loan repaid: {name}")):
                if amt > 0.004:
                    out.append(_line("loan_interest" if cost else "loan_principal", day, p.get("created_at"), amt, _known(p.get("via")), what, p.get("reference"), "/dashboard/loans", None, p.get("by"), p["_id"], cost=cost))
    return out


def _refund(s: Dict[str, Any], day: str, at: Any, amount: float, mode: str, by: Any) -> Dict[str, Any]:
    return _line("refund", day, at, amount, mode, (s.get("customer") or {}).get("name") or "Customer", s.get("invoice_number"), f"/dashboard/sales?sale={s['_id']}", s.get("location_id"), by, s["_id"])


def refund_of(s: Dict[str, Any]) -> float:
    """Money given back on an older returned sale — never more than the customer had paid."""
    back = s.get("return_refund_amount")
    return round(min(_f(back) if back is not None else _f(s.get("amount_paid")), _f(s.get("amount_paid"))), 2)


# ───────────── cash in hand and the bank ─────────────
async def latest_count(db, wallet: str) -> Optional[Dict[str, Any]]:
    kind = next(k for k, w in COUNTS.items() if w == wallet)
    return await db.account_entries.find_one({"entry_type": kind}, sort=[("entry_date", -1), ("created_at", -1)])


def after_count(day: str, at: str, count: Optional[Dict[str, Any]]) -> bool:
    """Did this happen after the count? A later day, or the same day and written down after it. (A payment typed in late for an
    earlier day was already in the drawer when it was counted.)"""
    if not count:
        return True
    d, t = count.get("entry_date") or "", count.get("created_at") or ""
    return day > d if day != d else (at or "") > t


def moved_words(a: str, b: str) -> str:
    return {"cash_to_bank": "Cash put in the bank", "bank_to_cash": "Cash taken from the bank", "bank_to_od": "Paid into the overdraft", "od_to_bank": "Taken from the overdraft",
            "cash_to_od": "Cash paid into the overdraft", "od_to_cash": "Cash taken from the overdraft"}[f"{a}_to_{b}"]


async def book(db, wallet: str = "cash", with_lines: bool = False) -> Dict[str, Any]:
    """Cash in hand (or the bank balance): the last count, and every movement since."""
    count = await latest_count(db, wallet)
    since = (count or {}).get("entry_date") or None
    lines = []
    for direction, rows in (("in", await receipts(db, None, since)), ("out", await outflows(db, None, since))):
        for r in rows:
            if r["mode"] != "other" and wallet_of(r["mode"]) == wallet and after_count(r["day"], r["at"], count):
                lines.append({"date": r["day"], "dir": direction, "amount": r["amount"], "what": ", ".join(x for x in (r["what"], r["ref"]) if x), "kind": KIND_LABEL.get(r["kind"], r["kind"]),
                              "mode": r["mode"], "ref": r["id"], "link": r["link"], "by": r["by"], "at": r["at"]})
    async for e in db.account_entries.find({"entry_type": "transfer", **_date_q("entry_date", since, None)}):
        a, b = TRANSFERS.get(e.get("direction") or "cash_to_bank", ("cash", "bank"))
        if wallet in (a, b) and after_count(e.get("entry_date") or "", e.get("created_at") or "", count):
            lines.append({"date": e.get("entry_date") or "", "dir": "in" if wallet == b else "out", "amount": round(_f(e.get("amount")), 2),
                          "what": e.get("description") or moved_words(a, b), "kind": "Between our accounts", "mode": "transfer", "ref": str(e["_id"]),
                          "link": "/dashboard/credits?section=out", "by": e.get("entered_by") or "", "at": e.get("created_at") or ""})
    cash_in = round(sum(x["amount"] for x in lines if x["dir"] == "in"), 2)
    cash_out = round(sum(x["amount"] for x in lines if x["dir"] == "out"), 2)
    counted = round(_f((count or {}).get("amount")), 2)
    out = {"wallet": wallet, "amount": round(counted + cash_in - cash_out, 2), "counted": counted if count else None, "counted_on": since, "counted_by": (count or {}).get("entered_by", ""),
           "cash_in": cash_in, "cash_out": cash_out, "movements": len(lines)}
    if with_lines:
        lines.sort(key=lambda x: (x["date"], x["at"]))
        bal = counted
        for x in lines:
            bal = round(bal + (x["amount"] if x["dir"] == "in" else -x["amount"]), 2)
            x["balance"] = bal
            x.pop("at", None)
        out["lines"] = lines[-500:]
    return out


# ───────────── the overdraft ─────────────
async def open_overdrafts(db) -> List[Dict[str, Any]]:
    """The overdraft and cash-credit limits in use, oldest first. Payments marked "Overdraft account" belong to the first."""
    from loans import REVOLVING
    return await db.loans.find({"loan_type": {"$in": list(REVOLVING)}, "status": {"$in": [None, "active"]}}).sort([("created_at", 1), ("_id", 1)]).to_list(None)


async def od_moves(db, loan: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the other pages paid from this overdraft, or put into it, as rows for its own history (loans.apply_payments): `spent`
    raises what is used, `received` lowers it. What was entered on the Loans page itself is there already."""
    first = await open_overdrafts(db)
    if not first or first[0]["_id"] != loan["_id"]:
        return []
    since = ist_day(loan.get("disbursal_date")) or None
    rows = []
    for kind, moved in (("spent", await outflows(db, None, since)), ("received", await receipts(db, None, since))):
        for r in moved:
            if r["mode"] == "od" and r["kind"] not in ("loan", "loan_interest", "loan_principal"):
                rows.append({"id": r["id"], "kind": kind, "auto": True, "amount": r["amount"], "date": r["day"], "created_at": r["at"], "by": r["by"], "link": r["link"],
                             "what": ", ".join(x for x in (r["what"], r["ref"]) if x)})
    return rows


async def overdrafts(db) -> List[Dict[str, Any]]:
    """Each overdraft in three figures that are never mixed: the limit the bank gave, how much of it is used, and what can still be
    used. `entered` is False until somebody has typed what the bank statement says (a limit typed in as "used" isn't that)."""
    from loans import apply_payments
    out = []
    for x in await open_overdrafts(db):
        pays = await db.loan_payments.find({"loan_id": str(x["_id"])}).to_list(None)
        out.append(overdraft_view(x, apply_payments(x, pays + await od_moves(db, x)), pays))
    return out


def overdraft_view(loan: Dict[str, Any], state: Dict[str, Any], pays: List[Dict[str, Any]]) -> Dict[str, Any]:
    limit, used = _f(loan.get("principal")), state["balance"]
    said = max((p for p in pays if p.get("kind") == "balance"), key=lambda p: (str(p.get("date")), str(p.get("created_at") or "")), default=None)
    opening = _f(loan.get("disbursed_amount"))
    entered = bool(said) or 0 <= opening < limit - 1 or not limit
    as_of = ist_day((said or {}).get("date")) or ist_day(loan.get("disbursal_date"))
    since = [p for p in state["payments"] if p.get("kind") != "balance" and (str(p.get("date"))[:10], str(p.get("created_at") or "")) > (as_of, str((said or loan).get("created_at") or ""))]
    return {"id": str(loan["_id"]), "name": loan.get("lender") or "Overdraft", "limit": round(limit, 2), "used": round(used, 2), "available": round(limit - used, 2), "entered": entered,
            "used_pct": round(used / limit * 100, 1) if limit else None, "over_limit": used > limit + 1, "as_of": as_of, "stated": round(_f(said["amount"]), 2) if said else round(opening, 2),
            "moves": len(since), "rate": _f(loan.get("interest_rate")), "interest_month": round(max(used, 0) * _f(loan.get("interest_rate")) / 1200, 2)}


KIND_LABEL = {"sale": "Direct sale", "project": "Project payment", "credit": "Customer due", "amc": "Maintenance contract", "online": "Online order", "other_in": "Other money received",
              "loan": "Taken from the overdraft", "capital": "Investor", "refund": "Refund to a customer", "salary": "Salaries", "advance": "Salary advance", "loan_interest": "Loan interest", "loan_principal": "Loan repaid",
              "payout": "Investor payout", "odoo_in": "Received in Odoo", "odoo_out": "Supplier paid in Odoo", **OUT_ENTRIES, "operational_expense": "Expense", "marketing_expense": "Marketing", "partner_payment": "Subcontractor payment", "vendor_payment": "Supplier payment"}


# ───────────── what customers owe ─────────────
CREDIT_OPEN = ("open", "active", "outstanding", "overdue")          # the last three are the older words for the same thing
AGE_BANDS = [("0_30", "Up to 30 days", 0, 30), ("31_60", "31–60 days", 31, 60), ("61_90", "61–90 days", 61, 90), ("90_plus", "Over 90 days", 91, 10 ** 6)]
BILL_EVERY = {"monthly": 1, "quarterly": 3, "half-yearly": 6, "annual": 12}


async def credit_days(db) -> int:
    """Days a customer gets to pay when no due date was agreed (Settings → Targets & rounding; 30 to start with)."""
    cfg = await db.pricing_config.find_one({"key": "defaults"}, {"credit_days": 1}) or {}
    v = cfg.get("credit_days")
    return int(v) if v is not None and 0 <= _f(v) <= 365 else 30


def _plus(day: str, n: int) -> str:
    d = to_day(day)
    return (d + timedelta(days=n)).isoformat() if d else ""


def credit_due_on(c: Dict[str, Any], days: int) -> str:
    return ist_day(c.get("due_date")) or _plus(credit_billed_on(c), days)


def credit_billed_on(c: Dict[str, Any]) -> str:
    return ist_day(c.get("bill_date")) or ist_day(c.get("created_at"))


def credit_paid(c: Dict[str, Any]) -> float:
    return _f(c.get("amount_paid") if c.get("amount_paid") is not None else c.get("paid_amount"))


def amc_billed(c: Dict[str, Any], gst: float, today: date) -> Tuple[float, str]:
    """(billed so far incl. GST, the day of the latest bill): a yearly contract is billed at the start, a monthly one each month."""
    start = to_day(c.get("start_date"))
    whole = contract_value(c, gst)["total"]
    if not start or start > today or whole <= 0:
        return 0.0, ""
    every = BILL_EVERY.get(str(c.get("billing_frequency") or "annual"), 12)
    months = max(int(_f(c.get("duration_months")) or 12), 1)
    bills = max(math.ceil(months / every), 1)
    n = 1
    while n < bills and add_months(start, n * every) <= today:
        n += 1
    return round(whole * n / bills, 2), add_months(start, (n - 1) * every).isoformat()


def amc_next_bill(c: Dict[str, Any], today: date) -> Optional[str]:
    """The day the next bill of a contract falls due; None once every one has been raised."""
    start = to_day(c.get("start_date"))
    if not start:
        return None
    every = BILL_EVERY.get(str(c.get("billing_frequency") or "annual"), 12)
    for n in range(max(math.ceil(max(int(_f(c.get("duration_months")) or 12), 1) / every), 1)):
        day = add_months(start, n * every)
        if day > today:
            return day.isoformat()
    return None


async def paid_by_project(db, ids: Optional[Iterable[str]] = None) -> Dict[str, Dict[str, float]]:
    """{project id: {customer: ₹, subsidy: ₹}} — what has been received on each project."""
    q: Dict[str, Any] = {"project_id": {"$in": list(ids)} if ids is not None else {"$nin": [None, ""]}, "voided": {"$ne": True}}
    out: Dict[str, Dict[str, float]] = {}
    async for p in db.payments.find(q, {"project_id": 1, "amount": 1, "payer": 1}):
        row = out.setdefault(str(p["project_id"]), {"customer": 0.0, "subsidy": 0.0})
        row["subsidy" if p.get("payer") == "subsidy" else "customer"] += _f(p.get("amount"))
    return out


async def dues(db, loc: Optional[Dict[str, Any]] = None, today: Optional[date] = None, include_running: bool = True, ours_only: bool = False) -> List[Dict[str, Any]]:
    """Every unpaid bill, biggest delay first. `running` rows are approved projects still being installed: money to collect as the
    work goes on, not a late bill. Rows of type "odoo" are bills that are only in Odoo (when they are counted here); they are paid there."""
    loc, today = loc or {}, today or today_ist()
    grace = await credit_days(db)
    rows: List[Dict[str, Any]] = []

    def add(type_, id_, customer, phone, total, paid, billed_on, due_on, link, ref=None, where=None, running=False, **extra):
        balance = round(total - paid, 2)
        if balance < 1:
            return
        rows.append({"type": type_, "id": str(id_), "ref": ref, "customer": (customer or "Customer").strip(), "phone": phone or "", "location_id": str(where or ""), "total": round(total, 2),
                     "paid": round(paid, 2), "balance": balance, "billed_on": billed_on, "due_on": due_on, "age_days": max(days_between(billed_on, today), 0),
                     "overdue_days": 0 if running or not due_on else max(days_between(due_on, today), 0), "running": running, "link": link, **extra})

    covered_sales = set()
    async for c in db.customer_credits.find({**loc, "status": {"$in": list(CREDIT_OPEN)}}):
        if c.get("reference_type") == "sale" and c.get("reference_id"):
            covered_sales.add(str(c["reference_id"]))
        add("credit", c["_id"], c.get("customer_name"), c.get("customer_phone"), _f(c.get("total_amount")), credit_paid(c), credit_billed_on(c), credit_due_on(c, grace),
            f"/dashboard/credits?section=dues&due={c['_id']}", c.get("invoice_number") or c.get("invoice_ref"), c.get("location_id"), from_sale=c.get("reference_type") == "sale",
            notes=c.get("notes"), due_date=c.get("due_date"), interest_rate_override=c.get("interest_rate_override"))

    async for s in db.sales.find({**loc, "status": {"$nin": ["cancelled", "returned"]}, "source": {"$ne": "odoo"}, "balance_due": {"$gte": 1}},
                                 {"customer": 1, "grand_total": 1, "amount_paid": 1, "sale_date": 1, "created_at": 1, "invoice_number": 1, "location_id": 1}):
        if str(s["_id"]) not in covered_sales:           # a bill raised after it was paid in full had no dues record
            c = s.get("customer") or {}
            add("sale", s["_id"], c.get("name"), c.get("phone"), _f(s.get("grand_total")), _f(s.get("amount_paid")), sale_day(s), _plus(sale_day(s), grace),
                f"/dashboard/sales?sale={s['_id']}", s.get("invoice_number"), s.get("location_id"))

    projects = await db.projects.find({**loc, "status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
    paid = await paid_by_project(db, [str(p["_id"]) for p in projects])
    for p in projects:
        pid = str(p["_id"])
        price, got, c = project_price(p), paid.get(pid) or {"customer": 0.0, "subsidy": 0.0}, p.get("customer") or {}
        billed_on = ist_day(p.get("invoice_date")) or installed_day(p)
        running = not billed_on
        args = {"ref": p.get("reference_number"), "where": p.get("location_id"), "running": running}
        ours = min(project_subsidy(p), price) if subsidy_paid_to_us(p) else 0.0
        if running and not include_running:
            continue
        start = billed_on or won_day(p)
        add("project", pid, c.get("name"), c.get("phone"), price - ours, got["customer"], start, _plus(start, grace), f"/dashboard/projects/{pid}", **args)
        if ours:
            add("project", pid, f"Subsidy for {c.get('name') or 'customer'}", "", ours, got["subsidy"], start, "", f"/dashboard/projects/{pid}", payer="subsidy", **args)

    gst = await amc_gst_pct(db)
    contracts = await db.amc_contracts.find({**loc, "status": {"$ne": "cancelled"}}, {**AMC_FIELDS, "billing_frequency": 1}).to_list(None)
    got_amc = await paid_by_contract(db, [str(c["_id"]) for c in contracts])
    for c in contracts:
        billed, on = amc_billed(c, gst, today)
        if billed:
            add("amc", c["_id"], c.get("customer_name"), c.get("contact"), billed, got_amc.get(str(c["_id"]), 0.0), on, _plus(on, grace), f"/dashboard/amc?contract={c['_id']}", c.get("contract_number"), c.get("location_id"))
    for b in [] if ours_only else (await only_in_odoo(db))["bills"]:
        if _in_branch(loc, b.get("location_id")):
            add("odoo", f"odoo-{b['odoo_id']}", b["who"], b.get("phone"), b["amount"], b["paid"], b["day"], b.get("due_on") or _plus(b["day"], grace), "/dashboard/odoo-match?tab=sales", b.get("number"), b.get("location_id"))
    rows.sort(key=lambda r: (r["running"], -r["overdue_days"], -r["balance"]))
    return rows


async def paid_by_contract(db, ids: Iterable[str]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    async for p in db.payments.find({"amc_contract_id": {"$in": list(ids)}, "voided": {"$ne": True}}, {"amc_contract_id": 1, "amount": 1}):
        out[str(p["amc_contract_id"])] = out.get(str(p["amc_contract_id"]), 0.0) + _f(p.get("amount"))
    return out


def by_customer(rows: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """{customer key: their rows of dues()}. A bill without a phone goes with the one customer of that name who has one."""
    phones: Dict[str, set] = {}
    for r in rows:
        if phone_key(r["phone"]):
            phones.setdefault(customer_key(r["customer"]), set()).add(phone_key(r["phone"]))
    out: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        k = customer_key(r["customer"], r["phone"])
        same = phones.get(k) or () if not phone_key(r["phone"]) else ()
        out.setdefault(next(iter(same)) if len(same) == 1 else k, []).append(r)
    return out


def owed_summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The headline: owed now (bills), how much of it is late, by age, by customer — and separately what running projects will bring."""
    now = [r for r in rows if not r["running"]]
    people = by_customer(now)
    late = [r for r in now if r["overdue_days"] > 0]
    return {"total": round(sum(r["balance"] for r in now), 2), "customers": len(people), "bills": len(now),
            "overdue": round(sum(r["balance"] for r in late), 2), "overdue_bills": len(late), "overdue_customers": sum(1 for v in people.values() if any(r["overdue_days"] > 0 for r in v)),
            "running": round(sum(r["balance"] for r in rows if r["running"]), 2), "running_projects": len({r["id"] for r in rows if r["running"]}),
            "bands": [{"key": k, "label": lab, "value": round(sum(r["balance"] for r in now if a <= r["age_days"] <= z), 2)} for k, lab, a, z in AGE_BANDS],
            "top": sorted(({"name": v[0]["customer"], "value": round(sum(r["balance"] for r in v), 2)} for v in people.values()), key=lambda x: -x["value"])[:5]}


def phone_key(v: Any) -> str:
    """The last ten digits, so +91 98765 43210 and 9876543210 are one phone. 0000000000 is nobody's phone: two customers who
    both have it are not one customer."""
    d = re.sub(r"\D", "", str(v or ""))[-10:]
    return d if len(d) == 10 and len(set(d)) > 1 else ""


def customer_key(name: Any, phone: Any = None) -> str:
    """One customer: by phone when there is one, else by the letters of the name."""
    return phone_key(phone) or re.sub(r"[^a-z0-9]", "", re.sub(r"^\s*(m/s|mrs?|ms|dr|thiru|tmt|selvi)\b[.\s]*", "", str(name or "").lower())) or "customer"
