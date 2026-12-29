"""Solution kits: a list of parts that goes into a quotation in one tap. What a kit costs, sells for and how many can be made from
stock is worked out from the stock list each time, so a kit never shows an old name or price."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request

from business_numbers import is_stock_item, sell_price
from core import create_audit_log, db, get_current_user, require_role
from guard import oid
from kit_categories import resolve_category
from models import MaterialKitCreate, MaterialKitUpdate
from pricing_slabs import price_for

router = APIRouter()
NEAR = 0.25          # a kit is offered for a plant up to this much smaller or bigger than it, when it has no range of its own


def _kit(k: Dict[str, Any], items: Dict[str, Dict[str, Any]], slabs: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    lines, cost, price, gst, no_price, makes = [], 0.0, 0.0, 0.0, 0, []
    for l in k.get("lines") or []:
        it, qty = items.get(str(l.get("inventory_item_id") or "")), float(l.get("quantity") or 0)
        gone = bool(l.get("inventory_item_id")) and (not it or it.get("active") is False)
        each = float((it or {}).get("unit_price") or 0)
        sells = sell_price(it) if it else 0.0
        if it and not gone:
            cost += each * qty
            price += sells * qty
            gst += sells * qty * float(it.get("gst_percentage") or 0) / 100
            if is_stock_item(it) and qty > 0:
                makes.append(int(max(0.0, float(it.get("quantity") or 0)) // qty))
        if gone or not each:
            no_price += 1
        lines.append({**l, "name": (it or {}).get("name") or l.get("name"), "unit_price": each or None, "sell_price": round(sells, 2) or None,
                      "in_stock": (it or {}).get("quantity") if it and is_stock_item(it) else None, "gone": gone})
    slab_doc = slabs.get(k.get("category"))
    # a pump rate is per HP: without the pump's HP there is no package price (the kW used to be multiplied by the HP rate)
    size = k.get("size_value") or (None if (slab_doc or {}).get("unit") == "hp" else k.get("capacity_kw"))
    return {"id": str(k["_id"]), "name": k.get("name"), "category": k.get("category") or k.get("system_type"), "system_type": k.get("system_type"),
            "capacity_kw": k.get("capacity_kw", 0), "capacity_min_kw": k.get("capacity_min_kw"), "capacity_max_kw": k.get("capacity_max_kw"),
            "size_value": k.get("size_value"), "description": k.get("description"), "lines": lines, "active": k.get("active", True) is not False,
            "cost": round(cost, 2), "price": round(price, 2), "price_with_gst": round(price + gst, 2), "without_price": no_price,
            "can_make": min(makes) if makes else None, "slab_price": price_for(slab_doc, float(size or 0)),
            "created_at": k.get("created_at"), "updated_at": k.get("updated_at")}


async def _with_prices(docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from bson import ObjectId
    ids = {str(l.get("inventory_item_id")) for k in docs for l in k.get("lines") or [] if ObjectId.is_valid(str(l.get("inventory_item_id") or ""))}
    items = {str(i["_id"]): i async for i in db.inventory_items.find({"_id": {"$in": [ObjectId(x) for x in ids]}})} if ids else {}
    cats = [k.get("category") for k in docs if k.get("category")]
    slabs = {d["category"]: d async for d in db.pricing_slabs.find({"category": {"$in": cats}, "active": {"$ne": False}})} if cats else {}
    return [_kit(k, items, slabs) for k in docs]


def fits(k: Dict[str, Any], kw: float) -> bool:
    """Is this kit meant for a plant of this size? Its own range, or within a quarter of its size. (The nearest kit was offered
    whatever its size: a 3 kW kit for a 100 kW plant.)"""
    lo, hi, size = k.get("capacity_min_kw"), k.get("capacity_max_kw"), float(k.get("capacity_kw") or 0)
    if lo is not None and hi is not None:
        return float(lo) <= kw <= float(hi)
    return size > 0 and abs(size - kw) <= size * NEAR


def _check(doc: Dict[str, Any]) -> None:
    if not str(doc.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="Give the kit a name")
    if not doc.get("lines"):
        raise HTTPException(status_code=400, detail="Add at least one part")
    for l in doc["lines"]:
        if not str(l.get("name") or "").strip():
            raise HTTPException(status_code=400, detail="Every part needs a name")
        if not float(l.get("quantity") or 0) > 0:
            raise HTTPException(status_code=400, detail=f"{l['name']}: how many?")
    lo, hi = doc.get("capacity_min_kw"), doc.get("capacity_max_kw")
    if lo is not None and hi is not None and float(lo) > float(hi):
        raise HTTPException(status_code=400, detail="“From” is bigger than “to”")
    if doc.get("system_type") and not float(doc.get("capacity_kw") or 0) > 0:
        raise HTTPException(status_code=400, detail="Enter the plant size in kW")


@router.get("/material-kits")
async def list_material_kits(request: Request, system_type: Optional[str] = None, capacity_kw: Optional[float] = None, category: Optional[str] = None, include_off: bool = False):
    await get_current_user(request)
    q: Dict[str, Any] = {} if include_off else {"active": {"$ne": False}}
    if system_type:
        q["system_type"] = system_type
    if category:
        q["category"] = category
    out = await _with_prices(await db.material_kits.find(q).sort([("category", 1), ("capacity_kw", 1), ("name", 1)]).to_list(500))
    if capacity_kw is not None:          # nearest size first
        out.sort(key=lambda r: abs(float(r.get("capacity_kw") or 0) - capacity_kw))
    return out


@router.get("/material-kits/match")
async def match_material_kit(request: Request, system_type: str, capacity_kw: float):
    """The kit for a plant of this kind and size, or None."""
    await get_current_user(request)
    docs = [k async for k in db.material_kits.find({"system_type": system_type, "active": {"$ne": False}}) if fits(k, capacity_kw)]
    docs.sort(key=lambda k: abs(float(k.get("capacity_kw") or 0) - capacity_kw))
    out = await _with_prices(docs)
    return {"match": out[0] if out else None, "candidates": out}


@router.get("/material-kits/{kit_id}")
async def get_material_kit(kit_id: str, request: Request):
    await get_current_user(request)
    kit = await db.material_kits.find_one({"_id": oid(kit_id, "Kit")})
    if not kit:
        raise HTTPException(status_code=404, detail="Kit not found")
    return (await _with_prices([kit]))[0]


@router.post("/material-kits")
async def create_material_kit(kit: MaterialKitCreate, request: Request):
    user = await require_role("admin", "manager")(request)
    doc = kit.model_dump()
    doc["category"], doc["system_type"] = await resolve_category(db, kit.category, kit.system_type)
    _check(doc)
    now = datetime.now(timezone.utc).isoformat()
    doc.update(name=doc["name"].strip(), created_at=now, updated_at=now, created_by=user["id"])
    res = await db.material_kits.insert_one(doc)
    await create_audit_log(user["id"], user["name"], "create", "material_kit", str(res.inserted_id), None, {"name": doc["name"]})
    return {"id": str(res.inserted_id), "message": "Kit created"}


@router.put("/material-kits/{kit_id}")
async def update_material_kit(kit_id: str, updates: MaterialKitUpdate, request: Request):
    user = await require_role("admin", "manager")(request)
    kit = await db.material_kits.find_one({"_id": oid(kit_id, "Kit")})
    if not kit:
        raise HTTPException(status_code=404, detail="Kit not found")
    upd = updates.model_dump(exclude_unset=True)          # a range or size that is emptied is really emptied
    if upd.get("category") or upd.get("system_type"):
        moved = (upd.get("category") or upd.get("system_type")) != kit.get("category")
        upd["category"], upd["system_type"] = await resolve_category(db, upd.get("category"), upd.get("system_type")) if moved else (kit.get("category"), kit.get("system_type"))
    if set(upd) != {"active"}:
        _check({**kit, **upd})
    upd["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.material_kits.update_one({"_id": kit["_id"]}, {"$set": upd})
    await create_audit_log(user["id"], user["name"], "update", "material_kit", kit_id, {k: kit.get(k) for k in upd if k != "lines"}, {k: v for k, v in upd.items() if k != "lines"})
    return {"message": "Kit updated"}


@router.delete("/material-kits/{kit_id}")
async def delete_material_kit(kit_id: str, request: Request):
    """Quotations keep their own copy of the parts, so a kit can go at any time."""
    user = await require_role("admin", "manager")(request)
    kit = await db.material_kits.find_one({"_id": oid(kit_id, "Kit")})
    if not kit:
        raise HTTPException(status_code=404, detail="Kit not found")
    await db.material_kits.delete_one({"_id": kit["_id"]})
    await create_audit_log(user["id"], user["name"], "delete", "material_kit", kit_id, {k: v for k, v in kit.items() if k != "_id"}, None)
    return {"message": "Kit deleted"}
