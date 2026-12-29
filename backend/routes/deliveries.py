"""Material sent out. A delivery to a project takes its goods out of stock; goods a direct sale already took out aren't taken twice."""

import math
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

import serials
import stock
from core import check_module_permission, create_audit_log, db, get_current_user, require_module
from dates import now_iso, to_day, today_ist
from guard import not_twice, oid
from locations import location_allowed, location_scope_filter
from models import DeliveryOutboundCreate, DeliveryOutboundEdit
from project_items import key, quoted_items, sent_items

router = APIRouter()


def _items(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list) or not raw or not all(isinstance(i, dict) for i in raw):
        raise HTTPException(status_code=400, detail="Add at least one item")
    out = []
    for i in raw:
        name = str(i.get("name") or "").strip()
        try:
            qty = float(i.get("qty") or 0)
        except (TypeError, ValueError):
            qty = 0.0
        if not name or not math.isfinite(qty) or qty <= 0 or qty > 1e7:
            raise HTTPException(status_code=400, detail=f"{name or 'An item'}: every item needs a name and a quantity of more than 0")
        iid = i.get("inventory_item_id") or None
        if iid and not ObjectId.is_valid(str(iid)):
            raise HTTPException(status_code=400, detail=f"{name}: pick the stock item again")
        out.append({**i, "name": name, "qty": qty, "inventory_item_id": str(iid) if iid else None})
    return out


async def _delivery_for(user: Dict[str, Any], delivery_id: str) -> Dict[str, Any]:
    d = await db.deliveries.find_one({"_id": oid(delivery_id, "Delivery")})
    if not d or not location_allowed(user, d.get("location_id")):
        raise HTTPException(status_code=404, detail="Delivery not found")
    return d


def _short_ok(user: Dict[str, Any], asked: bool) -> bool:
    return bool(asked) and user.get("role") in ("admin", "manager")


