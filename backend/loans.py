"""Loans (Oct 2026): the company's borrowings — term loans, vehicle and equipment loans, working-capital limits.

* Each loan keeps its terms (amount, rate, tenure, EMI day) and the payments made against it.
* An EMI payment is split into interest (balance × monthly rate) and principal; a prepayment is all principal;
  interest-only and charges payments don't reduce the balance; a drawdown (OD / CC limit) raises it.
* An overdraft has three figures: the limit, what is used and what is left. They start from the last bank statement and follow
  what is paid from it and into it, also on other pages (money.overdrafts).
* The schedule shows what is still to come (EMI, interest, principal, balance) from today's balance.
* EMIs plan bell notes 3 days before; the event calendar shows every EMI date.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import money
import notify
import twice
from dates import ist_day
from guard import not_twice

LOAN_TYPES = ("term_loan", "working_capital", "od_cc", "vehicle", "equipment", "business", "property", "other")
REVOLVING = ("working_capital", "od_cc")
PAY_KINDS = ("emi", "prepayment", "interest", "charges", "drawdown", "repayment", "balance")
VIA = ("bank", "cash", "od")          # where the money of an entry came from or went to; od = the bank took it from the overdraft itself


def _f(v, d: float = 0.0) -> float:
    try:
        x = float(v)
        return x if math.isfinite(x) else d
    except (TypeError, ValueError):
        return d


def emi_amount(principal: float, annual_rate_pct: float, months: int) -> float:
    """Equal monthly instalment on a reducing balance. Pure.  EMI = P·r·(1+r)^n / ((1+r)^n − 1), r = rate/12."""
    p, n = max(_f(principal), 0.0), max(int(months or 0), 0)
    if p <= 0 or n <= 0:
        return 0.0
    r = _f(annual_rate_pct) / 1200
    if r == 0:
        return round(p / n, 2)
    k = (1 + r) ** n
    return round(p * r * k / (k - 1), 2)


def add_months(d: date, months: int, day: Optional[int] = None) -> date:
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(day or d.day, last))


def schedule(balance: float, annual_rate_pct: float, emi: float, first_due: date, max_rows: int = 480, emi_day: Optional[int] = None) -> List[Dict[str, Any]]:
    """From a balance, the instalments to come until it is paid off (the last one is smaller). Pure."""
    rows: List[Dict[str, Any]] = []
    bal, r = max(_f(balance), 0.0), _f(annual_rate_pct) / 1200
    if bal <= 0 or emi <= 0:
        return rows
    if emi <= bal * r:   # the EMI doesn't even cover the interest — the loan would never close
        return rows
    d = first_due
    for i in range(max_rows):
        interest = round(bal * r, 2)
        pay = round(min(emi, bal + interest), 2)
        principal = round(pay - interest, 2)
        bal = round(max(bal - principal, 0.0), 2)
        rows.append({"n": i + 1, "date": d.isoformat(), "emi": pay, "interest": interest, "principal": principal, "balance": bal})
        if bal <= 0.5:
            rows[-1]["balance"] = 0.0
            break
        d = add_months(d, 1, emi_day)
    return rows


def apply_payments(loan: Dict[str, Any], payments: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Walk the payments in date order and split each one; return the balance and the totals. Pure.

    emi        → interest = balance × monthly rate (for each month since the last EMI, at least one), rest is principal
    prepayment → all principal          repayment (OD/CC) → all principal
    interest   → all interest            charges → neither          drawdown → balance goes up
    balance    → what the bank statement of an OD / CC account says on that day; no money moves
    spent / received → paid from, or put into, the overdraft on another page (money.od_moves)
    An overdraft's own interest and charges are taken from the overdraft (via od), so they raise what is used. Its balance can go
    below zero: that is money of ours in the account."""
    r = _f(loan.get("interest_rate")) / 1200
    revolving = loan.get("loan_type") in REVOLVING
    bal = _f(loan["disbursed_amount"]) if loan.get("disbursed_amount") is not None else _f(loan.get("principal"))
    last = notify.to_date(loan.get("disbursal_date"))
    totals = {"interest_paid": 0.0, "principal_paid": 0.0, "charges_paid": 0.0, "drawn": 0.0}
    split = []
    interest_settled = False   # the last thing that settled interest was an interest-only payment
    for p in sorted(payments, key=lambda x: (str(x.get("date")), str(x.get("created_at") or ""))):
        amt, kind, d = _f(p.get("amount")), p.get("kind"), notify.to_date(p.get("date"))
        interest = principal = 0.0
        if kind == "emi":
            months = 1
            if last and d:
                # an interest-only payment already paid the interest up to its date, so only the months since then
                # count (none, if it was this month) — before, the EMI charged those months' interest a second time
                months = max(0 if interest_settled else 1, round((d - last).days / 30.4))
            interest = round(min(amt, bal * r * months), 2)
            principal = round(min(amt - interest, bal), 2)
            last = d or last
            interest_settled = False
        elif kind in ("prepayment", "repayment"):
            principal = amt if revolving else round(min(amt, bal), 2)
        elif kind == "received":
            bal -= amt
        elif kind == "interest":
            interest = amt
            last = d or last          # interest is paid up to this date
            interest_settled = True
            bal += amt if p.get("via") == "od" else 0
        elif kind == "drawdown":
            bal += amt
            totals["drawn"] += amt
        elif kind == "spent":
            bal += amt
        elif kind == "balance":
            bal = amt
        if kind == "charges":
            totals["charges_paid"] += amt
            bal += amt if p.get("via") == "od" else 0
        bal = round(bal - principal if revolving else max(bal - principal, 0.0), 2)
        totals["interest_paid"] += interest
        totals["principal_paid"] += principal
        split.append({**p, "interest_part": interest, "principal_part": principal, "balance_after": bal})
    return {"balance": round(bal, 2), **{k: round(v, 2) for k, v in totals.items()}, "payments": split}


