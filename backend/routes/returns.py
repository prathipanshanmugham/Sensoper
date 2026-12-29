"""Material sent back to the brand."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import serials
import stock
from core import create_audit_log, db, get_current_user, project_in_scope
from dates import now_iso, today_ist
from guard import not_twice, oid
from locations import location_allowed, location_scope_filter
from models import BrandReturnCreate
from money import clean_amount, clean_mode

router = APIRouter()

REASONS = ("damage", "defect", "excess", "wrong_item", "warranty")
OUTCOMES = {"replaced": "Replaced by the brand", "refunded": "Money refunded", "credit_note": "Credit note received", "repaired": "Repaired and returned", "refused": "Refused by the brand"}


# ================== BRAND RETURNS ==================

async def _return_for(user: Dict[str, Any], return_id: str) -> Dict[str, Any]:
    doc = await db.brand_returns.find_one({"_id": oid(return_id, "Return")})
    if not doc or not location_allowed(user, doc.get("location_id")):
        raise HTTPException(status_code=404, detail="Return not found")
    return doc


@router.post("/returns")
async def create_return(ret: BrandReturnCreate, request: Request):
    return await add_return(await get_current_user(request), ret)


async def add_return(user: Dict[str, Any], ret: BrandReturnCreate, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Goods going back to the brand. `from_stock` takes them off the shelf now; goods that came back from a site and were never
    put into stock leave it alone. `extra`: the serial number of a warranty claim."""
    if not ret.item_name.strip():
        raise HTTPException(status_code=400, detail="Enter the item")
    if not 0 < ret.quantity <= 1e6:
        raise HTTPException(status_code=400, detail="The quantity must be more than 0")
    if ret.reason not in REASONS:
        raise HTTPException(status_code=400, detail="Pick a reason: damage, defect, excess, wrong item or warranty")
    project = await project_in_scope(user, ret.project_id) if ret.project_id else None
    line = [{"inventory_item_id": ret.inventory_item_id, "quantity": ret.quantity, "name": ret.item_name}]
    need, found = await stock.needed(db, line) if ret.from_stock and ret.inventory_item_id else ({}, {})
    doc = {
        "project_id": ret.project_id, "supplier_name": ret.supplier_name.strip(),
        "item_name": ret.item_name.strip(), "quantity": ret.quantity, "inventory_item_id": ret.inventory_item_id or None,
        "reason": ret.reason, "notes": ret.notes, "stock_taken": bool(need),
        "location_id": (project or {}).get("location_id") or user.get("default_location_id"),
        "status": "pending", "created_by": user["id"], "created_by_name": user["name"],
        "created_at": now_iso(), **(extra or {})
    }
    async with not_twice(db, f"return:{user['id']}:{doc['item_name']}:{ret.quantity}:{ret.supplier_name}:{doc.get('serial') or ''}", "This return"):
        await stock.take(db, need, False, found)
        result = await db.brand_returns.insert_one(doc)
    rid = str(result.inserted_id)
    await stock.log(db, [{"item": k, "qty": -q, "kind": "brand_return_out", "ref_type": "brand_return", "ref_id": rid, "note": f"To {ret.supplier_name or 'the brand'}: {ret.reason}"} for k, q in need.items()], user)
    await create_audit_log(user["id"], user["name"], "create", "brand_return", rid, None, doc)
    return {"id": rid, "message": "Return created"}


@router.get("/returns")
async def list_returns(request: Request, status: str = None):
    user = await get_current_user(request)
    query = {**({"status": status} if status and status != "all" else {}), **location_scope_filter(user)}
    rets = await db.brand_returns.find(query).sort("created_at", -1).to_list(1000)
    pending = {r["resource_id"] async for r in db.action_requests.find({"resource_type": "brand_return", "action": "delete", "status": "pending"}, {"resource_id": 1})}
    for r in rets:
        r["id"] = str(r.pop("_id"))
        r["delete_pending"] = r["id"] in pending
        r["outcome_label"] = OUTCOMES.get(r.get("outcome"))
    return rets


class ReturnDone(BaseModel):
    outcome: str = "replaced"           # replaced | refunded | credit_note | repaired | refused
    amount: Optional[float] = None      # refunded / credit_note: how much
    mode: str = "bank"
    notes: str = ""
    new_serial: Optional[str] = None    # replaced: the number of the piece that came for one with a serial number


@router.put("/returns/{return_id}/complete")
async def complete_return(return_id: str, request: Request):
    """What came of it. A replacement or a repaired piece goes back on the shelf (when it came off it); a refund is money received."""
    user = await get_current_user(request)
    try:
        body = ReturnDone(**(await request.json() or {}))
    except HTTPException:
        raise
    except Exception:
        body = ReturnDone()
    doc = await _return_for(user, return_id)
    if body.outcome not in OUTCOMES:
        raise HTTPException(status_code=400, detail="Say what the brand did: replaced, refunded, credit note, repaired or refused")
    amount = clean_amount(body.amount) if body.outcome == "refunded" or body.amount else None
    mode = clean_mode(body.mode, "bank")
    new_serial = await serials.free(db, body.new_serial) if doc.get("serial_id") and body.outcome == "replaced" and (body.new_serial or "").strip() else None
    now = now_iso()
    r = await db.brand_returns.update_one({"_id": doc["_id"], "status": "pending"}, {"$set": {"status": "completed", "completed_at": now, "completed_by": user["name"], "outcome": body.outcome,
                                                                                             "outcome_amount": amount, "outcome_notes": body.notes.strip()[:500]}})
    if r.matched_count == 0:
        raise HTTPException(status_code=400, detail="This return is already completed")
    iid = doc.get("inventory_item_id")
    if iid and doc.get("stock_taken") and body.outcome in ("replaced", "repaired", "refused"):
        await stock.put(db, {iid: float(doc.get("quantity") or 0)})
        await stock.log(db, [{"item": iid, "qty": float(doc.get("quantity") or 0), "kind": "brand_return_in", "ref_type": "brand_return", "ref_id": return_id, "note": OUTCOMES[body.outcome]}], user)
    await serials.settled(db, user, doc, body.outcome, new_serial)
    if body.outcome == "refunded":
        await db.account_entries.insert_one({"entry_type": "money_in", "category": "refund", "entry_date": today_ist().isoformat(), "amount": amount, "paid_by": mode,
                                             "description": f"Refund from {doc.get('supplier_name') or 'the brand'}: {doc.get('item_name')}", "return_id": return_id, "location_id": doc.get("location_id"),
                                             "entered_by_id": user["id"], "entered_by": user["name"], "created_at": now})
    await create_audit_log(user["id"], user["name"], "brand_return_completed", "brand_return", return_id, None, {"outcome": body.outcome, "amount": amount})
    return {"message": f"Return completed: {OUTCOMES[body.outcome].lower()}"}