def _of(items: List[Dict[str, Any]]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for i in items or []:
        if i.get("inventory_item_id"):
            out[str(i["inventory_item_id"])] = out.get(str(i["inventory_item_id"]), 0.0) + float(i.get("qty") or 0)
    return out


async def _with_cost(items: List[Dict[str, Any]], had: Any = ()) -> List[Dict[str, Any]]:
    """What one cost on the day it left, kept on the line: the project's real cost doesn't move when the price does."""
    kept = {str(i.get("inventory_item_id")): i["cost_price"] for i in had or [] if i.get("cost_price")}
    ids = [ObjectId(i["inventory_item_id"]) for i in items if i["inventory_item_id"] and i["inventory_item_id"] not in kept]
    now = {str(x["_id"]): float(x.get("unit_price") or 0) async for x in db.inventory_items.find({"_id": {"$in": ids}}, {"unit_price": 1})} if ids else {}
    return [{**i, "cost_price": kept.get(i["inventory_item_id"]) or now.get(i["inventory_item_id"], 0.0)} if i["inventory_item_id"] else i for i in items]


def _where(d: Dict[str, Any]) -> str:
    return f"{d.get('number') or 'Delivery'}, {d.get('customer_name') or ''}".strip(" ·")


async def _number() -> str:
    from pymongo import ReturnDocument
    doc = await db.counters.find_one_and_update({"_id": "delivery_number"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
    return f"DC-{int(doc['seq']):04d}"


@router.post("/deliveries")
async def create_delivery(delivery: DeliveryOutboundCreate, request: Request):
    user = await require_module(request, "module_delivery_outbound", "create")
    pid = str(delivery.project_id or "")
    project = await db.projects.find_one({"_id": ObjectId(pid)}, {"location_id": 1, "status": 1}) if ObjectId.is_valid(pid) else None
    if pid and not project or project and not location_allowed(user, project.get("location_id")):
        raise HTTPException(status_code=404, detail="Project not found")   # not to another branch's project
    if not delivery.customer_name.strip():
        raise HTTPException(status_code=400, detail="Enter the customer name")
    items = await _with_cost(_items(delivery.items))
    take = delivery.take_stock if delivery.take_stock is not None else True
    need, found = await stock.needed(db, items, _short_ok(user, delivery.allow_short), qty_key="qty") if take else ({}, {})
    doc = {
        "project_id": delivery.project_id, "customer_name": delivery.customer_name.strip(),
        "customer_address": delivery.customer_address, "customer_contact": delivery.customer_contact,
        "items": items, "stock_taken": bool(need), "transporter_name": delivery.transporter_name,
        "vehicle_number": delivery.vehicle_number, "driver_contact": delivery.driver_contact,
        "dispatch_date": delivery.dispatch_date or today_ist().isoformat(), "delivery_date": delivery.delivery_date,
        "distance_km": max(delivery.distance_km, 0), "notes": delivery.notes,
        "location_id": (project or {}).get("location_id") or user.get("default_location_id"),
        "status": "dispatched", "created_by": user["id"], "created_by_name": user["name"], "created_at": now_iso()
    }
    async with not_twice(db, f"delivery:{user['id']}:{pid or doc['customer_name']}:{sorted((i['name'], i['qty']) for i in items)}", "This delivery"):
        await stock.take(db, need, _short_ok(user, delivery.allow_short), found)
        doc["number"] = await _number()
        result = await db.deliveries.insert_one(doc)
    did = str(result.inserted_id)
    await stock.log(db, [{"item": k, "qty": -q, "kind": "delivery_out", "ref_type": "delivery", "ref_id": did, "note": _where(doc)} for k, q in need.items()], user)
    await create_audit_log(user["id"], user["name"], "create", "delivery", did, None, {"number": doc["number"], "items": items, "stock_taken": doc["stock_taken"]})
    return {"id": did, "number": doc["number"], "stock_taken": doc["stock_taken"], "message": "Delivery created"}


@router.get("/deliveries")
async def list_deliveries(request: Request, status: str = None, location_id: str = None, project_id: Optional[str] = None):
    user = await get_current_user(request)
    query = {**({"status": status} if status and status != "all" else {}), **({"project_id": project_id} if project_id else {}), **location_scope_filter(user, location_id)}
    dels = await db.deliveries.find(query).sort("created_at", -1).to_list(1000)
    for d in dels:
        d["id"] = str(d.pop("_id"))
    return dels


@router.get("/deliveries/for-project/{project_id}")
async def what_to_send(project_id: str, request: Request):
    """The customer and what their quotation still needs at the site: quoted less what already went."""
    user = await get_current_user(request)
    p = await db.projects.find_one({"_id": oid(project_id, "Project"), "deleted_at": {"$exists": False}})
    if not p or not location_allowed(user, p.get("location_id")):
        raise HTTPException(status_code=404, detail="Project not found")
    sent = await sent_items(db, project_id)
    rows = []
    for i in await quoted_items(db, p):
        gone = (sent.get(key(i["inventory_item_id"], i["name"])) or sent.get(key(None, i["name"])) or {}).get("qty", 0.0)
        rows.append({k: i[k] for k in ("inventory_item_id", "name", "sku_code", "in_stock")} | {"quoted": i["qty"], "sent": round(gone, 3), "left": round(max(i["qty"] - gone, 0), 3)})
    c = p.get("customer") or {}
    return {"project_id": project_id, "reference_number": p.get("reference_number"), "status": p.get("status"), "items": rows,
            "customer": {"name": c.get("name") or "", "phone": c.get("phone") or "", "address": (p.get("location") or {}).get("address") or c.get("address") or ""}}


@router.put("/deliveries/{delivery_id}/complete")
async def complete_delivery(delivery_id: str, request: Request):
    """The goods arrived. Only one that is on its way can be delivered."""
    user = await get_current_user(request)
    d = await _delivery_for(user, delivery_id)
    r = await db.deliveries.update_one({"_id": d["_id"], "status": "dispatched"}, {"$set": {"status": "delivered", "completed_at": now_iso(), "completed_by": user["name"],
                                                                                          **({} if to_day(d.get("delivery_date")) else {"delivery_date": today_ist().isoformat()})}})
    if r.matched_count == 0:
        raise HTTPException(status_code=400, detail=f"This delivery is already {d.get('status')}")
    await create_audit_log(user["id"], user["name"], "delivery_completed", "delivery", delivery_id)
    return {"message": "Delivery completed"}


@router.put("/deliveries/{delivery_id}")
async def edit_delivery(delivery_id: str, payload: DeliveryOutboundEdit, request: Request):
    """Edit a delivery's items/transporter/dates. Dispatched deliveries editable by anyone with edit
    rights; delivered ones require admin + a stated reason, since changing history is unusual."""
    user = await get_current_user(request)
    if not await check_module_permission(user, "module_delivery_outbound", "edit"):
        raise HTTPException(status_code=403, detail="You don't have permission to edit deliveries")
    d = await _delivery_for(user, delivery_id)
    if d.get("status") == "delivered":
        if user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Only an admin can edit a delivery that has already been delivered")
        if not payload.admin_reason:
            raise HTTPException(status_code=400, detail="Please state a reason for editing a delivered outbound. This is unusual and gets logged")
    elif d.get("status") != "dispatched":
        raise HTTPException(status_code=400, detail=f"Cannot edit a delivery that is '{d.get('status')}'")

    items = _items(payload.items) if payload.items is not None else None
    changed = items is not None and [(i["name"], i["qty"], i["inventory_item_id"]) for i in items] != [(i.get("name"), float(i.get("qty") or 0), i.get("inventory_item_id") or None) for i in d.get("items") or []]
    if changed and d.get("project_id"):
        recon = await db.material_reconciliation.find_one({"project_id": d["project_id"]})
        if recon and not payload.confirm_reconciliation_impact:
            return {"status": "needs_confirmation",
                    "message": "This project's material reconciliation has already started. Changing quantities here will change its 'issued' figures. Confirm to proceed."}

    now = now_iso()
    fields = ("items", "transporter_name", "vehicle_number", "driver_contact", "dispatch_date", "delivery_date", "notes")
    before = {k: d.get(k) for k in fields}
    upd: Dict[str, Any] = {"edited": True, "edited_at": now, "edited_by": user["name"], **{k: getattr(payload, k) for k in fields if k != "items" and getattr(payload, k) is not None}}
    if items is not None:
        upd["items"] = await _with_cost(items, d.get("items"))
    if d.get("status") == "delivered":
        upd["post_delivery_edit_reason"] = payload.admin_reason
    moves: Dict[str, float] = {}
    if changed and d.get("stock_taken"):
        was, now_out = _of(d.get("items")), _of(items)
        moves = {k: now_out.get(k, 0.0) - was.get(k, 0.0) for k in {*was, *now_out} if now_out.get(k, 0.0) != was.get(k, 0.0)}      # + = more goes out
        more = {k: v for k, v in moves.items() if v > 0}
        short = _short_ok(user, payload.allow_short)
        _, found = await stock.needed(db, [{"inventory_item_id": k, "qty": v} for k, v in more.items()], short, qty_key="qty")
        await stock.take(db, more, short, found)
        await stock.put(db, {k: -v for k, v in moves.items() if v < 0})
    after = {k: upd.get(k, before.get(k)) for k in before}
    entry = {"edited_by": user["name"], "edited_at": now, "before": before, "after": after, "reason": payload.admin_reason if d.get("status") == "delivered" else None}
    await db.deliveries.update_one({"_id": d["_id"]}, {"$set": upd, "$push": {"edit_history": entry}})
    await stock.log(db, [{"item": k, "qty": -v, "kind": "delivery_out" if v > 0 else "delivery_cancelled", "ref_type": "delivery", "ref_id": delivery_id, "note": f"{_where(d)} edited"} for k, v in moves.items()], user)
    await create_audit_log(user["id"], user["name"], "delivery_edited", "delivery", delivery_id, before, after)
    return {"status": "updated", "message": "Delivery updated"}


async def apply_delivery_cancellation(delivery_id: str, user: Dict[str, Any]) -> bool:
    """Voids a delivery that hasn't arrived; goods it took out of stock come back. False when it had already moved on."""
    d = await db.deliveries.find_one_and_update({"_id": ObjectId(delivery_id), "status": "dispatched"}, {"$set": {"status": "cancelled", "cancelled_at": now_iso(), "cancelled_by": user.get("name")}})
    if not d:
        return False
    if d.get("stock_taken"):
        back = _of(d.get("items"))
        await stock.put(db, back)
        await stock.log(db, [{"item": k, "qty": q, "kind": "delivery_cancelled", "ref_type": "delivery", "ref_id": delivery_id, "note": _where(d)} for k, q in back.items()], user)
    await serials.back(db, user, "delivery_id", delivery_id, f"Delivery {d.get('number') or ''} cancelled")
    return True


@router.delete("/deliveries/{delivery_id}")
async def cancel_delivery(delivery_id: str, request: Request):
    """Cancel a dispatched-but-not-yet-delivered outbound; its goods go back into stock."""
    user = await get_current_user(request)
    d = await _delivery_for(user, delivery_id)
    if d.get("status") != "dispatched":
        raise HTTPException(status_code=400, detail="Only a dispatched (not yet delivered) outbound can be cancelled")
    if not await check_module_permission(user, "module_delivery_outbound", "delete"):
        if await db.action_requests.find_one({"resource_type": "delivery", "resource_id": delivery_id, "status": "pending"}):
            return {"status": "pending_approval", "message": "A cancellation request for this delivery is already awaiting admin approval"}
        await db.action_requests.insert_one({
            "resource_type": "delivery", "resource_id": delivery_id, "action": "cancel",
            "requested_by": user["id"], "requested_by_name": user["name"],
            "status": "pending", "requested_at": now_iso(), "location_id": d.get("location_id"),
            "snapshot": {k: v for k, v in d.items() if k != "_id"},
        })
        await create_audit_log(user["id"], user["name"], "delivery_cancel_requested", "delivery", delivery_id)
        return {"status": "pending_approval", "message": "You don't have permission to cancel this delivery. Request sent to an admin for approval"}
    if not await apply_delivery_cancellation(delivery_id, user):
        raise HTTPException(status_code=400, detail="Only a dispatched (not yet delivered) outbound can be cancelled")
    await create_audit_log(user["id"], user["name"], "delivery_cancelled", "delivery", delivery_id, d.get("items"), None)
    return {"status": "cancelled", "message": "Delivery cancelled" + ("; the goods are back in stock" if d.get("stock_taken") else "")}
