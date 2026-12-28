"""Ecommerce marketplace module — platforms, listings and orders (Iteration 46
Change 2). Listings link straight to `inventory_items` (no separate product
master). Orders decrement stock through the SAME `inventory_movements` trail
Direct Sales already uses, so stock, margin and revenue stay consistent
everywhere else in the system reads inventory from.

No live Amazon/Flipkart Seller API integration in this pass — platforms and
orders are managed manually or via CSV import (preview-before-commit, same
pattern as the inventory import fix).
"""
from __future__ import annotations
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone
from pydantic import BaseModel
from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request, UploadFile, File
import re
import csv
import io
import math

import stock
from business_numbers import sell_price
from dates import ist_day, to_day, today_ist
from guard import not_twice, oid

ORDER_STATUSES = ("placed", "shipped", "delivered", "returned", "cancelled", "refunded")


# ═══════════ Models ═══════════

class PlatformCreate(BaseModel):
    name: str
    platform_type: str = "marketplace"      # marketplace | custom_website | other
    seller_id: Optional[str] = ""
    store_url: Optional[str] = ""
    commission_pct: float = 0
    api_credentials_ref: Optional[str] = ""  # label only, never a raw secret
    onboarded_date: Optional[str] = None


class PlatformUpdate(BaseModel):
    name: Optional[str] = None
    platform_type: Optional[str] = None
    seller_id: Optional[str] = None
    store_url: Optional[str] = None
    commission_pct: Optional[float] = None
    api_credentials_ref: Optional[str] = None
    active: Optional[bool] = None


class ListingCreate(BaseModel):
    platform_id: str
    inventory_item_id: str
    platform_sku: str
    platform_listing_id: Optional[str] = ""
    listing_title: Optional[str] = ""
    listing_url: Optional[str] = ""
    listed_price: float
    platform_commission_pct: Optional[float] = None   # per-listing override of the platform default
    status: str = "draft"                              # draft|live|paused|delisted|out_of_stock
    category_on_platform: Optional[str] = ""
    images: Optional[List[str]] = []


class ListingUpdate(BaseModel):
    platform_sku: Optional[str] = None
    platform_listing_id: Optional[str] = None
    listing_title: Optional[str] = None
    listing_url: Optional[str] = None
    listed_price: Optional[float] = None
    platform_commission_pct: Optional[float] = None
    status: Optional[str] = None
    category_on_platform: Optional[str] = None
    images: Optional[List[str]] = None


class BulkStatusUpdate(BaseModel):
    listing_ids: List[str]
    status: str


class OrderLine(BaseModel):
    listing_id: Optional[str] = None
    inventory_item_id: str
    quantity: float
    sold_price: float


class OrderCreate(BaseModel):
    platform_id: str
    platform_order_id: str
    order_date: str
    customer_name_masked: Optional[str] = ""
    lines: List[OrderLine]
    shipping_cost: Optional[float] = 0
    payment_status: Optional[str] = "pending"
    order_status: Optional[str] = "placed"
    override_negative_stock: Optional[bool] = False


class OrderUpdate(BaseModel):
    payment_status: Optional[str] = None
    settlement_date: Optional[str] = None
    settlement_reference: Optional[str] = None
    net_payout: Optional[float] = None
    order_status: Optional[str] = None
    return_reason: Optional[str] = None


class ImportCommitRow(BaseModel):
    platform_order_id: str
    order_date: str
    customer_name_masked: Optional[str] = ""
    inventory_item_id: str
    quantity: float
    sold_price: float
    shipping_cost: Optional[float] = 0


class ImportCommitRequest(BaseModel):
    platform_id: str
    rows: List[ImportCommitRow]


# ═══════════ Helpers ═══════════

def _clean(d: Dict[str, Any]) -> Dict[str, Any]:
    d = dict(d)
    d["id"] = str(d.pop("_id"))
    return d


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _price_line(line: Dict[str, Any], commission_pct: float) -> Dict[str, Any]:
    qty = float(line.get("quantity") or 0)
    price = float(line.get("sold_price") or 0)
    gross = qty * price
    commission = round(gross * commission_pct / 100, 2)
    line["commission_amount"] = commission
    line["net_amount"] = round(gross - commission, 2)
    return line


def _check_order_lines(lines) -> None:
    """An order line needs a quantity above 0 and a price that isn't negative (a negative quantity would add stock)."""
    if not lines:
        raise HTTPException(status_code=400, detail="Add at least one item to the order")
    for l in lines:
        q, p = float(l.get("quantity") or 0), float(l.get("sold_price") or 0)
        if not (math.isfinite(q) and math.isfinite(p)) or q <= 0 or p < 0 or q > 1e6 or p > 1e9:
            raise HTTPException(status_code=400, detail="Each item needs a quantity above 0 and a price that isn't negative")


