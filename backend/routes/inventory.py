"""Stock items, categories, import / export and low-stock alerts."""

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse

import stock
from business_numbers import ever_in_stock, is_low, is_stock_item, low_stock as low_stock_items, sell_price
from inventory_import import REQUIRED_CANONICAL, build_column_mapping, read_spreadsheet, validate_rows
from locations import location_allowed, location_scope_filter
from core import create_audit_log, db, get_current_user, require_role
from dates import now_iso
from guard import oid
from models import InventoryCategoryCreate, InventoryItemCreate, InventoryItemUpdate
from routes.files import _clean_photo_paths

router = APIRouter()


# ================== INVENTORY CATEGORIES ==================

@router.get("/inventory/categories")
async def get_inventory_categories(request: Request):
    await get_current_user(request)
    categories = await db.inventory_categories.find().to_list(100)
    return [
        {"id": str(c["_id"]), "name": c["name"], "slug": c["slug"], "description": c.get("description", "")}
        for c in categories
    ]


@router.post("/inventory/categories")
async def create_inventory_category(cat: InventoryCategoryCreate, request: Request):
    await require_role("admin", "manager")(request)
    existing = await db.inventory_categories.find_one({"slug": cat.slug})
    if existing:
        raise HTTPException(status_code=400, detail="Category slug already exists")
    result = await db.inventory_categories.insert_one({
        "name": cat.name, "slug": cat.slug, "description": cat.description or "",
        "created_at": datetime.now(timezone.utc).isoformat()
    })
    return {"id": str(result.inserted_id), "message": "Category created"}


@router.delete("/inventory/categories/{cat_id}")
async def delete_inventory_category(cat_id: str, request: Request):
    await require_role("admin")(request)
    cat = await db.inventory_categories.find_one({"_id": oid(cat_id, "Category")})
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
    items_count = await db.inventory_items.count_documents({"category": cat["slug"]})
    if items_count > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete category with {items_count} items")
    await db.inventory_categories.delete_one({"_id": ObjectId(cat_id)})
    return {"message": "Category deleted"}


# ================== INVENTORY MANAGEMENT ==================

