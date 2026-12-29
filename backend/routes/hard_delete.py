"""Deleting a sale, purchase order or delivery for good (admins). First it is undone the same way as cancelling it — stock, dues
and the quotation or request it came from — then the record goes. The whole record and the reason stay in the audit log."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import serials
import stock
from core import create_audit_log, db, require_role
from dates import add_months, month_start, to_day, today_ist
from guard import oid
from money import money
from routes.deliveries import _of as _stock_items, _where
from routes.purchases import _po_not_from_odoo, _reopen_request, _reverse
from sales import _not_from_odoo, apply_sale_cancellation, paid_on_sale

router = APIRouter()


class HardDeletePayload(BaseModel):
    reason: str
    gst_warning_acknowledged: Optional[bool] = False


async def _record(request: Request, payload: HardDeletePayload, coll: str, record_id: str, what: str):
    user = await require_role("admin")(request)
    if len((payload.reason or "").strip()) < 3:
        raise HTTPException(status_code=400, detail="A reason is required for hard deletion")
    doc = await db[coll].find_one({"_id": oid(record_id, what)})
    if not doc:
        raise HTTPException(status_code=404, detail=f"{what} not found")
    return user, doc, payload.reason.strip()[:500]


async def _gone(user: Dict[str, Any], coll: str, kind: str, doc: Dict[str, Any], reason: str) -> None:
    await create_audit_log(user["id"], user["name"], "hard_delete", kind, str(doc["_id"]), {"reason": reason, "snapshot": {**doc, "_id": str(doc["_id"])}}, None)
    await db[coll].delete_one({"_id": doc["_id"]})


def _in_a_gst_return(sale: Dict[str, Any]) -> bool:
    """The invoice's month has been filed: GSTR-1 for a month is due on the 11th of the next one."""
    day = to_day(sale.get("sale_date") or sale.get("created_at"))
    return bool(sale.get("invoice_number") and day and sale.get("status") != "cancelled" and today_ist() >= add_months(month_start(day), 1).replace(day=11))


@router.delete("/hard-delete/sale/{sale_id}")
async def hard_delete_sale(sale_id: str, payload: HardDeletePayload, request: Request):
    user, sale, reason = await _record(request, payload, "sales", sale_id, "Sale")
    _not_from_odoo(sale)
    if await db.brand_returns.find_one({"sale_id": sale_id}, {"_id": 1}) or await db.warranty_claims.find_one({"sale_id": sale_id}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="Cannot hard-delete: this sale has a linked return or warranty claim. Delete the dependent first.")
    if not payload.gst_warning_acknowledged and _in_a_gst_return(sale):
        raise HTTPException(status_code=409, detail="This invoice is from a month whose GST return is already due, so it was probably filed. Cancelling keeps it on record; deleting removes it. Tick the box to delete it anyway.")
    await apply_sale_cancellation(db, sale_id, user.get("name", "admin"), user)
    await db.customer_credits.delete_many({"reference_type": "sale", "reference_id": sale_id})
    await _gone(user, "sales", "sale", sale, reason)
    paid = 0.0 if sale.get("status") == "cancelled" else paid_on_sale(sale.get("payments") or [], sale.get("refunds") or [])
    return {"status": "deleted", "message": "Sale deleted; its stock is back" + (f". The {money(paid)} received on it no longer counts in cash or bank" if paid >= 1 else "")}


@router.delete("/hard-delete/purchase-order/{po_id}")
async def hard_delete_po(po_id: str, payload: HardDeletePayload, request: Request):
    """Takes back what the order put into stock; refused when some of it was used, or money was paid against it."""
    user, po, reason = await _record(request, payload, "purchase_orders", po_id, "Purchase order")
    _po_not_from_odoo(po)
    paid = [float(e.get("amount") or 0) async for e in db.account_entries.find({"entry_type": "vendor_payment", "po_number": po.get("po_number")}, {"amount": 1})] if po.get("po_number") else []
    if paid:
        raise HTTPException(status_code=400, detail=f"{money(sum(paid))} was paid against {po['po_number']}. Remove that payment in Accounts → Money out first")
    if any(float(r.get("qty_received") or 0) > 0 for r in po.get("received_items") or []):
        await _reverse(po, user, f"order deleted: {reason}")
    await _reopen_request(po, user, "was deleted")
    await db.inbound_action_requests.delete_many({"po_id": po_id, "status": "pending"})
    await _gone(user, "purchase_orders", "purchase_order", po, reason)
    return {"status": "deleted", "message": "Purchase order deleted; what it added to stock is taken back"}


@router.delete("/hard-delete/delivery/{delivery_id}")
async def hard_delete_delivery(delivery_id: str, payload: HardDeletePayload, request: Request):
    """Its goods go back into stock, unless it was cancelled (they are already back) or never took any."""
    user, d, reason = await _record(request, payload, "deliveries", delivery_id, "Delivery")
    if d.get("project_id") and await db.material_reconciliation.find_one({"project_id": d["project_id"], "status": {"$in": ["submitted", "approved"]}}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="Cannot hard-delete. This delivery's project has an already-submitted material reconciliation. Resolve or delete the reconciliation first.")
    back = {}
    if d.get("stock_taken"):
        claimed = await db.deliveries.update_one({"_id": d["_id"], "status": {"$ne": "cancelled"}}, {"$set": {"status": "cancelled", "stock_taken": False}})
        back = _stock_items(d.get("items")) if claimed.matched_count else {}
        await stock.put(db, back)
        await stock.log(db, [{"item": k, "qty": q, "kind": "delivery_cancelled", "ref_type": "delivery", "ref_id": delivery_id, "note": f"{_where(d)}. Deleted: {reason}"} for k, q in back.items()], user)
    await serials.back(db, user, "delivery_id", delivery_id, f"Delivery {d.get('number') or ''} deleted")
    await _gone(user, "deliveries", "delivery", d, reason)
    return {"status": "deleted", "message": "Delivery deleted" + ("; its goods are back in stock" if back else "")}
