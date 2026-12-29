"""Purchase orders, from placing one to the goods in stock. What an order comes to, with and without GST, is worked out in buying.py."""

import math
import re
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from pymongo import ReturnDocument

import serials
import stock
import twice
from buying import OPEN, order_amounts, pair_duplicates, po_day, po_net, po_total, unit_cost
from core import check_module_permission, create_audit_log, db, get_current_user, project_in_scope, require_module, require_permission, require_role
from dates import now_iso
from guard import not_twice, oid
from locations import location_allowed, location_scope_filter
from models import InboundEditRequest, PurchaseOrderCreate
from project_numbers import _f
from routes.action_requests import not_your_own

router = APIRouter()

RECEIVED = ("part_received", "completed")


# ───────────── numbers and lines ─────────────
async def _branch_code(location_id: Optional[str]) -> str:
    loc = await db.locations.find_one({"_id": ObjectId(str(location_id))}, {"code": 1}) if location_id and ObjectId.is_valid(str(location_id)) else None
    return (loc or {}).get("code") or "HO"


async def _next_po_number(code: str) -> str:
    """The branch's next number. One that somebody already used by hand is skipped."""
    while True:
        doc = await db.counters.find_one_and_update({"_id": f"po_number_{code}"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
        number = f"PO-{code}-{int(doc['seq']):04d}"
        if not await db.purchase_orders.find_one({"po_number": number}, {"_id": 1}):
            return number


@router.get("/purchase-orders/next-number")
async def preview_po_number(request: Request, location_id: Optional[str] = None):
    """The number the next order will get (without using it up)."""
    user = await get_current_user(request)
    code = await _branch_code(location_id or user.get("default_location_id"))
    n = int((await db.counters.find_one({"_id": f"po_number_{code}"}) or {}).get("seq", 0)) + 1
    while await db.purchase_orders.find_one({"po_number": f"PO-{code}-{n:04d}"}, {"_id": 1}):
        n += 1
    return {"po_number": f"PO-{code}-{n:04d}"}


def _check_po_items(items) -> List[Dict[str, Any]]:
    """PO lines must be real: at least one, a quantity above 0, no negative price (a negative quantity would take stock away when
    the PO is received), a GST rate between 0 and 40%. Returns them with numbers as numbers."""
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        raise HTTPException(status_code=400, detail="Add at least one item to the purchase order")
    out = []
    for i in items:
        name = str(i.get("name") or "").strip() or "An item"
        try:
            q, p = float(i.get("qty", 0) or 0), float(i.get("unit_price", 0) or 0)
            pct = None if i.get("gst_pct") in (None, "") else float(i["gst_pct"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{name}: enter the quantity and price as numbers")
        if not (math.isfinite(q) and math.isfinite(p)) or q <= 0 or p < 0 or q > 1e7 or p > 1e10:
            raise HTTPException(status_code=400, detail=f"{name}: the quantity must be more than 0 and the price can't be negative")
        if pct is not None and not 0 <= pct <= 40:
            raise HTTPException(status_code=400, detail=f"{name}: GST must be between 0 and 40%")
        out.append({**i, "name": name, "qty": q, "unit_price": p, "gst_pct": pct, "price_includes_gst": bool(i.get("price_includes_gst")) and pct is not None})
    return out


def _amounts(items: List[Dict[str, Any]]) -> Dict[str, float]:
    a = order_amounts(items)
    return {"total_amount": a["net"], "gst_total": a["gst"], "grand_total": a["total"]}


def _po_not_from_odoo(po) -> None:
    """A purchase order copied from Odoo is for reference: Odoo approves it, receives the stock and pays the vendor."""
    if po and po.get("source") == "odoo":
        raise HTTPException(status_code=400, detail=f"PO {po.get('po_number')} comes from Odoo. Approve, receive and change it in Odoo")


async def _po_for(user: Dict[str, Any], po_id: str) -> Dict[str, Any]:
    po = await db.purchase_orders.find_one({"_id": oid(po_id, "Purchase order")})
    if not po or not location_allowed(user, po.get("location_id")):
        raise HTTPException(status_code=404, detail="Purchase order not found")
    _po_not_from_odoo(po)
    return po


# ───────────── raising one ─────────────
async def _free_number(po_number: Optional[str], supplier_name: str) -> str:
    """The order number typed by hand ("" = the next one is given), refused when this supplier has it on another order."""
    manual = (po_number or "").strip()
    if len(manual) > 40:
        raise HTTPException(status_code=400, detail="PO number must be 40 characters or fewer")
    clash = await db.purchase_orders.find_one({"po_number": {"$regex": f"^{re.escape(manual)}$", "$options": "i"},
                                               "supplier_name": {"$regex": f"^{re.escape(supplier_name.strip())}$", "$options": "i"}}) if manual else None
    if clash:
        raise HTTPException(status_code=409, detail=f"PO number '{manual}' already exists for {supplier_name.strip()} (created {str(clash.get('created_at', ''))[:10]}, status {clash.get('status')}). Use a different number.")
    return manual


async def insert_purchase_order(user: dict, *, supplier_name: str, supplier_contact: str, items: list, expected_delivery: str,
                                notes: str, location_id: Optional[str], po_number: Optional[str] = None, extra: Optional[dict] = None) -> dict:
    """Number and save a purchase order (status pending → normal approval). Used by New PO and by a chosen vendor quote."""
    items = _check_po_items(items)
    location_id = location_id or user.get("default_location_id")
    manual = await _free_number(po_number, supplier_name)
    amounts = _amounts(items)
    async with not_twice(db, f"po:{user['id']}:{(extra or {}).get('rfq_id') or supplier_name}:{amounts['grand_total']}:{manual}", "This purchase order", again=bool((extra or {}).get("repeat_ok") or (extra or {}).get("same_as_po_id"))):
        doc = {
            "po_number": manual or await _next_po_number(await _branch_code(location_id)),      # a number typed by hand doesn't use one up
            "po_number_manual": bool(manual),
            "supplier_name": supplier_name, "supplier_contact": supplier_contact,
            "items": items, **amounts,
            "expected_delivery": expected_delivery, "notes": notes,
            "location_id": location_id,
            "status": "pending", "qc": None, "transport": None, "storage_location": None,
            "created_by": user["id"], "created_by_name": user["name"],
            "created_at": now_iso(),
            **(extra or {}),
        }
        result = await db.purchase_orders.insert_one(doc)
    return {"id": str(result.inserted_id), "po_number": doc["po_number"], "total_amount": doc["total_amount"], "grand_total": doc["grand_total"]}


async def _po_vendor(vendor_id: Optional[str], supplier_name: str) -> dict:
    """The vendor a PO is raised on (Nov 2026: picked from the Vendors list, never typed). Older callers that send only
    supplier_name are matched to an active vendor of exactly that name."""
    v = None
    if vendor_id:
        if not ObjectId.is_valid(vendor_id):
            raise HTTPException(status_code=400, detail="That vendor was not found")
        v = await db.vendors.find_one({"_id": ObjectId(vendor_id)})
        if not v:
            raise HTTPException(status_code=400, detail="That vendor was not found")
    elif (supplier_name or "").strip():
        v = await db.vendors.find_one({"name": {"$regex": f"^{re.escape(supplier_name.strip())}$", "$options": "i"}, "active": {"$ne": False}})
    if not v:
        raise HTTPException(status_code=400, detail="Pick the vendor from the list. A new supplier is added under Purchases → Vendors first.")
    if v.get("active") is False:
        raise HTTPException(status_code=400, detail=f"{v['name']} is marked inactive in Vendors")
    if v.get("blocked"):
        raise HTTPException(status_code=400, detail=f"{v['name']} is blocked: {v.get('blocked_reason') or 'see Vendors'}")
    return v


@router.post("/purchase-orders")
async def create_po(po: PurchaseOrderCreate, request: Request):
    user = await require_module(request, "module_purchase_inbound", "create")
    # Procurement rule (Oct 2026): material is bought after comparing vendor quotes (Purchases → Purchase requests).
    # Admins may still raise a PO directly; the reason is kept on the PO.
    from procurement import merge_settings as _proc_settings  # noqa: E402
    ps = _proc_settings(await db.procurement_settings.find_one({"key": "defaults"}))
    total = _amounts(_check_po_items(po.items))["grand_total"]
    direct = ps["require_quotes"] and total >= float(ps["skip_below_amount"] or 0)
    if direct and user["role"] != "admin":
        raise HTTPException(status_code=400, detail=f"Get {ps['min_quotes']} vendor quotes first: Purchases → Purchase requests. "
                                                    "Only an admin can raise a PO without quotes.")
    if po.location_id and not location_allowed(user, po.location_id):
        raise HTTPException(status_code=403, detail="You can only raise purchase orders for your own branch")
    vendor = await _po_vendor(po.vendor_id, po.supplier_name)
    extra = {"direct_po": True, "direct_reason": (po.skip_reason or "").strip()[:300] or "No reason given"} if direct else {}
    extra["vendor_id"] = str(vendor["_id"])
    lines = _check_po_items(po.items)
    order = {"vendor_id": extra["vendor_id"], "supplier_name": vendor["name"], "items": lines, **_amounts(lines), "bill_number": (po.bill_number or "").strip()[:60]}
    await _free_number(po.po_number, vendor["name"])
    await twice.purchase(db, order, po.anyway, po.same_as)
    if order["bill_number"]:
        extra["bill_number"] = order["bill_number"]
    if po.anyway:
        extra["repeat_ok"] = True
    if po.project_id:
        if not await project_in_scope(user, po.project_id):
            raise HTTPException(status_code=404, detail="That project was not found")
        extra["project_id"] = po.project_id
    if po.same_as:
        other = await db.purchase_orders.find_one({"_id": oid(po.same_as, "The Odoo order"), "source": "odoo"}, {"_id": 1})
        if not other:
            raise HTTPException(status_code=404, detail="The Odoo order was not found")
        extra["same_as_po_id"] = str(other["_id"])
    contact = (po.supplier_contact or "").strip() or ", ".join(x for x in (vendor.get("contact_person"), vendor.get("phone")) if x)
    out = await insert_purchase_order(user, supplier_name=vendor["name"], supplier_contact=contact, items=po.items,
                                      expected_delivery=po.expected_delivery, notes=po.notes, location_id=po.location_id,
                                      po_number=po.po_number, extra=extra)
    return {"id": out["id"], "po_number": out["po_number"], "message": "PO created"}


class PurchaseOrderEdit(BaseModel):
    project_id: Optional[str] = None          # "" = not for one project
    bill_number: Optional[str] = None
    items: Optional[list] = None
    expected_delivery: Optional[str] = None
    notes: Optional[str] = None
    reason: str = ""


@router.put("/purchase-orders/{po_id}")
async def edit_po(po_id: str, payload: PurchaseOrderEdit, request: Request):
    """Correct an order. Anything can change while it waits for approval; afterwards only an admin can correct prices and GST
    (quantities received are corrected on the receipt)."""
    user = await require_module(request, "module_purchase_inbound", "edit")
    po = await _po_for(user, po_id)
    if po.get("status") in ("rejected", "cancelled"):
        raise HTTPException(status_code=400, detail=f"This order was {po['status']}. Raise a new one")
    upd: Dict[str, Any] = {k: v for k, v in (("expected_delivery", payload.expected_delivery), ("notes", payload.notes)) if v is not None}
    if payload.project_id is not None:
        if payload.project_id and not await project_in_scope(user, payload.project_id):
            raise HTTPException(status_code=404, detail="That project was not found")
        upd["project_id"] = payload.project_id or None
    if payload.bill_number is not None:
        upd["bill_number"] = payload.bill_number.strip()[:60]
        await twice.supplier_bill(db, {**po, "bill_number": upd["bill_number"]}, skip=po_id)
    if payload.items is not None:
        items = _check_po_items(payload.items)
        if po.get("status") != "pending":
            if user["role"] != "admin":
                raise HTTPException(status_code=403, detail="This order is already approved. Only an admin can correct its prices")
            old = po.get("items") or []
            if len(items) != len(old) or any((a.get("inventory_item_id") or None) != (b.get("inventory_item_id") or None) or _f(a.get("qty")) != _f(b.get("qty")) for a, b in zip(items, old)):
                raise HTTPException(status_code=400, detail="Only prices and GST can be corrected once an order is approved")
            items = [{**b, **{k: a.get(k) for k in ("unit_price", "gst_pct", "price_includes_gst")}} for a, b in zip(items, old)]
        upd.update({"items": items, **_amounts(items)})
    if upd:
        now = now_iso()
        await db.purchase_orders.update_one({"_id": po["_id"]}, {"$set": {**upd, "edited": True, "edited_at": now, "edited_by": user["name"]},
                                                                 "$push": {"edit_history": {"edited_by": user["name"], "edited_at": now, "reason": payload.reason.strip()[:300], "before": {k: po.get(k) for k in upd}}}})
        await create_audit_log(user["id"], user["name"], "update", "purchase_order", po_id, {k: po.get(k) for k in upd}, upd, payload.reason)
    return {"message": "Purchase order updated", **{k: upd[k] for k in ("total_amount", "gst_total", "grand_total") if k in upd}}


@router.get("/purchase-orders")
async def list_pos(request: Request, status: str = None, location_id: str = None):
    """Newest first. `net`, `gst` and `total` are worked out the same way for every order; `same_as` names the other copy when the
    purchase is in both Odoo and here."""
    user = await get_current_user(request)
    everything = await db.purchase_orders.find(location_scope_filter(user, location_id)).sort("created_at", -1).to_list(None)
    number = {str(p["_id"]): p.get("po_number") for p in everything}
    twin = {}
    for odoo_id, mine in pair_duplicates(everything).items():
        twin[odoo_id], twin[mine] = mine, odoo_id
    out = []
    for p in everything:
        pid = str(p.pop("_id"))
        if status and status != "all" and p.get("status") != status:
            continue
        total, net = po_total(p), po_net(p)
        out.append({**p, "id": pid, "total": round(total, 2), "net": round(net, 2), "gst": round(total - net, 2), "day": po_day(p),
                    "same_as": {"id": twin[pid], "po_number": number.get(twin[pid])} if pid in twin else None})
    return out


class SameAsIn(BaseModel):
    odoo_id: str
    same: bool = True


@router.put("/purchase-orders/{po_id}/same-as")
async def link_same_purchase(po_id: str, payload: SameAsIn, request: Request):
    """The order here and one from Odoo are the same purchase (counted once), or they only look alike (both count)."""
    user = await require_module(request, "module_purchase_inbound", "edit")
    po = await _po_for(user, po_id)
    other = await db.purchase_orders.find_one({"_id": oid(payload.odoo_id, "The Odoo order"), "source": "odoo"})
    if not other:
        raise HTTPException(status_code=404, detail="The Odoo order was not found")
    other_id = str(other["_id"])
    if payload.same:
        upd = {"$set": {"same_as_po_id": other_id}, "$pull": {"not_same_as": other_id}}
    else:
        upd = {"$addToSet": {"not_same_as": other_id}, **({"$unset": {"same_as_po_id": ""}} if po.get("same_as_po_id") == other_id else {})}
    await db.purchase_orders.update_one({"_id": po["_id"]}, upd)
    await create_audit_log(user["id"], user["name"], "same_purchase" if payload.same else "different_purchase", "purchase_order", po_id, None, {"odoo": other.get("po_number")})
    return {"message": f"Counted once with Odoo {other.get('po_number')}" if payload.same else "Both orders count"}


# ───────────── yes or no ─────────────
async def _reopen_request(po: Dict[str, Any], user: Dict[str, Any], why: str) -> None:
    """The order came from comparing vendor quotes and isn't going ahead: the purchase request opens again to pick another."""
    if not po.get("rfq_id") or not ObjectId.is_valid(str(po["rfq_id"])):
        return
    await db.purchase_requests.update_one({"_id": ObjectId(str(po["rfq_id"])), "status": "ordered", "po_id": str(po["_id"])}, {
        "$set": {"status": "quoting"}, "$unset": {"po_id": "", "po_number": "", "selected_quote_id": "", "selected_vendor": "", "selected_at": "", "selected_by": "", "savings": ""},
        "$push": {"history": {"status": "quoting", "at": now_iso(), "by": user["name"], "note": f"{po.get('po_number')} {why}"}}})


@router.delete("/purchase-orders/{po_id}")
async def delete_po(po_id: str, request: Request):
    """Iter 43 Change 2 — a PO can be deleted freely while still 'pending' (nothing physical
    happened yet); once approved/arrived/received it must go through the existing reverse-inbound flow."""
    user = await require_module(request, "module_purchase_inbound", "delete")
    po = await _po_for(user, po_id)
    if po.get("status") != "pending":
        raise HTTPException(status_code=400, detail="Only a still-pending PO can be deleted. Cancel it, or use the reversal flow once it has progressed")
    await db.purchase_orders.delete_one({"_id": po["_id"]})
    await _reopen_request(po, user, "was deleted")
    await create_audit_log(user["id"], user["name"], "delete", "purchase_order", po_id, {"supplier_name": po.get("supplier_name"), "po_number": po.get("po_number"), "total_amount": po.get("total_amount")}, None)
    return {"message": "Purchase order deleted"}


async def _move(po: Dict[str, Any], frm, upd: Dict[str, Any], sorry: str) -> None:
    """One status change, only if nobody else changed it first."""
    r = await db.purchase_orders.update_one({"_id": po["_id"], "status": {"$in": list(frm)}}, {"$set": upd})
    if r.matched_count == 0:
        raise HTTPException(status_code=400, detail=sorry)


@router.put("/purchase-orders/{po_id}/approve")
async def approve_po(po_id: str, request: Request):
    user = await require_permission(request, "can_approve_purchase")
    po = await _po_for(user, po_id)
    await _move(po, ("pending",), {"status": "approved", "approved_by": user["name"], "approved_by_id": user["id"], "approved_at": now_iso()}, "Only a pending PO can be approved")
    await create_audit_log(user["id"], user["name"], "approve", "purchase_order", po_id, None, {"po_number": po.get("po_number"), "raised_by": po.get("created_by_name")})
    return {"message": "PO approved"}


@router.get("/inventory/storage-locations")
async def storage_location_options(request: Request, location_id: Optional[str] = None):
    """Iter 53: distinct zone/aisle/shelf/rack/bin values already used on inventory items, for the cascading picker."""
    await get_current_user(request)
    q = {"location_id": location_id} if location_id else {}
    combos = []
    async for it in db.inventory_items.find(q, {"zone": 1, "aisle": 1, "shelf": 1, "rack": 1, "bin_location": 1}):
        combos.append({"zone": it.get("zone") or None, "aisle": it.get("aisle") or None, "shelf": it.get("shelf") or None, "rack": it.get("rack") or None, "bin": it.get("bin_location") or None})
    combos = [c for c in combos if any(c.values())]
    return {"combos": combos, "zones": sorted({c["zone"] for c in combos if c["zone"]}), "aisles": sorted({c["aisle"] for c in combos if c["aisle"]}),
            "shelves": sorted({c["shelf"] for c in combos if c["shelf"]}), "racks": sorted({c["rack"] for c in combos if c["rack"]}), "bins": sorted({c["bin"] for c in combos if c["bin"]})}


async def _json_object(request: Request) -> Dict[str, Any]:
    """The request's JSON body as a dict — an empty or malformed body reads as {} instead of a server error."""
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


@router.put("/purchase-orders/{po_id}/reject")
async def reject_po(po_id: str, request: Request):
    """Iter 53: a pending PO can be rejected (kept for history, never received)."""
    user = await require_permission(request, "can_approve_purchase")
    reason = str((await _json_object(request)).get("reason") or "").strip()[:300]
    po = await _po_for(user, po_id)
    await _move(po, ("pending",), {"status": "rejected", "rejected_by": user["id"], "rejected_by_name": user["name"], "rejected_at": now_iso(), "rejection_reason": reason}, "Only a pending PO can be rejected")
    await _reopen_request(po, user, "was rejected")
    await create_audit_log(user["id"], user["name"], "reject", "purchase_order", po_id, None, {"reason": reason})
    return {"message": "PO rejected"}


@router.put("/purchase-orders/{po_id}/cancel")
async def cancel_po(po_id: str, request: Request):
    """An approved order that isn't coming (or was entered twice). Nothing was received, so stock doesn't change."""
    user = await require_module(request, "module_purchase_inbound", "edit")
    reason = str((await _json_object(request)).get("reason") or "").strip()[:300]
    po = await _po_for(user, po_id)
    if not reason:
        raise HTTPException(status_code=400, detail="Say why this order is cancelled")
    if po.get("status") == "part_received":
        raise HTTPException(status_code=400, detail="Part of this order was received. Use Close order instead, so what came in stays")
    await _move(po, ("approved", "arrived", "qc_done"), {"status": "cancelled", "cancelled_by": user["name"], "cancelled_at": now_iso(), "cancel_reason": reason},
                "Only an approved order that hasn't been received can be cancelled")
    await _reopen_request(po, user, "was cancelled")
    await create_audit_log(user["id"], user["name"], "cancel", "purchase_order", po_id, None, {"reason": reason})
    return {"message": "Purchase order cancelled"}


# ───────────── arrival, check, receipt ─────────────
# A PO is received only after approval: pending / rejected ones never reach stock, and a fully received (completed) one can't be
# put back to "arrived" and received a second time. A part-received one can arrive again with the rest.
_PO_STEP_FROM = {"arrival": ("approved", "arrived", "part_received"), "qc": ("approved", "arrived", "qc_done", "part_received"), "inbound": OPEN}


async def _po_for_step(po_id: str, step: str, user: Dict[str, Any]) -> Dict[str, Any]:
    po = await _po_for(user, po_id)
    status = po.get("status")
    if status not in _PO_STEP_FROM[step]:
        if status == "completed":
            raise HTTPException(status_code=400, detail="This PO has already been received. Use Edit to correct a quantity, or Reverse to undo it.")
        if status == "pending":
            raise HTTPException(status_code=400, detail="This PO hasn't been approved yet. Approve it first")
        if status in ("rejected", "cancelled"):
            raise HTTPException(status_code=400, detail=f"This PO was {status}. Raise a new PO instead")
        raise HTTPException(status_code=400, detail=f"Record the arrival before the QC check (this PO is '{status}')")
    return po


@router.put("/purchase-orders/{po_id}/arrival")
async def record_arrival(po_id: str, request: Request):
    body = await _json_object(request)
    user = await get_current_user(request)
    po = await _po_for_step(po_id, "arrival", user)
    transport = {k: str(body.get(k) or "") for k in ("transporter", "vehicle", "driver_contact", "lr_number")}
    await _move(po, _PO_STEP_FROM["arrival"], {"status": "arrived", "transport": transport, "arrived_at": now_iso(), "arrival_by": user["name"]}, "Someone else just updated this order. Reload it")
    return {"message": "Arrival recorded"}


@router.put("/purchase-orders/{po_id}/qc")
async def record_qc(po_id: str, request: Request):
    body = await _json_object(request)
    user = await get_current_user(request)
    po = await _po_for_step(po_id, "qc", user)
    qc = {k: "fail" if body.get(k) == "fail" else "pass" for k in ("qty_check", "damage_check", "spec_match", "overall")}
    if "fail" in (qc["qty_check"], qc["damage_check"], qc["spec_match"]) and not body.get("overall"):
        qc["overall"] = "fail"
    qc["notes"] = str(body.get("notes") or "")[:1000]
    if qc["overall"] == "fail" and not qc["notes"].strip():
        raise HTTPException(status_code=400, detail="Say what was wrong with the goods")
    await _move(po, _PO_STEP_FROM["qc"], {"status": "qc_done", "qc": qc, "qc_at": now_iso(), "qc_by": user["name"]}, "Someone else just updated this order. Reload it")
    return {"message": "QC recorded"}


def _has_place(item: Dict[str, Any]) -> bool:
    return any(item.get(k) for k in ("zone", "aisle", "shelf", "rack", "bin_location"))


def _storage(raw: Any, rows: List[Dict[str, Any]]) -> tuple:
    """Where the goods are put: {zone, aisle, shelf, rack, bin} (deeper levels optional), no free text. Left out, each item goes
    to the place it already has: one place typed for a mixed delivery used to move every item on it."""
    if isinstance(raw, str):
        raise HTTPException(status_code=400, detail="storage_location must be structured: {zone, aisle, shelf, rack, bin}")
    s = {k: (str((raw or {}).get(k) or "").strip() or None) for k in ("zone", "aisle", "shelf", "rack", "bin")}
    if not any(s.values()):
        without = [r["item"].get("name") for r in rows if r["now"] > 0 and not _has_place(r["item"])]
        if without:         # everything else goes back to its own place, so nothing has to be typed
            raise HTTPException(status_code=400, detail=f"Pick at least a zone or a bin for where this stock is being placed: {', '.join(without[:3])} has no place in the store yet")
        return s, "Usual place"
    return s, " / ".join(f"{k.title()} {v}" for k, v in s.items() if v)


async def _match_lines(po: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The order's stock lines with their stock item and what has come in so far. Freight and services aren't stock."""
    rows, lost = [], []
    for i, line in enumerate(po.get("items") or []):
        if line.get("service"):
            continue
        item = None
        if line.get("inventory_item_id") and ObjectId.is_valid(str(line["inventory_item_id"])):
            item = await db.inventory_items.find_one({"_id": ObjectId(str(line["inventory_item_id"]))})
        if not item and line.get("sku_code"):
            item = await db.inventory_items.find_one({"sku_code": line["sku_code"]})
        if not item:
            lost.append(line.get("name") or "Unknown item")
            continue
        rows.append({"index": i, "line": line, "item": item, "ordered": _f(line.get("qty")), "received": _f(line.get("received_qty"))})
    if lost:
        raise HTTPException(status_code=400, detail=f"Could not match to an inventory item: {', '.join(lost)}. Say which stock item each one is, or that it isn't kept in stock.")
    return rows


async def _linked(po: Dict[str, Any], asked: Any) -> Dict[str, Any]:
    """The order with the lines that had no stock item matched the way the person receiving it says: `inventory_item_id`, or
    `service` for something that isn't kept in stock."""
    items = [dict(i) for i in po.get("items") or []]
    for a in asked if isinstance(asked, list) else []:
        line = a.get("line") if isinstance(a, dict) else None
        if not isinstance(line, int) or not 0 <= line < len(items) or items[line].get("inventory_item_id"):
            continue
        if a.get("service") is True:
            items[line]["service"] = True
        elif a.get("inventory_item_id"):
            items[line]["inventory_item_id"] = str((await _stock_item(a["inventory_item_id"]))["_id"])
    return {**po, "items": items}


async def _stock_item(item_id: Any) -> Dict[str, Any]:
    item = await db.inventory_items.find_one({"_id": oid(str(item_id), "Stock item")})
    if not item:
        raise HTTPException(status_code=404, detail="That stock item was not found")
    return item


def _received_items(po: Dict[str, Any], rows: List[Dict[str, Any]], at: str) -> List[Dict[str, Any]]:
    """What has come in on the order so far, per stock item."""
    out = {str(r["inventory_item_id"]): dict(r) for r in po.get("received_items") or []}
    for r in rows:
        iid = str(r["item"]["_id"])
        had = out.setdefault(iid, {"inventory_item_id": iid, "name": r["item"]["name"], "sku_code": r["item"].get("sku_code"), "qty_received": 0.0})
        had.update({"qty_received": round(_f(had.get("qty_received")) + r["now"], 3), "received_at": at})
    return list(out.values())


@router.put("/purchase-orders/{po_id}/inbound")
async def complete_inbound(po_id: str, request: Request):
    """Goods into stock. Body: {storage_location: {zone, aisle, shelf, rack, bin}, place_new_only?, received?: [{line, qty}], update_cost?: true}.
    `place_new_only`: the place is for the items that have none yet; the others stay where they are kept.
    A line typed without a stock item is matched here: {line, qty, inventory_item_id} or {line, service: true}. `received` leaves the rest of the order open; without it everything still to come is received. The item's cost becomes this
    purchase's price before GST (that is what quotations add margin and GST to), when the order says what the GST was."""
    body = await _json_object(request)
    user = await get_current_user(request)
    if not await check_module_permission(user, "module_purchase_inbound", "create"):
        raise HTTPException(status_code=403, detail="You don't have permission to receive inventory against a purchase order")
    po = await _po_for_step(po_id, "inbound", user)
    asked = body.get("received")
    po = await _linked(po, asked)
    rows = await _match_lines(po)
    if (po.get("qc") or {}).get("overall") == "fail" and po.get("status") == "qc_done" and not isinstance(asked, list):
        raise HTTPException(status_code=400, detail="The check failed on this delivery. Enter how many of each item you are accepting (0 for none)")
    wanted = {}
    if isinstance(asked, list):
        for a in asked:
            try:
                wanted[int(a["line"])] = float(a.get("qty") or 0)
            except (KeyError, TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Enter the quantity received for each item as a number")
    for r in rows:
        left = max(r["ordered"] - r["received"], 0)
        r["now"] = wanted.get(r["index"], 0.0) if isinstance(asked, list) else left
        if not math.isfinite(r["now"]) or r["now"] < 0 or r["now"] > left + 1e-9:
            raise HTTPException(status_code=400, detail=f"{r['item']['name']}: {left:g} are still to come on this order, so {r['now']:g} can't be received. For extra goods, raise another order.")
    if rows and not any(r["now"] > 0 for r in rows):
        raise HTTPException(status_code=400, detail="Enter how many came in")
    places, place = _storage(body.get("storage_location"), rows)
    bill = str(body.get("bill_number") or "").strip()[:60]
    if bill:
        await twice.supplier_bill(db, {**po, "bill_number": bill}, skip=po_id)

    now = now_iso()
    items = [dict(i) for i in po.get("items") or []]
    for r in rows:
        items[r["index"]]["received_qty"] = round(r["received"] + r["now"], 3)
        items[r["index"]].setdefault("inventory_item_id", str(r["item"]["_id"]))
    done = all(r["received"] + r["now"] >= r["ordered"] - 1e-9 for r in rows)
    coming = [r for r in rows if r["now"] > 0]
    received = _received_items(po, coming, now)
    receipt = {"at": now, "by": user["name"], "place": place, "lines": [{"line": r["index"], "name": r["item"]["name"], "inventory_item_id": str(r["item"]["_id"]), "qty": r["now"], "cost": unit_cost(r["line"])} for r in coming]}
    # claim the order before touching stock, so two clicks can't both add it
    claimed = await db.purchase_orders.update_one({"_id": po["_id"], "status": po.get("status"), "receive_seq": po.get("receive_seq")}, {
        "$set": {"status": "completed" if done else "part_received", "items": items, "storage_location": place, "storage_location_struct": places, "received_items": received,
                 "receive_seq": int(po.get("receive_seq") or 0) + 1, **({"bill_number": bill} if bill else {}), **({"completed_at": now, "completed_by": user["id"], "completed_by_name": user["name"]} if done else {})},
        "$push": {"receipts": {**receipt, **({"bill_number": bill} if bill else {})}}})
    if claimed.matched_count == 0:
        raise HTTPException(status_code=400, detail="This PO has already been received. Use Edit to correct a quantity, or Reverse to undo it.")

    put_at = {k: v for k, v in {"zone": places["zone"], "aisle": places["aisle"], "shelf": places["shelf"], "rack": places["rack"], "bin_location": places["bin"]}.items() if v}
    cost_changes = []
    for r in coming:
        settled = body.get("place_new_only") is True and _has_place(r["item"])      # it already has its own place
        upd = {**({} if settled else put_at), "last_purchase_at": now, "updated_at": now}
        cost = unit_cost(r["line"])
        if cost > 0 and r["line"].get("gst_pct") is not None:
            upd["last_purchase_price"] = cost
            old = _f(r["item"].get("unit_price"))
            if body.get("update_cost", True) and abs(cost - old) >= 0.01:
                upd["unit_price"] = cost
                cost_changes.append({"inventory_item_id": str(r["item"]["_id"]), "name": r["item"]["name"], "from": old, "to": cost})
        await db.inventory_items.update_one({"_id": r["item"]["_id"]}, {"$inc": {"quantity": r["now"]}, "$set": upd})
    if cost_changes:
        await db.price_history.insert_many([{"cat": "pricelist", "product_id": c["inventory_item_id"], "item_name": c["name"], "action": "purchase", "before": {"unit_price": c["from"]},
                                             "after": {"unit_price": c["to"]}, "note": po.get("po_number"), "user_id": user["id"], "user_name": user["name"], "at": now} for c in cost_changes])
    await stock.log(db, [{"item": r["item"]["_id"], "qty": r["now"], "kind": "purchase_inbound", "ref_type": "purchase_order", "ref_id": po_id, "note": f"{po.get('po_number')}, {po.get('supplier_name')}"} for r in coming], user)
    await create_audit_log(user["id"], user["name"], "inbound_completed" if done else "inbound_partial", "purchase_order", po_id, None, receipt)
    left = [{"name": r["item"]["name"], "qty": round(r["ordered"] - r["received"] - r["now"], 3)} for r in rows if r["ordered"] - r["received"] - r["now"] > 1e-9]
    return {"message": "Inbound completed, inventory updated" if done else "Received. The rest of the order stays open", "status": "completed" if done else "part_received",
            "received_items": received, "still_to_come": left, "cost_changes": cost_changes}


@router.put("/purchase-orders/{po_id}/close")
async def close_po(po_id: str, request: Request):
    """The rest of a part-received order isn't coming: what came in stays, and the order stops waiting."""
    user = await require_module(request, "module_purchase_inbound", "edit")
    reason = str((await _json_object(request)).get("reason") or "").strip()[:300]
    po = await _po_for(user, po_id)
    now = now_iso()
    # the order is worth what was received
    items = [i if i.get("service") else {**i, "ordered_qty": _f(i.get("qty")), "qty": _f(i.get("received_qty"))} for i in po.get("items") or []]
    if not po.get("received_items"):
        raise HTTPException(status_code=400, detail="Nothing has been received on this order. Cancel it instead")
    items = [i for i in items if i.get("service") or i["qty"] > 0]
    await _move(po, ("part_received", "arrived", "qc_done"), {"status": "completed", "closed_short": True, "close_reason": reason, "items": items, **_amounts(items), "completed_at": now, "completed_by": user["id"],
                                                             "completed_by_name": user["name"]}, "Only a part-received order can be closed")
    await create_audit_log(user["id"], user["name"], "close_short", "purchase_order", po_id, {"total_amount": po.get("total_amount")}, {"reason": reason, **_amounts(items)})
    return {"message": "Order closed with what was received"}


@router.put("/purchase-orders/{po_id}/inbound/edit")
async def edit_inbound(po_id: str, payload: InboundEditRequest, request: Request):
    """Correct the received quantities. Applies only the DELTA to stock."""
    user = await get_current_user(request)
    if not await check_module_permission(user, "module_purchase_inbound", "edit"):
        raise HTTPException(status_code=403, detail="You don't have permission to edit a completed inbound")
    po = await _po_for(user, po_id)
    if po.get("status") not in RECEIVED:
        raise HTTPException(status_code=400, detail="Only a completed inbound can be edited")

    old = {str(r["inventory_item_id"]): r for r in po.get("received_items") or []}
    now, seen, planned = now_iso(), set(), []
    # Check every line before changing any stock (a refusal half-way used to leave the earlier lines' stock changed)
    for line in payload.lines:
        iid, new_qty = str(line.inventory_item_id), float(line.qty_received)
        if not math.isfinite(new_qty) or new_qty < 0 or new_qty > 1e7:
            raise HTTPException(status_code=400, detail="A received quantity can't be negative. Enter 0 or more")
        if iid in seen:
            raise HTTPException(status_code=400, detail="The same item is listed twice. Enter its total received quantity once")
        seen.add(iid)
        item = await db.inventory_items.find_one({"_id": ObjectId(iid)}) if ObjectId.is_valid(iid) else None
        if not item:
            raise HTTPException(status_code=400, detail=f"Inventory item {iid} not found")
        planned.append({"iid": iid, "item": item, "line": line, "old": _f((old.get(iid) or {}).get("qty_received")), "new": new_qty})
    less = {p["iid"]: p["old"] - p["new"] for p in planned if p["new"] < p["old"]}
    for p in planned:
        if p["iid"] in less and _f(p["item"].get("quantity")) < less[p["iid"]]:
            raise HTTPException(status_code=400, detail=f"Cannot reduce '{p['item']['name']}' by {less[p['iid']]:g}. Only {_f(p['item'].get('quantity')):g} left in stock (some has already been issued or sold elsewhere)")
    await stock.take(db, less, False, {p["iid"]: p["item"] for p in planned})
    await stock.put(db, {p["iid"]: p["new"] - p["old"] for p in planned if p["new"] > p["old"]})
    deltas = [{"inventory_item_id": p["iid"], "name": p["item"]["name"], "old_qty": p["old"], "new_qty": p["new"], "delta": round(p["new"] - p["old"], 3)} for p in planned if p["new"] != p["old"]]
    await stock.log(db, [{"item": d["inventory_item_id"], "qty": d["delta"], "kind": "purchase_inbound_edit", "ref_type": "purchase_order", "ref_id": po_id,
                          "note": f"{po.get('po_number')}: {d['old_qty']:g} → {d['new_qty']:g}"} for d in deltas], user)
    received = [{**(old.get(p["iid"]) or {}), "inventory_item_id": p["iid"], "name": p["item"]["name"], "sku_code": p["item"].get("sku_code"), "qty_received": p["new"],
                 "notes": p["line"].notes if p["line"].notes is not None else (old.get(p["iid"]) or {}).get("notes"), "received_at": (old.get(p["iid"]) or {}).get("received_at", now)} for p in planned]
    # Lines the edit didn't mention stay as received — dropping them made a later reversal leave their stock behind
    received += [r for iid, r in old.items() if iid not in seen]
    items = [dict(i) for i in po.get("items") or []]
    for p in planned:       # keep the line's own "received so far" right, so what is still to come stays right
        mine = [i for i in items if str(i.get("inventory_item_id") or "") == p["iid"]]
        if len(mine) == 1 and "received_qty" in mine[0]:
            mine[0]["received_qty"] = p["new"]
    upd = {"items": items, "received_items": received, "edited_at": now, "edited_by": user["name"], "edited": True, **({"storage_location": payload.storage_location} if payload.storage_location else {})}
    await db.purchase_orders.update_one({"_id": po["_id"]}, {"$set": upd, "$push": {"edit_history": {"edited_by": user["name"], "edited_at": now, "deltas": deltas,
                                                             "storage_location_changed": bool(payload.storage_location and payload.storage_location != po.get("storage_location"))}}})
    await create_audit_log(user["id"], user["name"], "inbound_edited", "purchase_order", po_id, old, received, details=str(deltas)[:2000])
    return {"message": "Inbound updated", "deltas": deltas}


# ───────────── undoing a receipt ─────────────
async def _reverse(po: Dict[str, Any], user: Dict[str, Any], why: str) -> None:
    """Takes back exactly what the order put into stock; refused when some of it was already used."""
    need: Dict[str, float] = {}
    for r in po.get("received_items") or []:
        need[str(r["inventory_item_id"])] = need.get(str(r["inventory_item_id"]), 0.0) + _f(r.get("qty_received"))
    need = {k: v for k, v in need.items() if v > 0}
    items = {iid: await db.inventory_items.find_one({"_id": ObjectId(iid)}) or {} for iid in need}
    short = [f"{i.get('name') or 'An item'}. Only {_f(i.get('quantity')):g} left" for iid, i in items.items() if _f(i.get("quantity")) < need[iid]]
    if short:
        raise HTTPException(status_code=400, detail="Cannot reverse. Stock has already moved: " + "; ".join(short))
    await stock.take(db, need, False, items)
    r = await db.purchase_orders.update_one({"_id": po["_id"], "status": {"$in": list(RECEIVED)}, "receive_seq": po.get("receive_seq")}, {
        "$set": {"status": "qc_done", "received_items": [], "reversed_at": now_iso(), "reversed_by": user["name"], "receive_seq": int(po.get("receive_seq") or 0) + 1,
                 "items": [{k: v for k, v in i.items() if k != "received_qty"} for i in po.get("items") or []]},
        "$unset": {"completed_at": "", "closed_short": ""}})
    if r.matched_count == 0:
        await stock.put(db, need)
        raise HTTPException(status_code=409, detail="Someone else just changed this order. Reload it")
    await stock.log(db, [{"item": iid, "qty": -q, "kind": "purchase_inbound_reversal", "ref_type": "purchase_order", "ref_id": str(po["_id"]), "note": f"{po.get('po_number')}: {why}"} for iid, q in need.items()], user)
    await serials.unreceive(db, user, str(po["_id"]), f"The receipt of {po.get('po_number')} was undone")


@router.delete("/purchase-orders/{po_id}/inbound")
async def reverse_inbound(po_id: str, request: Request):
    """Undo a receipt. Those with delete rights act directly; others are queued for someone else's approval."""
    user = await get_current_user(request)
    po = await _po_for(user, po_id)
    if po.get("status") not in RECEIVED:
        raise HTTPException(status_code=400, detail="Only a completed inbound can be reversed")
    if not await check_module_permission(user, "module_purchase_inbound", "delete"):
        if await db.inbound_action_requests.find_one({"po_id": po_id, "status": "pending"}):
            return {"status": "pending_approval", "message": "A reversal request for this PO is already awaiting admin approval"}
        await db.inbound_action_requests.insert_one({
            "po_id": po_id, "action": "reverse", "requested_by": user["id"], "requested_by_name": user["name"], "requested_at": now_iso(),
            "status": "pending", "location_id": po.get("location_id"), "supplier_name": po.get("supplier_name"), "po_number": po.get("po_number"),
            "received_items_snapshot": po.get("received_items", []),
        })
        await create_audit_log(user["id"], user["name"], "inbound_reversal_requested", "purchase_order", po_id)
        return {"status": "pending_approval", "message": "You don't have permission to reverse this directly. Request sent to an admin for approval"}
    await _reverse(po, user, "receipt reversed")
    await create_audit_log(user["id"], user["name"], "inbound_reversed", "purchase_order", po_id, po.get("received_items", []), None)
    return {"status": "reversed", "message": "Inbound reversed; stock removed"}


@router.get("/inbound-action-requests")
async def list_inbound_action_requests(request: Request, status: Optional[str] = None):
    user = await require_role("admin", "manager")(request)
    docs = await db.inbound_action_requests.find({"status": status} if status else {}).sort("requested_at", -1).to_list(200)
    return [{**{k: v for k, v in d.items() if k != "_id"}, "id": str(d["_id"])} for d in docs if location_allowed(user, d.get("location_id"))]


async def _pending_request(user: Dict[str, Any], req_id: str) -> Dict[str, Any]:
    doc = await db.inbound_action_requests.find_one({"_id": oid(req_id, "Request")})
    if not doc or doc.get("status") != "pending":
        raise HTTPException(status_code=400, detail="This request is no longer pending")
    if not location_allowed(user, doc.get("location_id")):
        raise HTTPException(status_code=403, detail="This request belongs to a location outside your assignment")
    return doc


@router.post("/inbound-action-requests/{req_id}/approve")
async def approve_inbound_action_request(req_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    doc = await _pending_request(user, req_id)
    not_your_own(user, doc)
    po = await db.purchase_orders.find_one({"_id": oid(doc["po_id"], "Purchase order")})
    if not po or po.get("status") not in RECEIVED:
        raise HTTPException(status_code=400, detail="PO is no longer in a completed state")
    await _reverse(po, user, "receipt reversed (approved)")
    await db.inbound_action_requests.update_one({"_id": doc["_id"]}, {"$set": {"status": "approved", "resolved_by": user["id"], "resolved_by_name": user["name"], "resolved_at": now_iso()}})
    await create_audit_log(user["id"], user["name"], "inbound_reversal_approved", "purchase_order", doc["po_id"])
    return {"message": "Reversal approved and applied"}


@router.post("/inbound-action-requests/{req_id}/reject")
async def reject_inbound_action_request(req_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    doc = await _pending_request(user, req_id)
    r = await db.inbound_action_requests.update_one({"_id": doc["_id"], "status": "pending"}, {"$set": {"status": "rejected", "resolved_by": user["id"], "resolved_by_name": user["name"], "resolved_at": now_iso()}})
    if r.matched_count == 0:
        raise HTTPException(status_code=400, detail="This request is no longer pending")
    return {"message": "Request rejected"}