def _item_out(item: Dict[str, Any], moved: set) -> Dict[str, Any]:
    """A stock item as every screen reads it. `low_stock_alert` follows the one rule in business_numbers."""
    return {
        "id": str(item["_id"]),
        "name": item.get("name") or "",
        "sku_code": item.get("sku_code"),
        "category": item.get("category") or "other",
        "is_service": not is_stock_item({**item, "active": True}),
        "location_id": item.get("location_id"),
        "addon_group": item.get("addon_group"),
        "specs": item.get("specs", {}),
        "zone": item.get("zone", ""),
        "aisle": item.get("aisle", ""),
        "shelf": item.get("shelf", ""),
        "rack": item.get("rack", ""),
        "bin_location": item.get("bin_location", ""),
        "quantity": item.get("quantity") or 0,
        "unit_price": item.get("unit_price") or 0,
        "sell_price": sell_price(item),
        "last_purchase_price": item.get("last_purchase_price"),
        "last_purchase_at": item.get("last_purchase_at"),
        "supplier": item.get("supplier"),
        "gst_percentage": item.get("gst_percentage"),
        "hsn_code": item.get("hsn_code"),
        "reorder_level": item.get("reorder_level") or 0,
        "image_url": item.get("image_url"),
        "photos": item.get("photos") or [],
        "margin_pct": item.get("margin_pct"),
        "brand_id": item.get("brand_id"),
        "active": item.get("active", True),
        "qc_checklist": item.get("qc_checklist", []),
        "procurement_date": item.get("procurement_date"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "source": item.get("source"),
        "low_stock_alert": is_low(item, moved),
    }


@router.get("/inventory/items")
async def get_inventory_items(
    request: Request, 
    category: Optional[str] = None,
    low_stock: bool = False,
    location_id: Optional[str] = None
):
    user = await get_current_user(request)
    query = {**({"category": category} if category else {}), **location_scope_filter(user, location_id)}
    items = await db.inventory_items.find(query).to_list(None)
    moved = await ever_in_stock(db)
    return [i for i in (_item_out(x, moved) for x in items) if i["low_stock_alert"] or not low_stock]


async def _item_for(user: Dict[str, Any], item_id: str) -> Dict[str, Any]:
    item = await db.inventory_items.find_one({"_id": oid(item_id, "Item")})
    if not item or not location_allowed(user, item.get("location_id")):
        raise HTTPException(status_code=404, detail="Item not found")
    return item


@router.get("/inventory/items/{item_id}")
async def get_inventory_item(item_id: str, request: Request):
    """The item and everything that changed its stock — sales, purchases, deliveries, returns and corrections in one list."""
    user = await get_current_user(request)
    item = await _item_for(user, item_id)
    return {**_item_out(item, await ever_in_stock(db)), "transactions": await stock.history(db, item, 200)}


async def _valid_brand_id(brand_id: Optional[str]) -> Optional[str]:
    """'' / None → no brand; otherwise the brand must exist."""
    if not brand_id:
        return None
    if not ObjectId.is_valid(brand_id) or not await db.brands.find_one({"_id": ObjectId(brand_id)}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="Brand not found")
    return brand_id


@router.post("/inventory/items")
async def create_inventory_item(item: InventoryItemCreate, request: Request):
    current_user = await require_role("admin", "manager")(request)
    
    if not item.name.strip() or not item.sku_code.strip():
        raise HTTPException(status_code=400, detail="Enter the item's name and code")
    if item.quantity < 0 or item.unit_price < 0:
        raise HTTPException(status_code=400, detail="The quantity and cost can't be below 0")
    if await db.inventory_items.find_one({"sku_code": item.sku_code}):
        raise HTTPException(status_code=400, detail="SKU code already exists")
    
    item_doc = {
        "name": item.name,
        "sku_code": item.sku_code,
        "category": item.category,
        "zone": item.zone or "",
        "aisle": item.aisle or "",
        "shelf": item.shelf or "",
        "rack": item.rack or "",
        "bin_location": item.bin_location or "",
        "quantity": item.quantity,
        "unit_price": item.unit_price,
        "supplier": item.supplier,
        "gst_percentage": item.gst_percentage,
        "hsn_code": item.hsn_code,
        "reorder_level": item.reorder_level,
        "image_url": item.image_url,
        "photos": _clean_photo_paths(item.photos),
        "margin_pct": item.margin_pct,
        "active": item.active,
        "qc_checklist": item.qc_checklist,
        "procurement_date": item.procurement_date,
        "location_id": item.location_id or None,
        "addon_group": item.addon_group,
        "specs": item.specs or {},
        "is_service": bool(item.is_service),
        "brand_id": await _valid_brand_id(item.brand_id),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    
    result = await db.inventory_items.insert_one(item_doc)
    
    await stock.log(db, [{"item": result.inserted_id, "qty": item.quantity, "kind": "opening", "note": "Item added"}], current_user)
    
    await create_audit_log(
        current_user["id"], current_user["name"], "create", "inventory_item",
        str(result.inserted_id), None, item_doc
    )
    
    return {"id": str(result.inserted_id), "message": "Item created successfully"}


@router.put("/inventory/items/{item_id}")
async def update_inventory_item(item_id: str, updates: InventoryItemUpdate, request: Request):
    """Change an item. The quantity is a correction of the count: only the difference from what the form showed (`quantity_was`)
    is applied, so a sale made while the form was open isn't undone."""
    return await change_item(await require_role("admin", "manager")(request), item_id, updates)


async def change_item(current_user: Dict[str, Any], item_id: str, updates: InventoryItemUpdate) -> Dict[str, Any]:
    item = await _item_for(current_user, item_id)
    given = updates.model_dump(exclude_unset=True)
    upd: Dict[str, Any] = {k: given[k] for k in ("name", "category", "zone", "aisle", "shelf", "rack", "bin_location", "image_url", "addon_group", "specs", "unit_price", "supplier",
                                                 "gst_percentage", "reorder_level", "margin_pct", "active", "qc_checklist", "procurement_date", "is_service") if given.get(k) is not None}
    if (upd.get("unit_price") or 0) < 0 or (upd.get("reorder_level") or 0) < 0:
        raise HTTPException(status_code=400, detail="The cost and the low-stock level can't be below 0")
    if given.get("photos") is not None:
        upd["photos"] = _clean_photo_paths(updates.photos)
    if given.get("location_id") is not None:
        upd["location_id"] = updates.location_id or None
    if given.get("hsn_code") is not None:
        upd["hsn_code"] = updates.hsn_code or None
    if given.get("brand_id") is not None:
        upd["brand_id"] = await _valid_brand_id(updates.brand_id)
    upd["updated_at"] = now_iso()

    diff = 0.0
    if updates.quantity is not None:
        diff = round(updates.quantity - float((updates.quantity_was if updates.quantity_was is not None else item.get("quantity")) or 0), 3)
        if updates.quantity < 0:
            raise HTTPException(status_code=400, detail="The quantity can't be below 0")
    await db.inventory_items.update_one({"_id": item["_id"]}, {"$set": upd, **({"$inc": {"quantity": diff}} if diff else {})})
    if diff:
        await stock.log(db, [{"item": item_id, "qty": diff, "kind": "adjustment", "note": (updates.quantity_reason or "").strip()[:200] or "Count corrected by hand"}], current_user)
    if "unit_price" in upd and upd["unit_price"] != item.get("unit_price") or "margin_pct" in upd and upd["margin_pct"] != item.get("margin_pct"):
        await db.price_history.insert_one({"cat": "pricelist", "product_id": item_id, "item_name": item.get("name"), "action": "item_edit",
                                           "before": {k: item.get(k) for k in ("unit_price", "margin_pct")}, "after": {k: upd.get(k, item.get(k)) for k in ("unit_price", "margin_pct")},
                                           "user_id": current_user["id"], "user_name": current_user["name"], "at": upd["updated_at"]})
    await create_audit_log(current_user["id"], current_user["name"], "update", "inventory_item", item_id, {k: item.get(k) for k in upd if k != "updated_at"} | {"quantity": item.get("quantity")},
                           {**upd, **({"quantity_change": diff} if diff else {})})
    updated = await db.inventory_items.find_one({"_id": item["_id"]})
    return {"message": "Item updated successfully", **_item_out(updated, await ever_in_stock(db))}


@router.delete("/inventory/items/{item_id}")
async def delete_inventory_item(item_id: str, request: Request):
    """Only for an item entered by mistake: one with stock, or one that kits, open quotations or orders use, is made inactive
    instead (its name and history stay where they are used)."""
    await remove_item(await require_role("admin")(request), item_id)
    return {"message": "Item deleted successfully"}


async def remove_item(current_user: Dict[str, Any], item_id: str) -> None:
    item = await _item_for(current_user, item_id)
    used = []
    if float(item.get("quantity") or 0) > 0:
        used.append(f"{item['quantity']:g} are in stock")
    for coll, q, what in ((db.material_kits, {"lines.inventory_item_id": item_id}, "a kit"), (db.material_quotes, {"lines.inventory_item_id": item_id, "status": {"$in": ["draft", "sent", "accepted"]}}, "an open quotation"),
                          (db.purchase_orders, {"items.inventory_item_id": item_id, "status": {"$in": ["pending", "approved", "arrived", "qc_done", "part_received"]}}, "an open purchase order"),
                          (db.sales, {"lines.inventory_item_id": item_id, "status": {"$nin": ["cancelled"]}}, "a sale")):
        if await coll.find_one(q, {"_id": 1}):
            used.append(f"it is in {what}")
    if used:
        raise HTTPException(status_code=400, detail=f"{item.get('name')} can't be deleted: {', and '.join(used)}. Switch it to inactive instead. It disappears from the pickers and its history stays.")
    await db.inventory_items.delete_one({"_id": item["_id"]})
    await create_audit_log(current_user["id"], current_user["name"], "delete", "inventory_item", item_id, {k: v for k, v in item.items() if k != "_id"}, None)


# ===================== INVENTORY: IMPORT / EXPORT =====================

INVENTORY_EXPORT_COLUMNS = [
    "name", "sku_code", "category", "quantity", "unit_price", "reorder_level",
    "supplier", "gst_percentage", "hsn_code", "margin_pct", "zone", "aisle", "shelf", "rack",
    "bin_location", "procurement_date", "active",
]


@router.get("/inventory/template")
async def inventory_import_template(request: Request):
    """Download a blank XLSX template with the required columns."""
    await require_role("admin", "manager")(request)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from io import BytesIO

    wb = Workbook(); ws = wb.active; ws.title = "Inventory Template"
    headers = INVENTORY_EXPORT_COLUMNS
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="10B981")
    bold_white = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = bold_white; cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.append([
        "Solar Panel 540W Mono", "SP-540-MONO", "Panels", 50, 11500, 5,
        "ABC Solar Co", 18.0, "85414011", 12.5, "A", "1", "S2", "R3", "B4",
        "2026-01-15", True
    ])
    ws.append([])
    ws.append(["NOTE:", "sku_code must be unique. quantity/unit_price/reorder_level/gst_percentage/margin_pct are numeric. active is TRUE/FALSE. procurement_date is YYYY-MM-DD."])
    for col in ws.columns:
        max_len = max((len(str(c.value)) for c in col if c.value), default=12)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 2, 12), 35)
    buf = BytesIO(); wb.save(buf); buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="inventory_import_template.xlsx"'})