def next_due(loan: Dict[str, Any], today: date, payments: Any = ()) -> Optional[date]:
    """The next EMI date on or after today (EMI day each month, from the first EMI date), past any month whose EMI was already
    paid ahead of its day. Pure."""
    first = notify.to_date(loan.get("first_emi_date"))
    if not first:
        return None
    day = int(loan.get("emi_day") or first.day)
    d = first
    if first < today:
        d = add_months(date(today.year, today.month, 1), 0, day)
        d = d if d >= today else add_months(d, 1, day)
    paid = {str(p.get("date"))[:7] for p in payments if p.get("kind") == "emi"}
    while d.isoformat()[:7] in paid:
        d = add_months(d, 1, day)
    return d


def fy_start(today: date) -> date:
    return date(today.year if today.month >= 4 else today.year - 1, 4, 1)


class LoanIn(BaseModel):
    lender: str = Field(min_length=2, max_length=100)
    loan_type: str = "term_loan"
    reference: Optional[str] = None                 # the bank's loan / account reference
    purpose: Optional[str] = None
    principal: float = Field(gt=0)                  # sanctioned amount (limit for OD / CC)
    disbursed_amount: Optional[float] = None
    disbursal_date: str
    interest_rate: float = Field(ge=0, le=60)        # % a year
    rate_type: str = "fixed"                         # fixed | floating
    tenure_months: Optional[int] = Field(default=None, ge=1, le=480)
    emi_amount: Optional[float] = None               # leave blank to work it out
    emi_day: Optional[int] = Field(default=None, ge=1, le=31)
    first_emi_date: Optional[str] = None
    processing_fee: Optional[float] = None
    security: Optional[str] = None
    contact: Optional[str] = None
    documents: List[str] = []
    notes: Optional[str] = None


class PaymentIn(BaseModel):
    date: str
    amount: float                                    # a statement balance can be below zero: our own money in the account
    kind: str = "emi"
    via: Optional[str] = None                        # overdraft: bank | cash | od; left out = the usual one for the kind
    reference: Optional[str] = None
    notes: Optional[str] = None
    anyway: bool = False                             # a second EMI in the same month, and it is right


class CloseIn(BaseModel):
    closed_on: str
    how: str = "closed"                              # closed | foreclosed
    notes: Optional[str] = None


