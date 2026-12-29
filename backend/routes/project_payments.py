"""Money customers pay for a project."""

from fastapi import APIRouter, HTTPException, Request

from core import check_module_permission, db, get_current_user, project_in_scope
from locations import location_allowed
from models import PaymentCreate, PaymentVoid
from money import mode_of, pay_day
from money_moves import pay_project, project_money, void_payment
import twice

router = APIRouter()


@router.post("/payments")
async def create_payment(payment: PaymentCreate, request: Request):
    user = await get_current_user(request)
    project = await project_in_scope(user, payment.project_id)   # another branch's project reads as not found
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    await twice.receipt(db, payment.amount, payment.paid_on, (project.get("customer") or {}).get("name"), payment.reference, payment.anyway)
    out = await pay_project(db, user, project, payment.amount, payment.payment_method, payment.paid_on, payment.reference, payment.notes, payment.payer, **({"repeat_ok": True} if payment.anyway else {}))
    return {"id": out["id"], "message": "Payment recorded", "balance": out["balance"]}


@router.get("/payments/project/{project_id}")
async def get_project_payments(project_id: str, request: Request):
    """The project's payments, newest first (one removed by mistake stays, marked voided)."""
    user = await get_current_user(request)
    await project_in_scope(user, project_id)
    rows = await db.payments.find({"project_id": project_id}).to_list(None)
    out = [{**{k: v for k, v in p.items() if k != "_id"}, "id": str(p["_id"]), "paid_on": pay_day(p), "payment_method": mode_of(p.get("payment_method")), "payer": p.get("payer") or "customer"} for p in rows]
    return sorted(out, key=lambda p: (p["paid_on"], p.get("created_at") or ""), reverse=True)


@router.get("/payments/project/{project_id}/summary")
async def get_project_money(project_id: str, request: Request):
    """Price, received and still due — the customer's part and, where the scheme pays us, the subsidy's."""
    user = await get_current_user(request)
    project = await project_in_scope(user, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return await project_money(db, project)


@router.post("/payments/{payment_id}/void")
async def void_project_payment(payment_id: str, payload: PaymentVoid, request: Request):
    user = await get_current_user(request)
    if user["role"] != "admin" and not await check_module_permission(user, "module_credits", "delete"):
        raise HTTPException(status_code=403, detail="Only someone who can delete in Accounts can remove a payment")
    return await void_payment(db, user, "project", payment_id, None, payload.reason, lambda where: location_allowed(user, where))