async def _load_import_file(file: UploadFile, column_map_json: Optional[str]):
    """Shared by preview + commit. Returns either a 'needs_mapping' dict or (df, mapping, clean_rows, error_rows)."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file uploaded")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="This file could not be read. Save it as .xlsx or .csv and try again.")
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large (max 10MB)")
    if not file.filename.lower().endswith((".csv", ".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="This file could not be read. Save it as .xlsx or .csv and try again.")
    try:
        df, raw_columns = read_spreadsheet(raw, file.filename)
    except Exception:
        raise HTTPException(status_code=400, detail="This file could not be read. Save it as .xlsx or .csv and try again.")
    if df.empty:
        raise HTTPException(status_code=400, detail="File has no rows")

    overrides = json.loads(column_map_json) if column_map_json else None
    mapping = build_column_mapping(raw_columns, overrides)
    unmapped_required = [c for c in REQUIRED_CANONICAL if not mapping.get(c)]
    if unmapped_required:
        return {
            "status": "needs_mapping",
            "detected_columns": raw_columns,
            "column_mapping": mapping,
            "unmapped_required": unmapped_required,
            "sample_rows": df.head(5).fillna("").astype(str).to_dict(orient="records"),
            "total_rows": int(len(df)),
        }
    clean_rows, error_rows = validate_rows(df, mapping)
    return df, mapping, clean_rows, error_rows


@router.post("/inventory/import/preview")
async def inventory_import_preview(request: Request, file: UploadFile = File(...), column_map: Optional[str] = Form(None)):
    """Parse + validate only — never writes to the database. Shows the first 20 rows with a per-row status."""
    await require_role("admin", "manager")(request)
    result = await _load_import_file(file, column_map)
    if isinstance(result, dict):
        return result
    df, mapping, clean_rows, error_rows = result

    existing_skus = set()
    if clean_rows:
        docs = await db.inventory_items.find({"sku_code": {"$in": [r["sku_code"] for r in clean_rows]}}, {"sku_code": 1}).to_list(5000)
        existing_skus = {d["sku_code"] for d in docs}

    preview_rows = []
    for r in clean_rows[:20]:
        will_update = r["sku_code"] in existing_skus
        preview_rows.append({**r, "status": "will_update" if will_update else "will_create", "reason": None})
    for e in error_rows[:20 - len(preview_rows)] if len(preview_rows) < 20 else []:
        preview_rows.append({"row": e["row"], "status": "will_skip", "reason": e["error"]})

    will_create = sum(1 for r in clean_rows if r["sku_code"] not in existing_skus)
    will_update = sum(1 for r in clean_rows if r["sku_code"] in existing_skus)
    return {
        "status": "ready",
        "column_mapping": mapping,
        "total_rows": int(len(df)),
        "preview_rows": preview_rows,
        "summary": {"will_create": will_create, "will_update": will_update, "will_skip": len(error_rows)},
        "errors": error_rows,
    }


@router.post("/inventory/import")
async def inventory_import(request: Request, file: UploadFile = File(...),
                            dry_run: Optional[str] = Form(None), column_map: Optional[str] = Form(None)):
    """Bulk import inventory items from XLSX/CSV. Existing SKUs are updated; new SKUs are created."""
    current_user = await require_role("admin", "manager")(request)
    result = await _load_import_file(file, column_map)
    if isinstance(result, dict):
        return result
    df, mapping, clean_rows, error_rows = result
    is_dry_run = str(dry_run).strip().lower() in ("true", "1", "yes")

    created, updated = 0, 0
    now = now_iso()
    for r in clean_rows:
        sku = r["sku_code"]
        doc = {k: v for k, v in r.items() if k not in ("row", "given")}
        doc["updated_at"] = now
        if is_dry_run:
            existing = await db.inventory_items.find_one({"sku_code": sku}, {"_id": 1})
            updated += 1 if existing else 0
            created += 0 if existing else 1
            continue
        existing = await db.inventory_items.find_one({"sku_code": sku})
        if existing:
            if (r.get("unit_price") or 0) != (existing.get("unit_price") or 0):
                await db.price_history.insert_one({"cat": "pricelist", "product_id": str(existing["_id"]), "item_name": existing.get("name"), "action": "import",
                                                   "before": {"unit_price": existing.get("unit_price")}, "after": {"unit_price": r.get("unit_price")}, "user_id": current_user["id"], "user_name": current_user["name"], "at": now})
            await db.inventory_items.update_one({"_id": existing["_id"]}, {"$set": {k: v for k, v in doc.items() if k in r["given"] or k == "updated_at"}})
            await stock.log(db, [{"item": existing["_id"], "qty": round(float(doc.get("quantity") or 0) - float(existing.get("quantity") or 0), 3), "kind": "import", "note": f"From {file.filename}"}], current_user)
            updated += 1
        else:
            doc["created_at"] = now
            doc["qc_checklist"] = []
            res = await db.inventory_items.insert_one(doc)
            await stock.log(db, [{"item": res.inserted_id, "qty": doc["quantity"], "kind": "opening", "note": f"From {file.filename}"}], current_user)
            created += 1

    if not is_dry_run:
        await create_audit_log(current_user["id"], current_user["name"], "import", "inventory_item",
                               f"created={created} updated={updated} errors={len(error_rows)}")
    verb = "Would import" if is_dry_run else "Imported"
    return {"status": "done", "dry_run": is_dry_run, "created": created, "updated": updated, "errors": error_rows,
            "total_rows": int(len(df)),
            "message": f"{verb} {created} new and {'would update' if is_dry_run else 'updated'} {updated} existing item(s)"
                        + (f": {len(error_rows)} row(s) skipped" if error_rows else "")}


@router.get("/inventory/export")
async def inventory_export(request: Request, format: str = "xlsx"):
    """Export full inventory as XLSX or PDF."""
    user = await require_role("admin", "manager", "staff")(request)
    items = await db.inventory_items.find(location_scope_filter(user)).sort("name", 1).to_list(None)      # what this person sees on screen

    fmt = (format or "xlsx").lower()
    from io import BytesIO

    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        wb = Workbook(); ws = wb.active; ws.title = "Inventory"
        headers = INVENTORY_EXPORT_COLUMNS
        ws.append(headers)
        header_fill = PatternFill("solid", fgColor="10B981")
        bold_white = Font(bold=True, color="FFFFFF")
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = bold_white; cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for item in items:
            row_vals = []
            for c in headers:
                v = item.get(c, "")
                if isinstance(v, bool):
                    row_vals.append("TRUE" if v else "FALSE")
                else:
                    row_vals.append(v)
            ws.append(row_vals)
        for col in ws.columns:
            max_len = max((len(str(c.value)) for c in col if c.value is not None), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 2, 10), 35)
        buf = BytesIO(); wb.save(buf); buf.seek(0)
        return StreamingResponse(buf,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="inventory_{datetime.now(timezone.utc).date()}.xlsx"'})

    if fmt == "pdf":
        try:
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.lib import colors
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        except ImportError:
            raise HTTPException(status_code=500, detail="reportlab not installed on backend")

        buf = BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12, rightMargin=12, topMargin=14, bottomMargin=14)
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle('title', parent=styles['Heading1'], fontSize=14, textColor=colors.HexColor('#0F172A'))
        sub_style = ParagraphStyle('sub', parent=styles['Normal'], fontSize=8, textColor=colors.HexColor('#64748B'))
        story = [
            Paragraph("Sensoper - Inventory Export", title_style),
            Paragraph(f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} - {len(items)} items", sub_style),
            Spacer(1, 6),
        ]
        cols = ["SKU", "Name", "Category", "Qty", "Unit Price", "Reorder", "Supplier", "Zone", "Active"]
        data = [cols]
        for it in items:
            data.append([
                str(it.get("sku_code", ""))[:24],
                str(it.get("name", ""))[:38],
                str(it.get("category", ""))[:18],
                str(it.get("quantity", "")),
                f'Rs.{it.get("unit_price", 0):,.0f}',
                str(it.get("reorder_level", "")),
                str(it.get("supplier", ""))[:18],
                str(it.get("zone", ""))[:8],
                "Yes" if it.get("active") else "No",
            ])
        tbl = Table(data, repeatRows=1)
        tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#10B981')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 9),
            ('FONT', (0, 1), (-1, -1), 'Helvetica', 8),
            ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#CBD5E1')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
            ('ALIGN', (3, 1), (5, -1), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]))
        story.append(tbl)
        doc.build(story); buf.seek(0)
        return StreamingResponse(buf, media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="inventory_{datetime.now(timezone.utc).date()}.pdf"'})

    raise HTTPException(status_code=400, detail="format must be 'xlsx' or 'pdf'")


@router.get("/inventory/alerts")
async def get_inventory_alerts(request: Request, location_id: Optional[str] = None):
    """Get all low stock alerts"""
    user = await get_current_user(request)
    return [{"id": str(i["_id"]), "name": i.get("name"), "sku_code": i.get("sku_code"), "category": i.get("category"), "zone": i.get("zone", ""), "location_id": i.get("location_id"),
             "quantity": i.get("quantity") or 0, "reorder_level": i.get("reorder_level") or 0} for i in await low_stock_items(db, location_scope_filter(user, location_id))]