def create_router(db, get_current_user, require_role, create_audit_log, get_permissions, check_module_permission: Callable):
    router = APIRouter()

    async def _gate(request: Request, action: str = "view") -> Dict[str, Any]:
        user = await get_current_user(request)
        if user["role"] != "admin" and not await check_module_permission(user, "module_loans", action):
            raise HTTPException(status_code=403, detail="Your role can't see loans. An admin can change this in Settings → Permissions.")
        return user

    def _oid(v: str) -> ObjectId:
        if not v or not ObjectId.is_valid(v):
            raise HTTPException(status_code=404, detail="Loan not found")
        return ObjectId(v)

    async def _loan(loan_id: str) -> Dict[str, Any]:
        l = await db.loans.find_one({"_id": _oid(loan_id)})
        if not l:
            raise HTTPException(status_code=404, detail="Loan not found")
        return l

    def _clean(body: LoanIn) -> Dict[str, Any]:
        if body.loan_type not in LOAN_TYPES:
            raise HTTPException(status_code=400, detail="Unknown loan type")
        if body.rate_type not in ("fixed", "floating"):
            raise HTTPException(status_code=400, detail="Rate type must be fixed or floating")
        disb = notify.to_date(body.disbursal_date)
        if not disb:
            raise HTTPException(status_code=400, detail="Disbursal date must be a date (YYYY-MM-DD)")
        first = notify.to_date(body.first_emi_date) if body.first_emi_date else None
        if body.first_emi_date and not first:
            raise HTTPException(status_code=400, detail="First EMI date must be a date (YYYY-MM-DD)")
        if body.loan_type in REVOLVING and body.disbursed_amount is None:
            raise HTTPException(status_code=400, detail="Enter how much of the limit is used now (0 if none)")
        disbursed = _f(body.disbursed_amount) if body.loan_type in REVOLVING else _f(body.disbursed_amount) or body.principal
        if not 0 <= disbursed <= 1e12:
            raise HTTPException(status_code=400, detail="That amount doesn't look right")
        if disbursed > body.principal * 1.0001 and body.loan_type not in REVOLVING:
            raise HTTPException(status_code=400, detail="Disbursed amount can't be more than the sanctioned amount")
        doc = {**body.model_dump(), "lender": body.lender.strip(), "disbursed_amount": round(disbursed, 2)}
        if body.loan_type not in REVOLVING:
            if not body.tenure_months:
                raise HTTPException(status_code=400, detail="Enter the tenure in months")
            emi = _f(body.emi_amount) or emi_amount(disbursed, body.interest_rate, body.tenure_months)
            if emi <= disbursed * body.interest_rate / 1200:
                raise HTTPException(status_code=400, detail="That EMI doesn't cover the monthly interest. Check the EMI or the rate")
            doc["emi_amount"] = round(emi, 2)
            first = first or add_months(disb, 1, body.emi_day)
            doc["first_emi_date"] = first.isoformat()
            doc["emi_day"] = body.emi_day or first.day
            if first < disb:
                raise HTTPException(status_code=400, detail="The first EMI can't be before the disbursal")
        else:
            doc["emi_amount"] = None
        doc["documents"] = [p for p in body.documents if isinstance(p, str)][:12]
        return doc

    async def _payments(loan_id: str) -> List[Dict[str, Any]]:
        return [{**{k: v for k, v in p.items() if k != "_id"}, "id": str(p["_id"])} async for p in db.loan_payments.find({"loan_id": loan_id})]

    async def _moves(l: Dict[str, Any]) -> List[Dict[str, Any]]:
        """What other pages paid from an overdraft, or put into it."""
        return await money.od_moves(db, l) if l.get("loan_type") in REVOLVING and l.get("status", "active") == "active" else []

    def _summary(l: Dict[str, Any], pays: List[Dict[str, Any]], today: date, moves: List[Dict[str, Any]]) -> Dict[str, Any]:
        st = apply_payments(l, pays + moves)
        out = {k: v for k, v in l.items() if k != "_id"}
        out["id"] = str(l["_id"])
        out.update({"outstanding": st["balance"] if l.get("status", "active") == "active" else 0.0, "interest_paid": st["interest_paid"],
                    "principal_paid": st["principal_paid"], "charges_paid": st["charges_paid"], "payments_count": len(pays)})
        fy0 = fy_start(today).isoformat()
        out["interest_paid_fy"] = round(sum(p["interest_part"] for p in st["payments"] if str(p.get("date")) >= fy0), 2)
        nd = next_due(l, today, pays) if l.get("status", "active") == "active" and l.get("emi_amount") and st["balance"] > 0 else None
        out["next_due"] = nd.isoformat() if nd else None
        # missed: EMI dates already passed with no EMI paid that month
        missed = []
        first = notify.to_date(l.get("first_emi_date"))
        if first and l.get("emi_amount") and l.get("status", "active") == "active" and st["balance"] > 0:
            paid_months = {str(p.get("date"))[:7] for p in pays if p.get("kind") in ("emi", "prepayment")}
            d, day = first, int(l.get("emi_day") or first.day)
            while d < today and len(missed) < 24:
                if d.isoformat()[:7] not in paid_months:
                    missed.append(d.isoformat())
                d = add_months(d, 1, day)
        out["missed_emis"] = missed
        if l.get("emi_amount") and st["balance"] > 0 and l.get("status", "active") == "active":
            sch = schedule(st["balance"], _f(l.get("interest_rate")), _f(l.get("emi_amount")), nd or today, emi_day=l.get("emi_day"))
            out["emis_left"] = len(sch)
            out["closes_on"] = sch[-1]["date"] if sch else None
            out["interest_to_come"] = round(sum(r["interest"] for r in sch), 2)
            out["interest_next_12m"] = round(sum(r["interest"] for r in sch[:12]), 2)
        else:
            out["emis_left"] = 0
            out["closes_on"] = None
            out["interest_to_come"] = round(max(st["balance"], 0) * _f(l.get("interest_rate")) / 100, 2) if l.get("loan_type") in REVOLVING and l.get("status", "active") == "active" else 0.0
            out["interest_next_12m"] = out["interest_to_come"]
        if l.get("loan_type") in REVOLVING:          # limit, used and what is left, and how fresh they are: only the bank statement really knows
            v = money.overdraft_view(l, st, pays)
            out.update({"limit": v["limit"], "available": v["available"], "utilisation_pct": v["used_pct"], "over_limit": v["over_limit"], "balance_entered": v["entered"], "balance_as_of": v["as_of"], "moves": v["moves"]})
        return out

    async def _plan_notes(l: Dict[str, Any]) -> None:
        lid = str(l["_id"])
        await notify.clear(db, "loan_emi", "loan", lid)
        if l.get("status", "active") != "active" or not l.get("emi_amount"):
            return
        people = await notify.users_who_can(db, get_permissions, "module_loans")
        today = notify.today_ist()
        d = next_due(l, today, await _payments(lid))
        for _ in range(3):   # the next three EMIs; later ones are planned as payments come in
            if not d:
                break
            await notify.plan(db, kind="loan_emi", source_type="loan", source_id=lid, user_ids=people, tag=d.isoformat(),
                              title=f"EMI ₹{_f(l['emi_amount']):,.0f} to {l['lender']} on {d.strftime('%d %b')}",
                              message=f"{l.get('reference') or l['loan_type'].replace('_', ' ')}, keep the balance in the account",
                              link=f"/dashboard/loans?loan={lid}", notify_at=notify.morning_of(max(d - timedelta(days=3), today)))
            d = add_months(d, 1, l.get("emi_day"))

    @router.get("/loans")
    async def list_loans(request: Request, status: Optional[str] = None):
        await _gate(request)
        today = notify.today_ist()
        q = {"status": status} if status else {}
        pays: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        async for p in db.loan_payments.find({}):
            pays[p["loan_id"]].append({**{k: v for k, v in p.items() if k != "_id"}, "id": str(p["_id"])})
        rows = [_summary(l, pays.get(str(l["_id"]), []), today, await _moves(l)) async for l in db.loans.find(q).sort("disbursal_date", -1)]
        active = [r for r in rows if r.get("status", "active") == "active"]
        total_out = sum(r["outstanding"] for r in active)
        months = []
        d0 = date(today.year, today.month, 1)
        for i in range(12):
            m = add_months(d0, i, 1)
            months.append({"month": m.isoformat()[:7], "emi": 0.0, "interest": 0.0, "principal": 0.0})
        for l in active:
            if l["outstanding"] <= 0:
                continue
            if not l.get("emi_amount"):         # an OD / CC limit: a month's interest on what is used today
                for m in months:
                    m["interest"] += max(l["outstanding"], 0) * _f(l.get("interest_rate")) / 1200
                continue
            for r in schedule(l["outstanding"], _f(l.get("interest_rate")), _f(l.get("emi_amount")), notify.to_date(l["next_due"]) or today, emi_day=l.get("emi_day")):
                k = r["date"][:7]
                row = next((m for m in months if m["month"] == k), None)
                if row:
                    row["emi"] += r["emi"]
                    row["interest"] += r["interest"]
                    row["principal"] += r["principal"]
        by_lender: Dict[str, float] = defaultdict(float)
        for r in active:
            by_lender[r["lender"]] += r["outstanding"]
        return {
            "rows": rows,
            "totals": {"active": len(active), "outstanding": round(total_out, 2),
                       "limit": round(sum(r["limit"] for r in active if "limit" in r), 2), "used": round(sum(r["outstanding"] for r in active if "limit" in r), 2),
                       "available": round(sum(r["available"] for r in active if "limit" in r), 2),
                       "monthly_emi": round(sum(_f(r.get("emi_amount")) for r in active if r["outstanding"] > 0), 2),
                       "interest_paid_fy": round(sum(r["interest_paid_fy"] for r in rows), 2),
                       "interest_next_12m": round(sum(r["interest_next_12m"] for r in active), 2),
                       "avg_rate": round(sum(_f(r.get("interest_rate")) * r["outstanding"] for r in active) / total_out, 2) if total_out else None,
                       "missed": sum(len(r["missed_emis"]) for r in active),
                       "next_due": min((r["next_due"] for r in active if r.get("next_due")), default=None)},
            "next_12_months": [{**m, **{k: round(m[k], 2) for k in ("emi", "interest", "principal")}} for m in months],
            "by_lender": [{"lender": k, "outstanding": round(v, 2)} for k, v in sorted(by_lender.items(), key=lambda kv: -kv[1])],
        }

    @router.post("/loans")
    async def add_loan(body: LoanIn, request: Request):
        user = await _gate(request, "create")
        doc = {**_clean(body), "status": "active", "created_by": user["name"], "created_at": notify.now_utc().isoformat()}
        res = await db.loans.insert_one(doc)
        doc["_id"] = res.inserted_id
        await _plan_notes(doc)
        await create_audit_log(user["id"], user["name"], "loan_added", "loan", str(res.inserted_id), None,
                               {"lender": doc["lender"], "amount": doc["disbursed_amount"], "rate": doc["interest_rate"]})
        return _summary(doc, [], notify.today_ist(), await _moves(doc))

    @router.post("/loans/emi-preview")
    async def emi_preview(request: Request):
        await _gate(request)
        try:
            b = await request.json()
        except Exception:
            b = None
        if not isinstance(b, dict):
            raise HTTPException(status_code=400, detail="Send the amount, interest rate and tenure in months")
        amt, rate, months = _f(b.get("amount")), _f(b.get("interest_rate")), int(_f(b.get("tenure_months")))
        # the same limits as a saved loan — a 10^20-month tenure overflowed the EMI formula into a server error
        if amt < 0 or amt > 1e12 or not 0 <= rate <= 60 or not 0 <= months <= 480:
            raise HTTPException(status_code=400, detail="Use an amount above 0, a rate of 0–60% a year and a tenure of up to 480 months")
        emi = emi_amount(amt, rate, months)
        total = round(emi * months, 2)
        return {"emi": emi, "total_payable": total, "total_interest": round(total - amt, 2)}

    @router.get("/loans/{loan_id}")
    async def get_loan(loan_id: str, request: Request):
        await _gate(request)
        l = await _loan(loan_id)
        pays, moves = await _payments(loan_id), await _moves(await _loan(loan_id))
        today = notify.today_ist()
        out = _summary(l, pays, today, moves)
        st = apply_payments(l, pays + moves)
        out["payments"] = sorted(st["payments"], key=lambda p: (str(p.get("date")), str(p.get("created_at") or "")), reverse=True)
        out["schedule"] = (schedule(out["outstanding"], _f(l.get("interest_rate")), _f(l.get("emi_amount")), notify.to_date(out["next_due"]) or today, emi_day=l.get("emi_day"))
                           if l.get("emi_amount") and out["outstanding"] > 0 else [])
        return out

    @router.put("/loans/{loan_id}")
    async def edit_loan(loan_id: str, body: LoanIn, request: Request):
        user = await _gate(request, "edit")
        cur = await _loan(loan_id)
        doc = _clean(body)
        doc["updated_at"] = notify.now_utc().isoformat()
        await db.loans.update_one({"_id": cur["_id"]}, {"$set": doc})
        fresh = await db.loans.find_one({"_id": cur["_id"]})
        await _plan_notes(fresh)
        await create_audit_log(user["id"], user["name"], "loan_updated", "loan", loan_id, {"rate": cur.get("interest_rate"), "emi": cur.get("emi_amount")},
                               {"rate": doc["interest_rate"], "emi": doc.get("emi_amount")})
        return _summary(fresh, await _payments(loan_id), notify.today_ist(), await _moves(fresh))

    @router.post("/loans/{loan_id}/payments")
    async def add_payment(loan_id: str, body: PaymentIn, request: Request):
        user = await _gate(request, "edit")
        l = await _loan(loan_id)
        if body.kind == "emi":
            await twice.emi(db, loan_id, body.date, body.anyway)
        doc = await record(l, body.kind, body.amount, body.date, user, body.via, body.reference, body.notes)
        await create_audit_log(user["id"], user["name"], f"loan_{body.kind}", "loan", loan_id, None, {"amount": doc["amount"], "date": doc["date"]})
        return await get_loan(loan_id, request)

    async def record(l: Dict[str, Any], kind: str, amount: float, day: str, user: Dict[str, Any], via: Optional[str] = None, reference: Optional[str] = None, notes: Optional[str] = None) -> Dict[str, Any]:
        """One entry on a loan. Accounts → Between our accounts uses it too, for money taken from or paid into the overdraft."""
        loan_id, revolving = str(l["_id"]), l.get("loan_type") in REVOLVING
        if kind not in PAY_KINDS:
            raise HTTPException(status_code=400, detail="Unknown payment kind")
        if not math.isfinite(amount) or abs(amount) > 1e12 or amount <= 0 and kind != "balance":
            raise HTTPException(status_code=400, detail="The amount must be more than ₹0")
        if via not in (None, "") + VIA or via == "od" and (not revolving or kind not in ("interest", "charges")):
            raise HTTPException(status_code=400, detail="Say whether it went through the bank account or cash")
        via = via or ("od" if revolving and kind in ("interest", "charges") else "bank")
        d = notify.to_date(day)
        if not d:
            raise HTTPException(status_code=400, detail="Payment date must be a date (YYYY-MM-DD)")
        if d > notify.today_ist():
            raise HTTPException(status_code=400, detail="That date is in the future")
        if d < (notify.to_date(l.get("disbursal_date")) or d):
            raise HTTPException(status_code=400, detail="That date is before the loan was disbursed")
        if kind in ("drawdown", "balance", "repayment") and not revolving:
            raise HTTPException(status_code=400, detail="That is for working-capital / OD / CC limits")
        if l.get("status", "active") != "active":
            raise HTTPException(status_code=400, detail="This loan is closed")
        st = apply_payments(l, await _payments(loan_id) + await _moves(l))
        if kind == "drawdown" and st["balance"] + amount > _f(l.get("principal")) * 1.0001:
            left = max(_f(l.get("principal")) - st["balance"], 0)
            raise HTTPException(status_code=400, detail=f"Only {money.money(left)} of the {money.money(_f(l.get('principal')))} limit is left to use. If that isn't right, enter today's balance from the bank statement first")
        if kind in ("prepayment", "repayment") and amount > st["balance"] + 1:
            raise HTTPException(status_code=400, detail=f"More than the balance of ₹{st['balance']:,.0f}" + (". If that isn't right, enter today's balance from the bank statement first" if revolving else ""))
        doc = {"loan_id": loan_id, "date": d.isoformat(), "amount": round(amount, 2), "kind": kind, "via": via, "reference": reference,
               "notes": notes, "by": user["name"], "created_at": notify.now_utc().isoformat()}
        async with not_twice(db, f"loan:{loan_id}:{kind}:{doc['amount']}:{doc['date']}", "This entry"):
            await db.loan_payments.insert_one(doc)
        await _plan_notes(l)
        return doc

    @router.delete("/loans/{loan_id}/payments/{payment_id}")
    async def delete_payment(loan_id: str, payment_id: str, request: Request):
        user = await get_current_user(request)
        if user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Only an admin can remove a loan payment")
        p = await db.loan_payments.find_one({"_id": ObjectId(payment_id), "loan_id": loan_id}) if ObjectId.is_valid(payment_id) else None
        if not p:
            raise HTTPException(status_code=404, detail="Payment not found")
        await db.loan_payments.delete_one({"_id": p["_id"]})
        await _plan_notes(await _loan(loan_id))
        await create_audit_log(user["id"], user["name"], "loan_payment_removed", "loan", loan_id, {k: v for k, v in p.items() if k != "_id"}, None)
        return {"ok": True}

    @router.post("/loans/{loan_id}/close")
    async def close_loan(loan_id: str, body: CloseIn, request: Request):
        user = await _gate(request, "edit")
        l = await _loan(loan_id)
        d = notify.to_date(body.closed_on)
        if not d or body.how not in ("closed", "foreclosed"):
            raise HTTPException(status_code=400, detail="Give the closing date (and closed / foreclosed)")
        st = apply_payments(l, await _payments(loan_id) + await _moves(l))
        if st["balance"] > 1 and body.how == "closed":
            raise HTTPException(status_code=400, detail=f"₹{st['balance']:,.0f} is still outstanding. Record the last payment, or choose foreclosed")
        await db.loans.update_one({"_id": l["_id"]}, {"$set": {"status": body.how, "closed_on": d.isoformat(), "close_notes": body.notes}})
        await notify.clear(db, "loan_emi", "loan", loan_id)
        await create_audit_log(user["id"], user["name"], f"loan_{body.how}", "loan", loan_id, None, {"closed_on": d.isoformat(), "balance": st["balance"]})
        return {"ok": True}

    @router.delete("/loans/{loan_id}")
    async def delete_loan(loan_id: str, request: Request):
        user = await get_current_user(request)
        if user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Only an admin can delete a loan")
        l = await _loan(loan_id)
        n = (await db.loan_payments.delete_many({"loan_id": loan_id})).deleted_count
        await db.loans.delete_one({"_id": l["_id"]})
        await notify.clear(db, "loan_emi", "loan", loan_id)
        await create_audit_log(user["id"], user["name"], "loan_deleted", "loan", loan_id, {k: v for k, v in l.items() if k != "_id"}, None, f"{n} payments removed")
        return {"ok": True}

    async def calendar_items(start: date, end: date) -> List[Dict[str, Any]]:
        out = []
        async for l in db.loans.find({"status": "active", "emi_amount": {"$gt": 0}}):
            first = notify.to_date(l.get("first_emi_date"))
            if not first:
                continue
            d, day = first, int(l.get("emi_day") or first.day)
            while d <= end:
                if d >= start:
                    out.append({"date": d.isoformat(), "title": f"EMI ₹{_f(l['emi_amount']):,.0f}, {l['lender']}", "detail": l.get("reference"),
                                "source": "loans", "link": f"/dashboard/loans?loan={l['_id']}", "id": f"emi-{l['_id']}-{d.isoformat()}"})
                d = add_months(d, 1, day)
        return out

    router.calendar_items = calendar_items
    router.record = record
    return router
