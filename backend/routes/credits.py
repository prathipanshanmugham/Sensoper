"""What customers owe: dues typed in here (old bills, work billed elsewhere) and the ones a direct sale leaves behind."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core import create_audit_log, db, get_current_user, project_in_scope, require_module
from credit_interest import annotate_credit, load_rate_inputs
from dates import now_iso, to_day, today_ist
from guard import not_twice, oid
from locations import location_allowed, location_scope_filter
from models import CreditPaymentCreate, CustomerCreditCreate
from money import CREDIT_OPEN, clean_amount, clean_day, credit_days, credit_due_on, credit_paid
from money_moves import credit_out, credit_payments, move_credit_to_project, pay_credit, write_off
import twice

router = APIRouter()


def _due_date(value: Optional[str]) -> str:
    if not value:
        return ""
    d = to_day(value)
    if not d:
        raise HTTPException(status_code=400, detail="Due date must be a date (YYYY-MM-DD)")
    return d.isoformat()


async def _credit_for(user: Dict[str, Any], credit_id: str) -> Dict[str, Any]:
    credit = await db.customer_credits.find_one({"_id": oid(credit_id, "Credit")})
    if not credit or not location_allowed(user, credit.get("location_id")):
        raise HTTPException(status_code=404, detail="Credit not found")
    return credit


@router.post("/credits")
async def create_credit(credit: CustomerCreditCreate, request: Request):
    """A bill that isn't in the system yet — a customer's balance from before, or work billed outside it."""
    user = await require_module(request, "module_credits", "create")
    total = clean_amount(credit.total_amount, "amount owed")
    name = credit.customer_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Enter the customer's name")
    await twice.due(db, name, credit.customer_phone, total, credit.invoice_ref, credit.anyway)
    doc = {
        "customer_name": name, "customer_phone": credit.customer_phone.strip(),
        "invoice_ref": credit.invoice_ref.strip(), "total_amount": total,
        "amount_paid": 0, "balance": total,
        "bill_date": clean_day(credit.bill_date, "The bill date"), "due_date": _due_date(credit.due_date), "status": "open", "notes": credit.notes,
        "location_id": user.get("default_location_id"),
        "created_by": user["id"], "created_by_name": user["name"],
        "created_at": now_iso()
    }
    async with not_twice(db, f"credit:{user['id']}:{name.lower()}:{total}", "This due", again=credit.anyway):
        result = await db.customer_credits.insert_one(doc)
    await create_audit_log(user["id"], user["name"], "create", "customer_credit", str(result.inserted_id), None, doc)
    return {"id": str(result.inserted_id), "message": "Credit created"}


@router.get("/credits")
async def list_credits(request: Request, status: str = None):
    """status: open (anything still to be paid) | overdue | closed | written_off | cancelled | all"""
    user = await get_current_user(request)
    credits = await db.customer_credits.find(location_scope_filter(user)).sort("created_at", -1).to_list(None)   # a branch sees its own customers' dues (and unassigned ones)
    now, today, days, rates = datetime.now(timezone.utc), today_ist().isoformat(), await credit_days(db), await load_rate_inputs(db)
    out = []
    for c in credits:
        # overdue from the day AFTER the due date in India; worked out now, so it doesn't wait for someone to open a list
        row = credit_out(c, credit_due_on(c, days), today)
        if status in ("active", "outstanding", "open") and row["status"] not in ("open", "overdue") or status not in (None, "", "all", "active", "outstanding", "open") and row["status"] != status:
            continue
        out.append({**row, **annotate_credit(row, rates["default_pct"], rates["customer_rates"], now)})
    return out


class CreditUpdate(BaseModel):
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    invoice_ref: Optional[str] = None
    total_amount: Optional[float] = None
    bill_date: Optional[str] = None
    due_date: Optional[str] = None
    notes: Optional[str] = None


class CreditRateIn(BaseModel):
    monthly_pct: Optional[float] = None  # None clears the override


@router.put("/credits/{credit_id}/interest-rate")
async def set_credit_interest_rate(credit_id: str, payload: CreditRateIn, request: Request):
    """Iter 54: per-record override of the implied credit-interest rate (reporting only)."""
    user = await require_module(request, "module_credits", "edit")
    credit = await _credit_for(user, credit_id)
    if payload.monthly_pct is not None and (payload.monthly_pct < 0 or payload.monthly_pct > 100):
        raise HTTPException(status_code=400, detail="monthly_pct must be between 0 and 100")
    upd = {"$set": {"interest_rate_override": payload.monthly_pct}} if payload.monthly_pct is not None else {"$unset": {"interest_rate_override": ""}}
    await db.customer_credits.update_one({"_id": credit["_id"]}, upd)
    await create_audit_log(user["id"], user["name"], "credit_interest_rate_override", "customer_credit", credit_id, None, {"monthly_pct": payload.monthly_pct}, "Credit interest rate override")
    return {"message": "Rate updated", "interest_rate_override": payload.monthly_pct}


class CustomerRateIn(BaseModel):
    customer_name: str
    monthly_pct: Optional[float] = None


@router.get("/credits/customer-rates")
async def list_customer_rates(request: Request):
    await get_current_user(request)
    return [{"customer_name": r.get("customer_name"), "customer_key": r["customer_key"], "monthly_pct": r["monthly_pct"]} async for r in db.customer_credit_rates.find({})]


@router.put("/credits/customer-rates")
async def set_customer_rate(payload: CustomerRateIn, request: Request):
    """Iter 54: per-customer override (applies to all of that customer's credit records without a record override)."""
    user = await require_module(request, "module_credits", "edit")
    key = payload.customer_name.strip().lower()
    if not key:
        raise HTTPException(status_code=400, detail="customer_name is required")
    if payload.monthly_pct is None:
        await db.customer_credit_rates.delete_one({"customer_key": key})
    else:
        if payload.monthly_pct < 0 or payload.monthly_pct > 100:
            raise HTTPException(status_code=400, detail="monthly_pct must be between 0 and 100")
        await db.customer_credit_rates.update_one({"customer_key": key}, {"$set": {"customer_name": payload.customer_name.strip(), "monthly_pct": payload.monthly_pct, "updated_by": user["id"], "updated_at": now_iso()}}, upsert=True)
    await create_audit_log(user["id"], user["name"], "customer_credit_rate_override", "customer_credit_rate", key, None, {"monthly_pct": payload.monthly_pct}, "Customer credit interest rate override")
    return {"message": "Customer rate updated", "customer_key": key, "monthly_pct": payload.monthly_pct}


@router.put("/credits/{credit_id}")
async def update_credit(credit_id: str, payload: CreditUpdate, request: Request):
    """Correct a due. The amount and name of one that came from a direct sale follow the sale."""
    user = await require_module(request, "module_credits", "edit")
    credit = await _credit_for(user, credit_id)
    given = payload.model_dump(exclude_unset=True)
    if credit.get("reference_type") == "sale" and any(given.get(k) is not None and given[k] != credit.get(k) for k in ("customer_name", "total_amount", "invoice_ref", "bill_date")):
        raise HTTPException(status_code=400, detail="This due belongs to a direct sale. Change the name or amount on the sale")
    upd: Dict[str, Any] = {k: str(given[k] or "").strip() for k in ("customer_name", "customer_phone", "invoice_ref", "notes") if k in given and given[k] is not None}
    if upd.get("customer_name") == "":
        raise HTTPException(status_code=400, detail="Enter the customer's name")
    if "due_date" in given:
        upd["due_date"] = _due_date(given["due_date"])
    if given.get("bill_date"):
        upd["bill_date"] = clean_day(given["bill_date"], "The bill date")
    if given.get("total_amount") is not None and credit.get("reference_type") != "sale":
        if credit.get("status") not in CREDIT_OPEN + ("closed",):
            raise HTTPException(status_code=400, detail=f"This due is {credit.get('status')}, its amount can't change")
        total, paid = clean_amount(given["total_amount"], "amount owed"), credit_paid(credit)
        if total < paid - 1:
            raise HTTPException(status_code=400, detail=f"₹{paid:,.2f} has already been paid on this, so it can't be less than that")
        balance = round(max(total - paid, 0), 2)
        upd.update({"total_amount": total, "balance": balance if balance >= 1 else 0, "status": "open" if balance >= 1 else "closed"})
    if upd:
        await db.customer_credits.update_one({"_id": credit["_id"]}, {"$set": {**upd, "updated_at": now_iso()}})
        await create_audit_log(user["id"], user["name"], "update", "customer_credit", credit_id, {k: credit.get(k) for k in upd}, upd)
    return {"message": "Due updated"}


@router.post("/credits/{credit_id}/pay")
async def record_credit_payment(credit_id: str, payment: CreditPaymentCreate, request: Request):
    user = await get_current_user(request)
    credit = await _credit_for(user, credit_id)
    await twice.receipt(db, payment.amount, payment.paid_on, credit.get("customer_name"), payment.reference, payment.anyway)
    out = await pay_credit(db, user, credit, payment.amount, payment.payment_method, payment.paid_on, payment.reference, payment.notes, repeat_ok=payment.anyway)
    return {"message": "Payment recorded", "new_balance": out["balance"], "id": out["id"]}


@router.get("/credits/{credit_id}/payments")
async def get_credit_payments(credit_id: str, request: Request):
    user = await get_current_user(request)
    return await credit_payments(db, await _credit_for(user, credit_id))


class ReasonIn(BaseModel):
    reason: str = ""


class MoveIn(BaseModel):
    project_id: str


@router.post("/credits/{credit_id}/write-off")
async def write_off_credit(credit_id: str, payload: ReasonIn, request: Request):
    user = await require_module(request, "module_credits", "delete")
    return await write_off(db, user, await _credit_for(user, credit_id), payload.reason)


@router.post("/credits/{credit_id}/move-to-project")
async def credit_to_project(credit_id: str, payload: MoveIn, request: Request):
    """This due is the balance of a project that is in the system: its payments go to the project and it is owed there, once."""
    user = await require_module(request, "module_credits", "edit")
    credit = await _credit_for(user, credit_id)
    project = await project_in_scope(user, payload.project_id)
    if not project:
        raise HTTPException(status_code=400, detail="Pick the project")
    return await move_credit_to_project(db, user, credit, project)


@router.delete("/credits/{credit_id}")
async def delete_credit(credit_id: str, request: Request):
    """Only for a due entered by mistake. One with payments keeps its history: remove the payments first, or write it off."""
    user = await require_module(request, "module_credits", "delete")
    credit = await _credit_for(user, credit_id)
    if credit.get("reference_type") == "sale" and credit.get("status") not in ("closed", "cancelled"):
        raise HTTPException(status_code=400, detail=f"This credit belongs to sale {credit.get('invoice_number') or ''}. Cancel or return the sale instead, so the sale and its stock stay right".replace("  ", " "))
    if credit.get("reference_type") != "sale" and credit_paid(credit) > 0 and credit.get("status") != "moved":
        raise HTTPException(status_code=400, detail=f"₹{credit_paid(credit):,.2f} was received on this due, and deleting it would take that out of the cash book. Remove the payments first if they are wrong, or use Write off.")
    await db.customer_credits.delete_one({"_id": credit["_id"]})
    await db.credit_payments.delete_many({"credit_id": credit_id})
    await create_audit_log(user["id"], user["name"], "delete", "customer_credit", credit_id, {k: v for k, v in credit.items() if k != "_id"}, None)
    return {"message": "Credit deleted"}
