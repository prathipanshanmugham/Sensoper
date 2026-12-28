"""Stock: taking it, putting it back, and one history per item.

Every change writes a line to `inventory_movements`, so an item's quantity can always be explained. Lines written before this
module are still read: `inventory_transactions` holds the older opening stock, corrections and imports.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from bson import ObjectId
from fastapi import HTTPException

from dates import now_iso

KIND_LABEL = {
    "opening": "Opening stock", "initial_stock": "Opening stock", "adjustment": "Count corrected", "adjust": "Count corrected", "import": "Import", "purchase": "Purchase",
    "purchase_inbound": "Purchase received", "purchase_inbound_edit": "Receipt corrected", "purchase_inbound_reversal": "Receipt reversed", "inbound_reversal": "Receipt reversed",
    "sale_out": "Direct sale", "sale_return": "Sale undone", "sale_edit_adjustment": "Sale edited", "sale_deleted": "Sale deleted",
    "ecommerce_sale_out": "Online order", "ecommerce_return_in": "Online order returned", "hard_delete_restore": "Record deleted", "hard_delete_reverse": "Record deleted",
    "delivery_out": "Sent to site", "delivery_cancelled": "Delivery cancelled", "project_return": "Came back from site", "reconciliation_return": "Came back from site",
    "brand_return_out": "Sent to the brand", "brand_return_in": "Replacement from the brand", "brand_return_cancelled": "Brand return cancelled",
}


def label(kind: Any) -> str:
    k = str(kind or "")
    return KIND_LABEL.get(k) or k.replace("_", " ").capitalize() or "Change"


def _num(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


async def needed(db, lines: Iterable[Dict[str, Any]], allow_short: bool = False, id_key: str = "inventory_item_id", qty_key: str = "quantity"):
    """({item id: quantity}, {item id: item}) for the lines that are stock items — two lines of one item count together.
    Refuses, before anything changes, when an item is missing or short."""
    need: Dict[str, float] = {}
    for ln in lines:
        if ln.get(id_key):
            need[str(ln[id_key])] = need.get(str(ln[id_key]), 0.0) + _num(ln.get(qty_key))
    items: Dict[str, Dict[str, Any]] = {}
    for iid, qty in need.items():
        item = await db.inventory_items.find_one({"_id": ObjectId(iid)}) if ObjectId.is_valid(iid) else None
        if not item:
            name = next((ln.get("name") for ln in lines if str(ln.get(id_key)) == iid), iid)
            raise HTTPException(status_code=400, detail=f"Inventory item {name} not found")
        have = _num(item.get("quantity"))
        if have < qty and not allow_short:
            raise HTTPException(status_code=400, detail=f"Insufficient stock for {item.get('name')}: available {have:g}, needed {qty:g}")
        items[iid] = item
    return need, items


async def take(db, need: Dict[str, float], allow_short: bool = False, items: Optional[Dict[str, Dict[str, Any]]] = None) -> None:
    """Takes the quantities off, all or nothing: if someone else used the stock meanwhile, what was taken goes back and the save
    is refused."""
    done = []
    for iid, qty in need.items():
        flt: Dict[str, Any] = {"_id": ObjectId(iid)}
        if not allow_short:
            flt["quantity"] = {"$gte": qty}
        r = await db.inventory_items.update_one(flt, {"$inc": {"quantity": -qty}})
        if r.matched_count == 0:
            for did, dq in done:
                await db.inventory_items.update_one({"_id": ObjectId(did)}, {"$inc": {"quantity": dq}})
            name = ((items or {}).get(iid) or {}).get("name", iid)
            raise HTTPException(status_code=400, detail=f"Insufficient stock for {name}. It was just used by someone else. Check the stock and try again.")
        done.append((iid, qty))


async def put(db, amounts: Dict[str, float]) -> None:
    for iid, qty in amounts.items():
        if qty and ObjectId.is_valid(str(iid)):
            await db.inventory_items.update_one({"_id": ObjectId(str(iid))}, {"$inc": {"quantity": qty}})


async def log(db, rows: Iterable[Dict[str, Any]], user: Optional[Dict[str, Any]] = None) -> None:
    """rows: {item, qty (+ in, − out), kind, ref_type, ref_id, note}"""
    now = now_iso()
    docs = [{"inventory_item_id": str(r["item"]), "movement_type": r["kind"], "quantity": r["qty"], "reference_type": r.get("ref_type"), "reference_id": r.get("ref_id"),
             "note": r.get("note") or "", "created_by": (user or {}).get("id"), "created_by_name": (user or {}).get("name"), "created_at": now} for r in rows if r.get("item") and r.get("qty")]
    if docs:
        await db.inventory_movements.insert_many(docs)


async def history(db, item: Dict[str, Any], limit: int = 200) -> List[Dict[str, Any]]:
    """Everything that changed an item's stock, newest first, with the quantity left after each — counted back from today's."""
    iid = str(item["_id"])
    rows = [{"id": str(m["_id"]), "at": m.get("created_at") or "", "type": m.get("movement_type") or "adjustment", "quantity": _num(m.get("quantity")), "notes": m.get("note") or "",
             "user_name": m.get("created_by_name") or "", "ref_type": m.get("reference_type"), "ref_id": m.get("reference_id")} async for m in db.inventory_movements.find({"inventory_item_id": iid})]
    async for t in db.inventory_transactions.find({"item_id": iid}):       # the two shapes older imports used are both read
        whole = str(t.get("notes") or "").startswith("Stock set to Odoo") and "set_to" not in t       # older syncs wrote the new count here, not the change
        rows.append({"id": str(t["_id"]), "at": t.get("timestamp") or t.get("created_at") or "", "type": t.get("type") or t.get("transaction_type") or "adjustment", "quantity": 0.0 if whole else _num(t.get("quantity")),
                     "notes": t.get("notes") or "", "user_name": t.get("user_name") or t.get("performed_by_name") or "", "ref_type": "project" if t.get("project_id") else None, "ref_id": t.get("project_id")})
    rows.sort(key=lambda r: str(r["at"]), reverse=True)
    who = {r["user_name"] for r in rows}
    ids = [m.get("created_by") async for m in db.inventory_movements.find({"inventory_item_id": iid, "created_by_name": {"$in": [None, ""]}}, {"created_by": 1})] if "" in who else []
    names = {str(u["_id"]): u.get("name") async for u in db.users.find({"_id": {"$in": [ObjectId(x) for x in set(ids) if ObjectId.is_valid(str(x))]}}, {"name": 1})} if ids else {}
    if names:
        by = {str(m["_id"]): names.get(str(m.get("created_by"))) async for m in db.inventory_movements.find({"inventory_item_id": iid}, {"created_by": 1})}
        for r in rows:
            r["user_name"] = r["user_name"] or by.get(r["id"]) or ""
    left = _num(item.get("quantity"))
    for r in rows:
        r["label"], r["left"], r["timestamp"] = label(r["type"]), round(left, 3), r["at"]
        left -= r["quantity"]
    return rows[:limit]