async def _decrement_stock(db, lines, order_id, override, user=None):
    """All-or-nothing: every line is checked (one item on two lines counts once, in total) before any stock moves,
    so a refused order never leaves earlier lines' stock taken. Each line keeps the item's cost and GST of the day."""
    need, items = await stock.needed(db, lines, bool(override))
    await stock.take(db, need, bool(override), items)
    for ln in lines:
        it = items.get(str(ln.get("inventory_item_id"))) or {}
        ln["cost_price"], ln["gst_percentage"], ln["name"] = it.get("unit_price") or 0, it.get("gst_percentage"), it.get("name")
    await stock.log(db, [{"item": ln.get("inventory_item_id"), "qty": -float(ln.get("quantity") or 0), "kind": "ecommerce_sale_out", "ref_type": "ecommerce_order", "ref_id": order_id,
                          "note": f"Online order: {ln.get('name')}"} for ln in lines], user)


async def _restore_stock(db, lines, order_id, user=None):
    back: Dict[str, float] = {}
    for ln in lines:
        if ln.get("inventory_item_id"):
            back[str(ln["inventory_item_id"])] = back.get(str(ln["inventory_item_id"]), 0.0) + float(ln.get("quantity") or 0)
    await stock.put(db, back)
    await stock.log(db, [{"item": k, "qty": q, "kind": "ecommerce_return_in", "ref_type": "ecommerce_order", "ref_id": order_id, "note": "Online order returned or cancelled"} for k, q in back.items()], user)


# Common Amazon / Flipkart order-report column name variants we try to map.
COLUMN_ALIASES = {
    "platform_order_id": ["order id", "order-id", "amazon-order-id", "order_id", "orderid"],
    "order_date": ["order date", "purchase-date", "order_date", "ordered on", "date"],
    "sku": ["sku", "seller-sku", "sku code"],
    "quantity": ["quantity", "qty", "quantity-purchased", "units"],
    "sold_price": ["unit price", "unit-price", "selling price", "selling price per item", "price"],
    "line_total": ["item-price", "item price", "total price", "invoice amount"],       # for the whole quantity on the row
    "status": ["order-status", "order status", "item-status", "status", "order state"],
    "shipping_cost": ["shipping price", "shipping-price", "shipping cost"],
    "customer": ["buyer name", "customer name", "ship-to-name"],
}


def _number(v: Any) -> Optional[float]:
    """1,250.00 or ₹1,250 as a number; None when the cell is empty or isn't one."""
    t = re.sub(r"[₹,\s]|rs\.?|inr", "", str(v if v is not None else "").lower())
    try:
        n = float(t)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def _order_day(v: Any) -> str:
    """The day in the reports of the usual marketplaces: 2026-12-05T10:11:12+00:00, 05-12-2026, 05/12/2026, 5 Dec 2026, Dec 5, 2026."""
    t = str(v or "").strip()
    if not t:
        return ""
    if to_day(t) and re.match(r"^\d{4}-\d{2}-\d{2}", t):
        return ist_day(t)
    for part in (t, t.split("T")[0], " ".join(t.split()[:3]), t.split()[0]):
        for f in ("%d-%m-%Y", "%d/%m/%Y", "%d-%m-%y", "%d/%m/%y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y", "%d-%b-%y", "%Y/%m/%d"):
            try:
                return datetime.strptime(part, f).date().isoformat()
            except ValueError:
                pass
    return ""


def _map_csv_row(row: Dict[str, str]) -> Dict[str, Any]:
    lower = {str(k or "").strip().lower(): v for k, v in row.items()}
    out = {}
    for field, aliases in COLUMN_ALIASES.items():
        for a in aliases:
            if a in lower:
                out[field] = lower[a]
                break
    return out


class ListingUpsert(BaseModel):
    listed_price: Optional[float] = None
    platform_commission_pct: Optional[float] = None
    status: Optional[str] = None
    platform_sku: Optional[str] = None


class ProductPlatformLine(BaseModel):
    platform_id: str
    listed_price: float
    platform_commission_pct: Optional[float] = None
    status: str = "draft"
    platform_sku: Optional[str] = None


class ProductCreate(BaseModel):
    inventory_item_id: str
    platforms: List[ProductPlatformLine]


_STATUS_RANK = {"live": 5, "paused": 4, "out_of_stock": 3, "draft": 2, "delisted": 1}
COMMISSION_REQUIRED_MSG = "A commission % must be set on this listing before it can go live. Platform's rate is a reference only."


async def migrate_ecommerce_v2(db) -> Dict[str, Any]:
    """Iter 49: collapse listings into a Products view keyed by (platform, inventory item).
    Idempotent — fills missing SKUs, collapses duplicate (platform, item) pairs (best status wins,
    losers become `delisted` + `superseded_by`), records a schema marker. Nothing is deleted."""
    meta = await db.ecommerce_meta.find_one({"key": "schema_version"})
    if meta and meta.get("value", 0) >= 2:
        return {"already_migrated": True, **(meta.get("stats") or {})}
    items = {str(i["_id"]): i for i in await db.inventory_items.find({}, {"sku_code": 1, "name": 1}).to_list(10000)}
    listings = await db.ecommerce_listings.find({}).to_list(20000)
    now = _now()
    sku_filled = 0
    for l in listings:
        if not l.get("platform_sku"):
            item = items.get(l.get("inventory_item_id"), {})
            sku = item.get("sku_code") or item.get("name") or str(l["_id"])
            await db.ecommerce_listings.update_one({"_id": l["_id"]}, {"$set": {"platform_sku": sku, "updated_at": now}})
            l["platform_sku"] = sku
            sku_filled += 1
    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    for l in listings:
        groups.setdefault((l.get("platform_id"), l.get("inventory_item_id")), []).append(l)
    superseded = 0
    for _, group in groups.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda x: (_STATUS_RANK.get(x.get("status"), 0), x.get("updated_at") or ""), reverse=True)
        winner = group[0]
        for loser in group[1:]:
            if loser.get("superseded_by"):
                continue
            await db.ecommerce_listings.update_one(
                {"_id": loser["_id"]},
                {"$set": {"status": "delisted", "superseded_by": str(winner["_id"]), "updated_at": now}},
            )
            superseded += 1
    stats = {"listings_seen": len(listings), "sku_filled": sku_filled, "superseded": superseded, "migrated_at": now}
    await db.ecommerce_meta.update_one({"key": "schema_version"}, {"$set": {"value": 2, "stats": stats}}, upsert=True)
    return {"already_migrated": False, **stats}