async def _brand_return_dependency(return_id: str) -> Optional[str]:
    """Iter 58 — name the downstream record that blocks deleting a brand return, or None."""
    entry = await db.account_entries.find_one({"$or": [{"reference_id": return_id}, {"return_id": return_id}]})
    if entry:
        return f"account entry '{entry.get('description') or entry.get('entry_type') or entry['_id']}' (₹{entry.get('amount', 0):,}) is already posted against this return"
    names = await db.list_collection_names()
    if "supplier_credit_notes" in names:
        cn = await db.supplier_credit_notes.find_one({"return_id": return_id})
        if cn:
            return f"supplier credit note {cn.get('credit_note_number') or cn['_id']} has already been issued against this return"
    po = await db.purchase_orders.find_one({"return_id": return_id})
    if po:
        return f"purchase order {po.get('po_number')} is linked to this return"
    return None


async def _delete_brand_return(return_id: str, user_id: str, user_name: str, reason: str, approved: bool = False):
    doc = await db.brand_returns.find_one({"_id": ObjectId(return_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Return not found")
    dep = await _brand_return_dependency(return_id)
    if dep:
        raise HTTPException(status_code=409, detail=f"Cannot delete this return: {dep}. Remove that record first.")
    snapshot = {**{k: v for k, v in doc.items() if k != "_id"}, "id": return_id}
    gone = await db.brand_returns.delete_one({"_id": doc["_id"]})
    if gone.deleted_count and doc.get("status") == "pending" and doc.get("stock_taken") and doc.get("inventory_item_id"):       # never sent: back on the shelf
        await stock.put(db, {doc["inventory_item_id"]: float(doc.get("quantity") or 0)})
        await stock.log(db, [{"item": doc["inventory_item_id"], "qty": float(doc.get("quantity") or 0), "kind": "brand_return_cancelled", "ref_type": "brand_return", "ref_id": return_id,
                              "note": reason}], {"id": user_id, "name": user_name})
    if doc.get("serial_id") and doc.get("status") == "pending":          # the claim is dropped; the piece is where it was
        await db.serials.update_one({"_id": ObjectId(doc["serial_id"])}, {"$set": {"claim": None, "updated_at": now_iso()}, "$push": {"history": serials._note({"name": user_name}, f"Warranty claim dropped: {reason}", now_iso())}})
    await db.action_requests.update_many({"resource_type": "brand_return", "resource_id": return_id, "status": "pending"},
                                         {"$set": {"status": "superseded", "resolved_at": datetime.now(timezone.utc).isoformat()}})
    await create_audit_log(user_id, user_name, "brand_return_deleted", "brand_return", return_id, snapshot, None,
                           details=f"{'Approved deletion' if approved else 'Admin deletion'}. Reason: {reason}")
    return snapshot


class ReturnDeletePayload(BaseModel):
    reason: str = Field(..., min_length=3)


@router.delete("/returns/{return_id}")
async def delete_return(return_id: str, payload: ReturnDeletePayload, request: Request):
    """Iter 58 — admin deletes directly; anyone else files an approval request. Snapshot always kept in the audit log."""
    user = await get_current_user(request)
    doc = await _return_for(user, return_id)
    dep = await _brand_return_dependency(return_id)
    if dep:
        raise HTTPException(status_code=409, detail=f"Cannot delete this return: {dep}. Remove that record first.")
    if user["role"] == "admin":
        await _delete_brand_return(return_id, user["id"], user["name"], payload.reason)
        return {"status": "deleted", "message": "Return deleted (snapshot kept in audit log)"}
    now_iso = datetime.now(timezone.utc).isoformat()
    if await db.action_requests.find_one({"resource_type": "brand_return", "resource_id": return_id, "status": "pending"}):
        return {"status": "pending_approval", "message": "A deletion request for this return is already awaiting approval"}
    await db.action_requests.insert_one({
        "resource_type": "brand_return", "resource_id": return_id, "action": "delete", "reason": payload.reason,
        "requested_by": user["id"], "requested_by_name": user["name"], "status": "pending", "requested_at": now_iso,
        "location_id": doc.get("location_id"), "snapshot": {k: v for k, v in doc.items() if k != "_id"},
        "title": f"{doc.get('item_name')} × {doc.get('quantity')}" + (f", {doc.get('supplier_name')}" if doc.get("supplier_name") else ""),
    })
    await create_audit_log(user["id"], user["name"], "brand_return_delete_requested", "brand_return", return_id, None, None, details=payload.reason)
    return {"status": "pending_approval", "message": "Deletion request sent to a manager/admin for approval"}
