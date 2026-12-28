"""What a project needs from the store: the panels, inverter and battery its quotation was worked out with, and the items added to
it. Sending goods to the site and checking what was used both start from this list."""
from __future__ import annotations

from typing import Any, Dict, List

from bson import ObjectId

from project_numbers import _f


def _name(v: Any) -> str:
    return " ".join(str(v or "").lower().split())


def key(item_id: Any, name: Any) -> str:
    """One stock item, or one typed name."""
    return str(item_id or "") or _name(name)


async def quoted_items(db, project: Dict[str, Any]) -> List[Dict[str, Any]]:
    """[{inventory_item_id, name, sku_code, category, qty, unit_cost, in_stock}], each item once."""
    ps = (project.get("custom_fields") or {}).get("proposed_solution") or {}
    quick = ps.get("_quick") or {}
    want: List[Dict[str, Any]] = []
    for kind, qty in (("panel", _f(ps.get("panel_count")) or _f(quick.get("panel_count"))), ("inverter", 1.0), ("battery", _f(ps.get("battery_count")) or _f(quick.get("battery_count")))):
        typed = (ps.get(f"{kind}_custom") or {}).get("name")
        if qty > 0 and (ps.get(f"{kind}_item_id") or typed):
            want.append({"inventory_item_id": ps.get(f"{kind}_item_id") or None, "name": typed, "qty": qty, "unit_cost": None})
    for i in project.get("selected_items") or []:
        iid = i.get("inventory_item_id") or i.get("promoted_inventory_item_id") or i.get("item_id")
        want.append({"inventory_item_id": str(iid) if iid else None, "name": i.get("name"), "sku_code": i.get("sku_code"), "category": i.get("category"),
                     "qty": _f(i.get("quantity")), "unit_cost": _f(i.get("unit_price"))})
    ids = [ObjectId(str(w["inventory_item_id"])) for w in want if w["inventory_item_id"] and ObjectId.is_valid(str(w["inventory_item_id"]))]
    stock = {str(i["_id"]): i async for i in db.inventory_items.find({"_id": {"$in": ids}}, {"name": 1, "sku_code": 1, "category": 1, "unit_price": 1, "quantity": 1, "is_service": 1})}
    out: Dict[str, Dict[str, Any]] = {}
    for w in want:
        it = stock.get(str(w["inventory_item_id"] or "")) or {}
        if it.get("is_service") or w["qty"] <= 0:
            continue
        name = w.get("name") or it.get("name") or "Item"
        row = out.setdefault(key(w["inventory_item_id"] if it else None, name), {"inventory_item_id": w["inventory_item_id"] if it else None, "name": it.get("name") or name, "sku_code": it.get("sku_code") or w.get("sku_code"),
                                                                                "category": it.get("category") or w.get("category"), "qty": 0.0, "unit_cost": w["unit_cost"] or _f(it.get("unit_price")),
                                                                                "in_stock": _f(it.get("quantity")) if it else None})
        row["qty"] = round(row["qty"] + w["qty"], 3)
    return list(out.values())


async def sent_items(db, project_id: str) -> Dict[str, Dict[str, Any]]:
    """What went to the site so far (cancelled deliveries didn't happen): {key: {qty, from_stock, name, item}}."""
    out: Dict[str, Dict[str, Any]] = {}
    async for d in db.deliveries.find({"project_id": project_id, "status": {"$ne": "cancelled"}}):
        for it in d.get("items") or []:
            row = out.setdefault(key(it.get("inventory_item_id"), it.get("name")), {"qty": 0.0, "from_stock": 0.0, "name": it.get("name"), "item": it.get("inventory_item_id") or None})
            row["qty"] += _f(it.get("qty"))
            if d.get("stock_taken") and it.get("inventory_item_id"):
                row["from_stock"] += _f(it.get("qty"))
    return out
