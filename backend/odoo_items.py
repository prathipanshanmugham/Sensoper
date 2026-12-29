"""Which of our items is which product in Odoo.

A product is known by its Odoo id; the first time, by its code or its name. Several products may carry the same code in Odoo, while here a
code belongs to one item: the first keeps it, the others get their Odoo number behind it. An item that is here twice, entered by us and
brought in from Odoo, splits its stock, cost and sales over two; `join` makes one of them, once a person says so (Data check).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from bson import ObjectId

from dates import now_iso

FREE = {"$or": [{"odoo.id": None}, {"odoo.removed": True}]}          # not a product that is in Odoo now
SMALL = {"solar", "with", "and", "the", "of", "in", "for", "v", "w", "wp", "ah", "kw", "hp", "ph", "phase", "watts", "watt", "mm", "sq", "no", "nos"}
ALIKE = 0.5


def name_key(name: Any) -> str:
    """"ASHAPOWER NOVA-30" and "Asha Power Nova 30" are one name."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def likeness(a: Any, b: Any) -> float:
    """How far two names speak of the same thing, 0 to 1. Sizes and model numbers have to agree: a 550 W panel isn't a 605 W one, and
    "Solar panel" isn't either of them."""
    ka, kb = name_key(a), name_key(b)
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    pa, pb = (re.findall(r"[a-z]+|\d+", str(x or "").lower()) for x in (a, b))
    na, nb = ({p.lstrip("0") for p in ps if p.isdigit()} for ps in (pa, pb))
    if bool(na) != bool(nb) or not (na <= nb or nb <= na):
        return 0.0
    wa, wb = ({p[:-1] if len(p) > 3 and p.endswith("s") else p for p in ps if p not in SMALL and (len(p) > 1 or p.isdigit())} for ps in (pa, pb))
    ha, hb = [p for p in wa if p in kb], [p for p in wb if p in ka]
    if min(len(ha), len(hb)) < 2:
        return 0.0
    return round((len(ha) / len(wa) + len(hb) / len(wb)) / 2, 3)