def create_router(db, get_current_user, require_role, create_audit_log):
    router = APIRouter()

    def _keep(cell: Dict[str, Any], item: Dict[str, Any], platform_fee: Optional[float]) -> Optional[float]:
        """What is left of one sale: the price (GST is in it) less GST, the platform's fee and the item's cost. None without a cost."""
        price, cost, gst = float(cell.get("listed_price") or 0), float(item.get("unit_price") or 0), item.get("gst_percentage")
        fee = cell.get("platform_commission_pct") if cell.get("platform_commission_pct") is not None else platform_fee
        return round(price / (1 + float(gst) / 100) - price * float(fee or 0) / 100 - cost, 2) if price and cost and gst is not None else None

    # ── Products view (Iter 49) — one row per inventory item, platform listings inline ──
    def _listing_cell(l: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": str(l["_id"]), "listed_price": l.get("listed_price"), "platform_commission_pct": l.get("platform_commission_pct"),
            "status": l.get("status"), "platform_sku": l.get("platform_sku"), "updated_at": l.get("updated_at"),
        }

    @router.get("/ecommerce/products")
    async def list_products(request: Request, search: Optional[str] = None, platform_id: Optional[str] = None,
                            status: Optional[str] = None, include_delisted: bool = True):
        await get_current_user(request)
        platforms = [_clean(p) for p in await db.ecommerce_platforms.find({"active": {"$ne": False}}).sort("name", 1).to_list(200)]
        lq: Dict[str, Any] = {"superseded_by": {"$exists": False}}
        if not include_delisted:
            lq["status"] = {"$ne": "delisted"}
        listings = await db.ecommerce_listings.find(lq).to_list(20000)
        by_item: Dict[str, Dict[str, Any]] = {}
        for l in listings:
            by_item.setdefault(l.get("inventory_item_id"), {})[l.get("platform_id")] = _listing_cell(l)
        if not by_item:
            return {"platforms": platforms, "rows": []}
        fees = {p["id"]: p.get("commission_pct") for p in platforms}
        oids = [ObjectId(i) for i in by_item if ObjectId.is_valid(i)]
        items = {str(i["_id"]): i for i in await db.inventory_items.find({"_id": {"$in": oids}}).to_list(20000)}
        rows = []
        for item_id, cells in by_item.items():
            item = items.get(item_id)
            if not item:
                continue
            if search and search.lower() not in f"{item.get('name', '')} {item.get('sku_code', '')}".lower():
                continue
            if platform_id and platform_id not in cells:
                continue
            if status and not any(c.get("status") == status for c in cells.values()):
                continue
            rows.append({
                "inventory_item_id": item_id, "item_name": item.get("name"), "sku_code": item.get("sku_code"),
                "category": item.get("category"), "stock_available": item.get("quantity", 0),
                # the stock item's own cost (two fields that no item has were read here, so the cost was always blank)
                "cost_price": item.get("unit_price") or None, "gst_percentage": item.get("gst_percentage"), "sell_price": sell_price(item),
                "listings": {k: {**c, "keep": _keep(c, item, fees.get(k))} for k, c in cells.items()},
            })
        rows.sort(key=lambda r: (r["item_name"] or "").lower())
        return {"platforms": platforms, "rows": rows}

    async def _upsert_listing(user, item_id: str, platform_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not ObjectId.is_valid(item_id) or not ObjectId.is_valid(platform_id):
            raise HTTPException(status_code=400, detail="Invalid item or platform id")
        item = await db.inventory_items.find_one({"_id": ObjectId(item_id)})
        if not item:
            raise HTTPException(status_code=400, detail="Inventory item not found")
        platform = await db.ecommerce_platforms.find_one({"_id": ObjectId(platform_id), "active": {"$ne": False}})
        if not platform:
            raise HTTPException(status_code=400, detail="Platform not found")
        existing = await db.ecommerce_listings.find_one(
            {"platform_id": platform_id, "inventory_item_id": item_id, "superseded_by": {"$exists": False}})
        update = {k: v for k, v in payload.items() if v is not None}
        target_status = update.get("status", (existing or {}).get("status", "draft"))
        commission = update.get("platform_commission_pct", (existing or {}).get("platform_commission_pct"))
        if target_status == "live" and commission is None:
            raise HTTPException(status_code=400, detail=COMMISSION_REQUIRED_MSG)
        now = _now()
        if existing:
            update["updated_at"] = now
            await db.ecommerce_listings.update_one({"_id": existing["_id"]}, {"$set": update})
            await create_audit_log(user["id"], user["name"], "update", "ecommerce_listing", str(existing["_id"]), _clean(existing), update)
            return _listing_cell(await db.ecommerce_listings.find_one({"_id": existing["_id"]}))
        if update.get("listed_price") is None:
            raise HTTPException(status_code=400, detail="Listed price is required for a new listing")
        doc = {
            "platform_id": platform_id, "inventory_item_id": item_id,
            "platform_sku": update.get("platform_sku") or item.get("sku_code") or item.get("name"),
            "platform_listing_id": "", "listing_title": item.get("name", ""), "listing_url": "",
            "listed_price": float(update["listed_price"]), "platform_commission_pct": commission,
            "status": target_status, "category_on_platform": item.get("category", ""), "images": [],
            "created_at": now, "updated_at": now, "last_synced_at": None,
        }
        result = await db.ecommerce_listings.insert_one(doc)
        await create_audit_log(user["id"], user["name"], "create", "ecommerce_listing", str(result.inserted_id), None,
                                {"sku": doc["platform_sku"], "platform": platform.get("name")})
        return _listing_cell({**doc, "_id": result.inserted_id})

    @router.post("/ecommerce/products")
    async def create_product(payload: ProductCreate, request: Request):
        user = await require_role("admin", "manager")(request)
        if not payload.platforms:
            raise HTTPException(status_code=400, detail="Pick at least one platform")
        cells = {}
        for line in payload.platforms:
            cells[line.platform_id] = await _upsert_listing(user, payload.inventory_item_id, line.platform_id, line.dict(exclude={"platform_id"}))
        return {"inventory_item_id": payload.inventory_item_id, "listings": cells}

    @router.put("/ecommerce/products/{item_id}/platforms/{platform_id}")
    async def upsert_product_listing(item_id: str, platform_id: str, payload: ListingUpsert, request: Request):
        user = await require_role("admin", "manager")(request)
        return await _upsert_listing(user, item_id, platform_id, payload.dict(exclude_unset=True))

    @router.delete("/ecommerce/products/{item_id}")
    async def delist_product(item_id: str, request: Request):
        user = await require_role("admin", "manager")(request)
        res = await db.ecommerce_listings.update_many(
            {"inventory_item_id": item_id, "status": {"$ne": "delisted"}}, {"$set": {"status": "delisted", "updated_at": _now()}})
        await create_audit_log(user["id"], user["name"], "delete", "ecommerce_product", item_id, None, {"delisted": res.modified_count})
        return {"delisted": res.modified_count}

    @router.get("/ecommerce/migration-status")
    async def migration_status(request: Request):
        await get_current_user(request)
        meta = await db.ecommerce_meta.find_one({"key": "schema_version"}, {"_id": 0})
        return meta or {"key": "schema_version", "value": 1}

    # ── Platforms ──
    @router.get("/ecommerce/platforms")
    async def list_platforms(request: Request):
        await get_current_user(request)
        docs = await db.ecommerce_platforms.find({"active": {"$ne": False}}).sort("name", 1).to_list(200)
        return [_clean(d) for d in docs]

    async def _check_platform(doc: Dict[str, Any], own_id: Optional[str] = None) -> None:
        name = str(doc.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Enter the platform's name")
        if not 0 <= float(doc.get("commission_pct") or 0) <= 100:
            raise HTTPException(status_code=400, detail="The fee must be a % from 0 to 100")
        same = await db.ecommerce_platforms.find_one({"name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}, "active": {"$ne": False}, **({"_id": {"$ne": ObjectId(own_id)}} if own_id else {})}, {"_id": 1})
        if same and doc.get("active") is not False:
            raise HTTPException(status_code=400, detail=f"{name} is on the list already")

    @router.post("/ecommerce/platforms")
    async def create_platform(payload: PlatformCreate, request: Request):
        user = await require_role("admin", "manager")(request)
        doc = payload.dict()
        await _check_platform(doc)
        doc["active"] = True
        doc["onboarded_date"] = doc.get("onboarded_date") or _now()[:10]
        doc["created_at"] = _now()
        result = await db.ecommerce_platforms.insert_one(doc)
        await create_audit_log(user["id"], user["name"], "create", "ecommerce_platform", str(result.inserted_id), None, {"name": doc["name"]})
        return _clean({**doc, "_id": result.inserted_id})

    @router.put("/ecommerce/platforms/{platform_id}")
    async def update_platform(platform_id: str, payload: PlatformUpdate, request: Request):
        user = await require_role("admin", "manager")(request)
        key = oid(platform_id, "Platform")
        existing = await db.ecommerce_platforms.find_one({"_id": key})
        if not existing:
            raise HTTPException(status_code=404, detail="Platform not found")
        update = {k: v for k, v in payload.dict(exclude_unset=True).items() if v is not None}
        await _check_platform({**existing, **update}, platform_id)
        update["updated_at"] = _now()
        await db.ecommerce_platforms.update_one({"_id": key}, {"$set": update})
        await create_audit_log(user["id"], user["name"], "update", "ecommerce_platform", platform_id, _clean(existing), update)
        return _clean(await db.ecommerce_platforms.find_one({"_id": key}))

    @router.delete("/ecommerce/platforms/{platform_id}")
    async def delete_platform(platform_id: str, request: Request):
        user = await require_role("admin")(request)
        key = oid(platform_id, "Platform")
        await db.ecommerce_platforms.update_one({"_id": key}, {"$set": {"active": False}})
        await create_audit_log(user["id"], user["name"], "delete", "ecommerce_platform", platform_id)
        return {"message": "Platform archived"}

    # ── Listings ──
    @router.get("/ecommerce/listings")
    async def list_listings(request: Request, platform_id: Optional[str] = None, status: Optional[str] = None, search: Optional[str] = None):
        await get_current_user(request)
        q: Dict[str, Any] = {}
        if platform_id: q["platform_id"] = platform_id
        if status: q["status"] = status
        if search:
            q["$or"] = [{"listing_title": {"$regex": re.escape(search), "$options": "i"}}, {"platform_sku": {"$regex": re.escape(search), "$options": "i"}}]
        docs = await db.ecommerce_listings.find(q).sort("updated_at", -1).to_list(5000)
        platforms = {str(p["_id"]): p["name"] for p in await db.ecommerce_platforms.find({}).to_list(200)}
        items = {str(i["_id"]): i for i in await db.inventory_items.find({}).to_list(5000)}
        out = []
        for d in docs:
            row = _clean(d)
            row["platform_name"] = platforms.get(d.get("platform_id"), "—")
            item = items.get(d.get("inventory_item_id"), {})
            row["item_name"] = item.get("name", "—")
            row["stock_available"] = item.get("quantity", 0)
            out.append(row)
        return out

    @router.post("/ecommerce/listings")
    async def create_listing(payload: ListingCreate, request: Request):
        user = await require_role("admin", "manager")(request)
        item = await db.inventory_items.find_one({"_id": oid(payload.inventory_item_id, "Item")})
        if not item:
            raise HTTPException(status_code=400, detail="Inventory item not found")
        # Iter 47 — every listing must carry its OWN commission rate before it can go live.
        # Platform's rate is reference-only, never auto-copied.
        if payload.status == "live" and payload.platform_commission_pct is None:
            raise HTTPException(
                status_code=400,
                detail="A commission % must be set on this listing before it can go live. Platform's rate is a reference only.",
            )
        doc = payload.dict()
        now = _now()
        doc["created_at"] = now; doc["updated_at"] = now; doc["last_synced_at"] = None
        result = await db.ecommerce_listings.insert_one(doc)
        # Iter 49 invariant: one active listing per (platform, item). Legacy callers that post a second
        # one supersede the earlier listing (kept in history as delisted) — same rule the migration applied.
        await db.ecommerce_listings.update_many(
            {"platform_id": doc["platform_id"], "inventory_item_id": doc["inventory_item_id"],
             "_id": {"$ne": result.inserted_id}, "superseded_by": {"$exists": False}},
            {"$set": {"status": "delisted", "superseded_by": str(result.inserted_id), "updated_at": now}},
        )
        await create_audit_log(user["id"], user["name"], "create", "ecommerce_listing", str(result.inserted_id), None, {"sku": doc["platform_sku"]})
        return _clean({**doc, "_id": result.inserted_id})

    @router.put("/ecommerce/listings/{listing_id}")
    async def update_listing(listing_id: str, payload: ListingUpdate, request: Request):
        user = await require_role("admin", "manager")(request)
        key = oid(listing_id, "Listing")
        existing = await db.ecommerce_listings.find_one({"_id": key})
        if not existing:
            raise HTTPException(status_code=404, detail="Listing not found")
        update = {k: v for k, v in payload.dict(exclude_unset=True).items() if v is not None}
        # Guard: moving a listing to 'live' requires its own commission
        target_status = update.get("status", existing.get("status"))
        effective_commission = update.get("platform_commission_pct", existing.get("platform_commission_pct"))
        if target_status == "live" and effective_commission is None:
            raise HTTPException(
                status_code=400,
                detail="A commission % must be set on this listing before it can go live. Platform's rate is a reference only.",
            )
        update["updated_at"] = _now()
        await db.ecommerce_listings.update_one({"_id": key}, {"$set": update})
        await create_audit_log(user["id"], user["name"], "update", "ecommerce_listing", listing_id, _clean(existing), update)
        return _clean(await db.ecommerce_listings.find_one({"_id": key}))

    @router.post("/ecommerce/listings/bulk-status")
    async def bulk_update_status(payload: BulkStatusUpdate, request: Request):
        user = await require_role("admin", "manager")(request)
        oids = [ObjectId(i) for i in payload.listing_ids if ObjectId.is_valid(i)]
        # Iter 47: same rule as single-listing update — a listing must carry its own commission
        # before going live. Bulk moves that would flip a null-commission listing to 'live' are rejected.
        if payload.status == "live":
            offenders = await db.ecommerce_listings.find(
                {"_id": {"$in": oids}, "platform_commission_pct": None}
            ).to_list(500)
            if offenders:
                skus = [o.get("platform_sku") or str(o["_id"]) for o in offenders]
                raise HTTPException(
                    status_code=400,
                    detail=f"These listings have no commission % set and cannot go live: {', '.join(skus)}. Set each listing's commission first.",
                )
        res = await db.ecommerce_listings.update_many({"_id": {"$in": oids}}, {"$set": {"status": payload.status, "updated_at": _now()}})
        await create_audit_log(user["id"], user["name"], "update", "ecommerce_listing_bulk", ",".join(payload.listing_ids), None, {"status": payload.status})
        return {"updated": res.modified_count}

    @router.delete("/ecommerce/listings/{listing_id}")
    async def delete_listing(listing_id: str, request: Request):
        user = await require_role("admin", "manager")(request)
        await db.ecommerce_listings.update_one({"_id": oid(listing_id, "Listing")}, {"$set": {"status": "delisted", "updated_at": _now()}})
        await create_audit_log(user["id"], user["name"], "delete", "ecommerce_listing", listing_id)
        return {"message": "Listing delisted"}

    # ── Orders ──
    async def _effective_commission_pct(platform: Dict[str, Any], listing: Optional[Dict[str, Any]]) -> float:
        if listing and listing.get("platform_commission_pct") is not None:
            return listing["platform_commission_pct"]
        return platform.get("commission_pct", 0) or 0

    @router.get("/ecommerce/orders")
    async def list_orders(request: Request, platform_id: Optional[str] = None, order_status: Optional[str] = None,
                           date_from: Optional[str] = None, date_to: Optional[str] = None):
        await get_current_user(request)
        q: Dict[str, Any] = {}
        if platform_id: q["platform_id"] = platform_id
        if order_status: q["order_status"] = order_status
        if date_from or date_to:
            q["order_date"] = {}
            if date_from: q["order_date"]["$gte"] = date_from
            if date_to: q["order_date"]["$lte"] = date_to
        docs = await db.ecommerce_orders.find(q).sort("order_date", -1).to_list(5000)
        platforms = {str(p["_id"]): p["name"] for p in await db.ecommerce_platforms.find({}).to_list(200)}
        out = []
        for d in docs:
            row = _clean(d)
            row["platform_name"] = platforms.get(d.get("platform_id"), "—")
            out.append(row)
        return out

    @router.post("/ecommerce/orders")
    async def create_order(payload: OrderCreate, request: Request):
        user = await require_role("admin", "manager")(request)
        platform = await db.ecommerce_platforms.find_one({"_id": oid(payload.platform_id, "Platform")})
        if not platform:
            raise HTTPException(status_code=400, detail="Platform not found")
        _check_order_lines([l.dict() for l in payload.lines])
        if not math.isfinite(payload.shipping_cost or 0) or (payload.shipping_cost or 0) < 0:
            raise HTTPException(status_code=400, detail="Shipping cost can't be negative")
        lines = []
        for l in payload.lines:
            # the listing's own fee counts even when the form didn't name the listing (the platform's usual fee was used then)
            q_listing = {"_id": ObjectId(l.listing_id)} if l.listing_id and ObjectId.is_valid(l.listing_id) else {"platform_id": payload.platform_id, "inventory_item_id": l.inventory_item_id, "superseded_by": {"$exists": False}}
            listing = await db.ecommerce_listings.find_one(q_listing)
            pct = await _effective_commission_pct(platform, listing)
            line = _price_line(l.dict(), pct)
            lines.append(line)

        doc = await _save_order(user, payload.platform_id, payload.platform_order_id, payload.order_date, payload.customer_name_masked, lines, payload.shipping_cost, payload.payment_status, payload.order_status,
                                payload.override_negative_stock)
        await create_audit_log(user["id"], user["name"], "create", "ecommerce_order", str(doc["_id"]), None,
                                {"platform_order_id": doc["platform_order_id"], "order_total": doc["order_total"]})
        return _clean(doc)

    async def _save_order(user, platform_id, number, day, customer, lines, shipping=0, paid=None, status=None, allow_short=False) -> Dict[str, Any]:
        """One marketplace order: its stock goes out and it is saved, or nothing happens."""
        number, day = str(number or "").strip(), ist_day(day)
        if not number:
            raise HTTPException(status_code=400, detail="Enter the platform's order number")
        if to_day(day) is None or day > today_ist().isoformat():
            raise HTTPException(status_code=400, detail="The order date must be a real day, not in the future")
        if status and status not in ORDER_STATUSES:
            raise HTTPException(status_code=400, detail="Unknown order status")
        async with not_twice(db, f"online:{platform_id}:{number}", "This order"):
            if await db.ecommerce_orders.find_one({"platform_id": platform_id, "platform_order_id": number}, {"_id": 1}):
                raise HTTPException(status_code=400, detail="This platform order id has already been recorded")
            order_id, live = ObjectId(), (status or "placed") not in ("returned", "cancelled", "refunded")
            if live:            # one entered as already returned never took anything off the shelf
                await _decrement_stock(db, lines, str(order_id), allow_short, user)
            total = round(sum(float(x["quantity"]) * float(x["sold_price"]) for x in lines), 2)
            fee = round(sum(x["commission_amount"] for x in lines), 2)
            doc = {"_id": order_id, "platform_id": platform_id, "platform_order_id": number, "order_date": day, "customer_name_masked": customer or "", "lines": lines, "order_total": total, "commission_total": fee,
                   "shipping_cost": shipping or 0, "net_payout": round(total - fee - (shipping or 0), 2), "payment_status": paid or "pending", "settlement_date": day if paid == "settled" else None, "settlement_reference": None,
                   "order_status": status or "placed", "return_reason": None, "created_by_name": user.get("name"), "created_at": _now()}
            await db.ecommerce_orders.insert_one(doc)
        return doc

    @router.put("/ecommerce/orders/{order_id}")
    async def update_order(order_id: str, payload: OrderUpdate, request: Request):
        user = await require_role("admin", "manager")(request)
        key = oid(order_id, "Order")
        existing = await db.ecommerce_orders.find_one({"_id": key})
        if not existing:
            raise HTTPException(status_code=404, detail="Order not found")
        update = {k: v for k, v in payload.dict(exclude_unset=True).items() if v is not None}
        was_active = existing.get("order_status") not in ("returned", "cancelled", "refunded")
        now_inactive = update.get("order_status") in ("returned", "cancelled", "refunded")
        if not was_active and "order_status" in update and not now_inactive:
            # reopening would leave the stock that came back on the shelf; returning it again would add it twice
            raise HTTPException(status_code=400, detail=f"This order is {existing.get('order_status')}, its stock is back on the shelf. Record a new order instead of reopening it.")
        if update.get("order_status") and update["order_status"] not in ORDER_STATUSES:
            raise HTTPException(status_code=400, detail="Unknown order status")
        if update.get("settlement_date") and (to_day(update["settlement_date"]) is None or update["settlement_date"] > today_ist().isoformat()):
            raise HTTPException(status_code=400, detail="Enter the day the money came, not a later one")
        if update.get("net_payout") is not None and not math.isfinite(update["net_payout"]):
            raise HTTPException(status_code=400, detail="Enter the amount that came")
        if update.get("payment_status") == "settled" and not update.get("settlement_date") and not existing.get("settlement_date"):
            update["settlement_date"] = today_ist().isoformat()
        update["updated_at"] = _now()
        r = await db.ecommerce_orders.update_one({"_id": key, "order_status": existing.get("order_status")}, {"$set": update})
        if r.matched_count == 0:
            raise HTTPException(status_code=409, detail="Someone else just changed this order. Reload it")
        if was_active and now_inactive:         # after the status is ours, so two clicks put the goods back once
            await _restore_stock(db, existing.get("lines", []), order_id, user)
        await create_audit_log(user["id"], user["name"], "update", "ecommerce_order", order_id, _clean(existing), update)
        return _clean(await db.ecommerce_orders.find_one({"_id": key}))

    @router.delete("/ecommerce/orders/{order_id}")
    async def delete_order(order_id: str, request: Request):
        user = await require_role("admin")(request)
        key = oid(order_id, "Order")
        existing = await db.ecommerce_orders.find_one({"_id": key})
        if not existing:
            raise HTTPException(status_code=404, detail="Order not found")
        gone = await db.ecommerce_orders.delete_one({"_id": key})
        if gone.deleted_count and existing.get("order_status") not in ("returned", "cancelled", "refunded"):
            await _restore_stock(db, existing.get("lines", []), order_id, user)
        await create_audit_log(user["id"], user["name"], "delete", "ecommerce_order", order_id, _clean(existing), None)
        return {"message": "Order deleted and stock restored if it was still active"}

    # ── Reconciliation ──
    @router.get("/ecommerce/reconciliation")
    async def reconciliation(request: Request, platform_id: Optional[str] = None):
        await get_current_user(request)
        q: Dict[str, Any] = {}
        if platform_id: q["platform_id"] = platform_id
        docs = await db.ecommerce_orders.find(q).sort("order_date", -1).to_list(5000)
        platforms = {str(p["_id"]): p["name"] for p in await db.ecommerce_platforms.find({}).to_list(200)}
        rows = []
        for d in docs:
            if d.get("order_status") in ("cancelled", "returned", "refunded") and d.get("payment_status") != "settled":
                continue          # nothing will be paid for it (it stood among the money to come)
            expected = round((d.get("order_total", 0) or 0) - (d.get("commission_total", 0) or 0) - (d.get("shipping_cost", 0) or 0), 2)
            actual = d.get("net_payout")
            mismatch = d.get("payment_status") == "settled" and actual is not None and abs(actual - expected) > 1
            rows.append({
                "id": str(d["_id"]), "platform_name": platforms.get(d.get("platform_id"), "—"),
                "platform_order_id": d.get("platform_order_id"), "order_date": d.get("order_date"),
                "expected_payout": expected, "actual_payout": actual, "payment_status": d.get("payment_status"),
                "mismatch": mismatch, "difference": round((actual or 0) - expected, 2) if actual is not None else None,
            })
        return {"rows": rows, "mismatch_count": sum(1 for r in rows if r["mismatch"]), "to_come": round(sum(r["expected_payout"] for r in rows if r["payment_status"] != "settled"), 2)}

    # ── CSV import (preview-before-commit, matches the inventory import pattern) ──
    @router.post("/ecommerce/orders/import-preview")
    async def import_preview(request: Request, platform_id: str, file: UploadFile = File(...)):
        """Reads an order report. Rows with the same order number are one order with several items; `problem` says why a row can't come in."""
        await require_role("admin", "manager")(request)
        text = (await file.read()).decode("utf-8-sig", errors="ignore")
        first = text.split("\n", 1)[0]
        reader = csv.DictReader(io.StringIO(text), delimiter=max(",\t;", key=first.count))          # Amazon's report is tab-separated
        items = await db.inventory_items.find({}, {"name": 1, "sku_code": 1, "quantity": 1}).to_list(None)
        by_id, by_sku = {str(i["_id"]): i for i in items}, {str(i["sku_code"]).strip().upper(): i for i in items if i.get("sku_code")}
        listed = {str(l["platform_sku"]).strip().upper(): l async for l in db.ecommerce_listings.find({"platform_id": platform_id}) if l.get("platform_sku")}
        known = {o["platform_order_id"] async for o in db.ecommerce_orders.find({"platform_id": platform_id}, {"platform_order_id": 1})}
        rows = []
        for raw in reader:
            m = _map_csv_row(raw)
            if not any(str(v or "").strip() for v in raw.values() if not isinstance(v, list)):
                continue
            number, sku, day = str(m.get("platform_order_id") or "").strip(), str(m.get("sku") or "").strip().upper(), _order_day(m.get("order_date"))
            item = by_id.get(str((listed.get(sku) or {}).get("inventory_item_id"))) or by_sku.get(sku)
            qty = _number(m.get("quantity")) if str(m.get("quantity") or "").strip() else 1.0
            each, whole = _number(m.get("sold_price")), _number(m.get("line_total"))
            price = each if each is not None else round(whole / qty, 2) if whole is not None and qty else None
            dead = "cancel" in str(m.get("status") or "").lower()
            problem = ("Already recorded" if number in known else "Cancelled on the platform" if dead or qty == 0 else "No order number" if not number else "The date can't be read" if not day else
                       "The quantity can't be read" if not qty or qty < 0 else "No price" if price is None or price < 0 else "No item with this SKU" if not item else None)
            rows.append({"platform_order_id": number, "order_date": day, "customer_name_masked": m.get("customer") or "", "sku": sku, "inventory_item_id": str(item["_id"]) if item else None, "item_name": item.get("name") if item else None,
                         "quantity": qty or 0, "sold_price": price or 0, "shipping_cost": _number(m.get("shipping_cost")) or 0, "matched": problem is None, "problem": problem})
        orders = {r["platform_order_id"] for r in rows if r["matched"]}
        return {"platform_id": platform_id, "rows": rows, "matched_count": sum(1 for r in rows if r["matched"]), "total_count": len(rows), "order_count": len(orders)}

    @router.post("/ecommerce/orders/import-commit")
    async def import_commit(payload: ImportCommitRequest, request: Request):
        """Saves the matched rows, one order per order number with all its items. An order that can't be saved is reported with its
        reason and the others still come in."""
        user = await require_role("admin", "manager")(request)
        platform = await db.ecommerce_platforms.find_one({"_id": ObjectId(payload.platform_id)}) if ObjectId.is_valid(payload.platform_id) else None
        if not platform:
            raise HTTPException(status_code=400, detail="Platform not found")
        _check_order_lines([{"quantity": r.quantity, "sold_price": r.sold_price} for r in payload.rows] or [{"quantity": 1, "sold_price": 0}])
        orders: Dict[str, List[ImportCommitRow]] = {}
        for row in payload.rows:
            orders.setdefault(row.platform_order_id.strip(), []).append(row)
        known = {o["platform_order_id"] async for o in db.ecommerce_orders.find({"platform_id": payload.platform_id, "platform_order_id": {"$in": list(orders)}}, {"platform_order_id": 1})}
        created, skipped, failed = [], [n for n in orders if n in known], []
        for number, rows in orders.items():
            if number in known:
                continue
            lines = []
            for r in rows:
                listing = await db.ecommerce_listings.find_one({"platform_id": payload.platform_id, "inventory_item_id": r.inventory_item_id, "superseded_by": {"$exists": False}})
                lines.append(_price_line({"listing_id": str(listing["_id"]) if listing else None, "inventory_item_id": r.inventory_item_id, "quantity": r.quantity, "sold_price": r.sold_price},
                                         await _effective_commission_pct(platform, listing)))
            try:
                doc = await _save_order(user, payload.platform_id, number, rows[0].order_date, rows[0].customer_name_masked, lines, sum(r.shipping_cost or 0 for r in rows))
                created.append(str(doc["_id"]))
            except HTTPException as e:
                failed.append({"platform_order_id": number, "reason": e.detail})
        await create_audit_log(user["id"], user["name"], "create", "ecommerce_order_import", payload.platform_id, None,
                                {"created": len(created), "skipped": len(skipped), "failed": len(failed)})
        return {"created": len(created), "skipped_duplicates": skipped, "failed": failed}

    return router