def _same_size(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Two panels of 720 W, however their make is spelled."""
    big = [set(re.findall(r"\d{3,}", str(x.get("name") or ""))) for x in (a, b)]
    return a.get("category") == b.get("category") and a.get("category") in ("solar_panels", "inverters", "batteries") and bool(big[0]) and big[0] == big[1]


async def find(db, odoo_id: int, code: str, name: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """(our item for a product of Odoo's, or None when it is new; the code it has here)."""
    items = db.inventory_items
    doc = await items.find_one({"odoo.model": "product.product", "odoo.id": odoo_id}) or await items.find_one({"sku_code": code, **FREE})
    if not doc and len(name_key(name)) > 4:
        same = [i async for i in items.find({**FREE, "is_service": {"$ne": True}}, {"name": 1}) if name_key(i.get("name")) == name_key(name)]
        doc = await items.find_one({"_id": same[0]["_id"]}) if len(same) == 1 else None
    taken = await items.find_one({"sku_code": code, **({"_id": {"$ne": doc["_id"]}} if doc else {})}, {"_id": 1})
    return doc, f"{code}-{odoo_id}" if taken else code


# ───────────── the same item, here twice ─────────────
async def used_here(db, item_id: str) -> bool:
    """Has anybody worked with it here? Copies of Odoo's orders, and the count that came along with it, don't say so."""
    ours = {"source": {"$ne": "odoo"}}
    for coll, q in ((db.inventory_transactions, {"item_id": item_id, "user_name": {"$ne": "Odoo sync"}}), (db.sales, {"lines.inventory_item_id": item_id, **ours}), (db.material_quotes, {"lines.inventory_item_id": item_id, **ours}),
                    (db.purchase_orders, {"items.inventory_item_id": item_id, **ours}), (db.purchase_requests, {"lines.inventory_item_id": item_id}), (db.deliveries, {"items.inventory_item_id": item_id}), (db.projects, {"selected_items.inventory_item_id": item_id}),
                    (db.material_kits, {"lines.inventory_item_id": item_id}), (db.serials, {"item_id": item_id}), (db.ecommerce_listings, {"inventory_item_id": item_id}), (db.brand_returns, {"inventory_item_id": item_id})):
        if await coll.find_one(q, {"_id": 1}):
            return True
    return False


async def twice(db) -> List[Dict[str, Any]]:
    """Items brought in from Odoo that look like one of ours: [{id, item, near: [(likeness, ours)]}]."""
    q = {"active": {"$ne": False}, "is_service": {"$ne": True}}
    keep = {"name": 1, "sku_code": 1, "quantity": 1, "unit_price": 1, "category": 1, "odoo.id": 1, "odoo_created": 1}
    ours = [i async for i in db.inventory_items.find({**q, "odoo.id": None}, keep)]
    out = []
    async for i in db.inventory_items.find({**q, "odoo.model": "product.product", "odoo.removed": {"$ne": True}, "odoo_created": True}, keep):
        near = sorted(((max(likeness(i.get("name"), o.get("name")), ALIKE if _same_size(i, o) else 0), o) for o in ours), key=lambda x: -x[0])
        near = [x for x in near if x[0] >= ALIKE][:5]
        if near:
            out.append({"id": str(i["_id"]), "item": i, "near": near})
    return out


async def join(db, user: Dict[str, Any], theirs: str, ours: str) -> bool:
    """The item from Odoo and ours are the same: ours stays, with its stock, cost and history, and is the one the sync knows from now on.
    Odoo's orders point to it. False when somebody has worked with the other one."""
    ids = [ObjectId(x) if ObjectId.is_valid(x) else None for x in (theirs, ours)]
    a = await db.inventory_items.find_one({"_id": ids[0], "odoo.model": "product.product", "odoo_created": True}) if all(ids) else None
    b = await db.inventory_items.find_one({"_id": ids[1], "odoo.id": None}) if a else None
    if not b or await used_here(db, theirs):
        return False
    link = {**a["odoo"], "joined_at": now_iso()}
    blank = {k: a[k] for k in ("hsn_code", "gst_percentage", "unit_price", "margin_pct") if a.get(k) and not b.get(k)}
    await db.inventory_items.delete_one({"_id": a["_id"]})
    done = await db.inventory_items.update_one({"_id": b["_id"], "odoo.id": None}, {"$set": {**blank, "odoo": link, "updated_at": now_iso()}})
    if done.matched_count == 0:          # linked to another one meanwhile: nothing was joined
        await db.inventory_items.insert_one(a)
        return False
    await db.inventory_transactions.delete_many({"item_id": theirs, "user_name": "Odoo sync"})
    from sales import upsert_odoo_sale
    for coll, part in ((db.material_quotes, "lines"), (db.purchase_orders, "items"), (db.sales, "lines")):
        async for d in coll.find({f"{part}.inventory_item_id": theirs}):
            rows = [{**x, "inventory_item_id": ours, "sku_code": b.get("sku_code") or x.get("sku_code")} if x.get("inventory_item_id") == theirs else x for x in d[part]]
            await coll.update_one({"_id": d["_id"]}, {"$set": {part: rows}})
            if coll.name == "material_quotes":
                await upsert_odoo_sale(db, {**d, part: rows})          # its profit with our cost
    from core import create_audit_log
    await create_audit_log(user["id"], user.get("name", ""), "update", "inventory_item", ours, {"joined": {k: a.get(k) for k in ("name", "sku_code", "quantity", "unit_price")}}, {"name": b.get("name"), "odoo_id": link["id"]})
    return True


def options(row: Dict[str, Any]) -> List[Dict[str, str]]:
    return [{"id": str(o["_id"]), "label": f"{o.get('name')} ({o.get('sku_code')})"} for _, o in row["near"]]

