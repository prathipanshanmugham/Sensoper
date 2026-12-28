"""
Product Catalogue (service rates + fuel model + addon groups) + Global Pricing Defaults
=========================================================================================
Iteration 45 correction: the earlier panel/inverter/battery/pump/structure product
collections were removed — they duplicated pricing data that already lives on
`inventory_items` (unit_price, margin_pct, gst_percentage, sku_code, hsn_code, category)
and risked the two drifting apart. Real catalogue data was migrated into inventory_items
(with a `specs` sub-object for the electrical fields the calculator needs) and the
Pricelist tab now reads/writes inventory_items directly — see migrate_catalogue_to_inventory.py.

What remains here has no inventory_items equivalent:
 * service_rates — labour/installation rates (not a physical stock item)
 * fuel_types — energy-conversion assumptions used by pump ROI/diesel-offset math
 * addon_groups — categorisation tags already linked from inventory_items.addon_group
 * pricing_config — global engineering constants (GST%, kit rounding, yield assumptions)

All routes are auth-guarded and admin-only for writes.
"""
from __future__ import annotations
from datetime import datetime, timezone, date
from typing import Dict, Optional
from fastapi import APIRouter, HTTPException, Request, UploadFile, File
from pydantic import BaseModel, ValidationError
from bson import ObjectId

from dates import today_ist
import io
import csv

router = APIRouter(prefix="/catalogue", tags=["catalogue"])

# ---------------------------------------------------------------------------
# COLLECTIONS
# ---------------------------------------------------------------------------
COLLECTIONS = {
    "service":   "service_rates",
    "fuel":      "fuel_types",
    "history":   "price_history",
    "addon_group": "addon_groups",
}
CATEGORIES = ["service"]


# ---------------------------------------------------------------------------
# PYDANTIC MODELS
# ---------------------------------------------------------------------------
class ServiceRate(BaseModel):
    name: str
    system_type_scope: str = "any"                    # any | on-grid | off-grid | hybrid | solar-pump
    unit: str = "per_kw"                              # per_kw | per_unit | per_km | flat
    rate: float
    margin_pct: Optional[float] = None                # Iter 52: own margin — no global default
    gst_pct: Optional[float] = None                   # Iter 52: own GST% — no global default
    description: str = ""
    active: bool = True
    effective_from: Optional[str] = None

class FuelType(BaseModel):
    name: str                                          # Diesel | Petrol | Kerosene | LPG | CNG | Biodiesel | Grid Electricity
    unit: str                                          # litre | kg | scm | kWh
    energy_content_kwh_per_unit: float                 # Higher heating value in kWh per unit
    genset_efficiency_pct: float = 30.0                # electrical output vs fuel energy (typical genset)
    default_price_per_unit: float = 0.0
    co2_kg_per_unit: float = 0.0
    active: bool = True
    source_note: str = ""
    last_reviewed_date: Optional[str] = None

class AddonGroup(BaseModel):
    name: str
    display_order: int = 100
    description: str = ""
    show_on_pdf: bool = True
    optional_priced_separately: bool = False           # if True, price excluded from grand total on PDF
    icon: Optional[str] = None
    active: bool = True


# ---------------------------------------------------------------------------
# HELPERS — attached lazily so this module doesn't hard-depend on server.py
# ---------------------------------------------------------------------------
_db = None
_get_user = None

def bind(db_handle, get_current_user_fn):
    """Wire the shared Mongo handle + auth dependency from server.py."""
    global _db, _get_user
    _db = db_handle
    _get_user = get_current_user_fn


async def _require_admin(request: Request):
    user = await _get_user(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    return user


async def _current_user(request: Request):
    return await _get_user(request)


def _clean_doc(d: dict) -> dict:
    """Convert Mongo doc to JSON-safe dict with id string."""
    if not d:
        return d
    d = {**d}
    if "_id" in d:
        d["id"] = str(d.pop("_id"))
    return d


def _pricing_config_defaults() -> dict:
    return {
        # Iter 52: NO blanket GST% / margin% — every priced line carries its own. One cash-rounding rule for totals.
        "rounding_step": 1,                 # 1 | 10 | 100
        "rounding_mode": "nearest",         # nearest | up | down
        "string_low_temp_default_c": -10.0,  # Change 5 — admin-configurable per DISCOM/pincode
        "credit_days": 30,                   # a customer's bill is due this many days after its date, unless another day was agreed
        "credit_interest_monthly_pct": 1.5,  # Iter 54 — implied carrying cost of overdue customer credit (reporting only)
    }


# ---------------------------------------------------------------------------
# GENERIC ROUTES  — /catalogue/products/{cat}
# ---------------------------------------------------------------------------
@router.get("/products/{cat}")
async def list_products(cat: str, request: Request, active_only: bool = False):
    await _current_user(request)
    if cat not in COLLECTIONS or cat == "history":
        raise HTTPException(400, "Unknown category")
    # a removed one is kept for old quotations, but it is off the list (it stayed there, marked "inactive")
    q = {"deleted_at": {"$exists": False}, **({"active": True} if active_only else {})}
    docs = await _db[COLLECTIONS[cat]].find(q).sort("name", 1).to_list(2000)
    return [_clean_doc(d) for d in docs]


SERVICE_UNITS = {"per_kw", "per_unit", "per_km", "flat"}
SERVICE_SCOPES = {"any", "on-grid", "off-grid", "hybrid", "solar-pump"}


def _checked(cat: str, payload: dict) -> dict:
    """The whole record, valid, or a 400 that says what is wrong. (A change was saved as it came: a rate could become a word.)"""
    try:
        doc = MODEL_MAP[cat](**{k: v for k, v in payload.items() if k in MODEL_MAP[cat].model_fields}).model_dump()
    except ValidationError as e:
        raise HTTPException(400, f"{str(e.errors()[0]['loc'][0]).replace('_', ' ')}: that isn't filled in properly")
    if not str(doc.get("name") or "").strip():
        raise HTTPException(400, "Enter a name")
    doc["name"] = doc["name"].strip()
    if cat == "service":
        margin, gst = doc.get("margin_pct"), doc.get("gst_pct")
        if doc["rate"] < 0:
            raise HTTPException(400, "The rate can't be below 0")
        if margin is not None and not -100 < margin <= 300:
            raise HTTPException(400, "The margin must be a % up to 300")
        if gst is not None and not 0 <= gst <= 40:
            raise HTTPException(400, "GST must be a % from 0 to 40")
        if doc["unit"] not in SERVICE_UNITS or doc["system_type_scope"] not in SERVICE_SCOPES:
            raise HTTPException(400, "Choose what the rate is for")
    return doc


MODEL_MAP: Dict[str, type[BaseModel]] = {
    "service": ServiceRate,
    "fuel": FuelType,
    "addon_group": AddonGroup,
}


async def _write_history(request: Request, cat: str, doc_id: str, before: Optional[dict], after: dict, action: str):
    user = await _current_user(request)
    await _db[COLLECTIONS["history"]].insert_one({
        "cat": cat,
        "product_id": doc_id,
        "action": action,
        "before": before,
        "after": after,
        "user_id": user.get("id"),
        "user_name": user.get("name", ""),
        "at": datetime.now(timezone.utc).isoformat(),
    })


@router.post("/products/{cat}")
async def create_product(cat: str, payload: dict, request: Request):
    await _require_admin(request)
    if cat not in MODEL_MAP:
        raise HTTPException(400, "Unknown category")
    doc = _checked(cat, payload)
    doc["created_at"] = datetime.now(timezone.utc).isoformat()
    if cat == "service" and not doc.get("effective_from"):
        doc["effective_from"] = today_ist().isoformat()

    # Fuel: auto-derive effective_kwh_per_unit + units_per_kwh
    if cat == "fuel":
        eff = doc.get("energy_content_kwh_per_unit", 0) * (doc.get("genset_efficiency_pct", 30) / 100.0)
        doc["effective_kwh_per_unit"] = round(eff, 4)
        doc["units_per_kwh"] = round(1 / eff, 4) if eff > 0 else None

    result = await _db[COLLECTIONS[cat]].insert_one(doc)
    doc["id"] = str(result.inserted_id)
    doc.pop("_id", None)
    await _write_history(request, cat, doc["id"], None, doc, "create")
    return doc


@router.put("/products/{cat}/{pid}")
async def update_product(cat: str, pid: str, payload: dict, request: Request):
    await _require_admin(request)
    if cat not in MODEL_MAP:
        raise HTTPException(400, "Unknown category")
    coll = _db[COLLECTIONS[cat]]
    try:
        oid = ObjectId(pid)
    except Exception:
        raise HTTPException(400, "Invalid id")
    before = await coll.find_one({"_id": oid})
    if not before:
        raise HTTPException(404, "Not found")
    # partial update — validate only supplied fields
    whole = _checked(cat, {**before, **payload})
    update = {k: whole[k] for k in payload if k in whole}
    update["updated_at"] = datetime.now(timezone.utc).isoformat()

    if cat == "fuel":
        e = update.get("energy_content_kwh_per_unit") or before.get("energy_content_kwh_per_unit", 0)
        g = update.get("genset_efficiency_pct") or before.get("genset_efficiency_pct", 30)
        eff = e * (g / 100.0)
        update["effective_kwh_per_unit"] = round(eff, 4)
        update["units_per_kwh"] = round(1 / eff, 4) if eff > 0 else None

    await coll.update_one({"_id": oid}, {"$set": update})
    after = await coll.find_one({"_id": oid})
    await _write_history(request, cat, pid, _clean_doc(before), _clean_doc(after), "update")
    return _clean_doc(after)


@router.delete("/products/{cat}/{pid}")
async def delete_product(cat: str, pid: str, request: Request):
    await _require_admin(request)
    if cat not in MODEL_MAP:
        raise HTTPException(400, "Unknown category")
    coll = _db[COLLECTIONS[cat]]
    try:
        oid = ObjectId(pid)
    except Exception:
        raise HTTPException(400, "Invalid id")
    before = await coll.find_one({"_id": oid})
    if not before:
        raise HTTPException(404, "Not found")
    # Soft-delete: set active=False so old quote snapshots still reference the row
    await coll.update_one({"_id": oid}, {"$set": {"active": False, "deleted_at": datetime.now(timezone.utc).isoformat()}})
    await _write_history(request, cat, pid, _clean_doc(before), {"active": False}, "delete")
    return {"message": "archived"}


# ---------------------------------------------------------------------------
# EXCEL / CSV IMPORT
# ---------------------------------------------------------------------------
@router.post("/products/{cat}/import")
async def import_csv(cat: str, request: Request, file: UploadFile = File(...)):
    await _require_admin(request)
    if cat not in MODEL_MAP:
        raise HTTPException(400, "Unknown category")
    content = (await file.read()).decode("utf-8", errors="ignore")
    reader = csv.DictReader(io.StringIO(content))
    inserted, skipped, errors = 0, 0, []
    coll = _db[COLLECTIONS[cat]]
    for i, row in enumerate(reader, 2):
        try:
            # coerce numeric fields
            clean = {}
            for k, v in row.items():
                if v is None or v == "":
                    continue
                k = k.strip().lower().replace(" ", "_")
                try:
                    clean[k] = float(v) if "." in v or v.replace("-", "").isdigit() else v.strip()
                except Exception:
                    clean[k] = v.strip()
            model = MODEL_MAP[cat](**clean)
            doc = model.model_dump()
            doc["created_at"] = datetime.now(timezone.utc).isoformat()
            if not doc.get("effective_from"):
                doc["effective_from"] = date.today().isoformat()
            if cat == "fuel":
                eff = doc.get("energy_content_kwh_per_unit", 0) * (doc.get("genset_efficiency_pct", 30) / 100.0)
                doc["effective_kwh_per_unit"] = round(eff, 4)
                doc["units_per_kwh"] = round(1 / eff, 4) if eff > 0 else None
            await coll.insert_one(doc)
            inserted += 1
        except Exception as e:
            skipped += 1
            errors.append({"row": i, "error": str(e)[:120]})
    return {"inserted": inserted, "skipped": skipped, "errors": errors[:20], "total_after": await coll.count_documents({})}


# ---------------------------------------------------------------------------
# PRICE HISTORY
# ---------------------------------------------------------------------------
@router.get("/products/{cat}/{pid}/history")
async def price_history(cat: str, pid: str, request: Request):
    await _current_user(request)
    docs = await _db[COLLECTIONS["history"]].find({"cat": cat, "product_id": pid}).sort("at", -1).to_list(200)
    return [_clean_doc(d) for d in docs]


# ---------------------------------------------------------------------------
# GLOBAL DEFAULTS  (Tab 7)
# ---------------------------------------------------------------------------
@router.get("/config")
async def get_config(request: Request):
    await _current_user(request)
    doc = await _db.pricing_config.find_one({"key": "defaults"}) or {}
    return {**_pricing_config_defaults(), **{k: v for k, v in doc.items() if k not in ("_id", "key", *RETIRED_CONFIG_KEYS)}}


RETIRED_CONFIG_KEYS = ("gst_pct", "default_margin_pct", "kit_rounding_step", "kit_rounding_mode",
                        # Iter 57 audit: read by nothing (calculator uses calc_config / pincode records instead)
                        "specific_yield_kwh_per_kwp_day", "peak_sun_hours_availability", "pump_oversizing_factor", "pump_derating_factor",
                        "diesel_price_per_litre", "discount_rate_pct", "panel_area_sqft_per_kwp", "co2_kg_per_kwh_grid", "history", "active")


@router.put("/config")
async def update_config(payload: dict, request: Request):
    await _require_admin(request)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    for k in RETIRED_CONFIG_KEYS:
        if k in payload:
            raise HTTPException(400, f"'{k}' was retired in Iteration 52 — GST% and margin% are set per priced line, not globally.")
    if "rounding_step" in payload:
        try:
            payload["rounding_step"] = int(float(payload["rounding_step"]))
        except (TypeError, ValueError):
            raise HTTPException(400, "rounding_step must be 1, 10 or 100")
        if payload["rounding_step"] not in (1, 10, 100):
            raise HTTPException(400, "rounding_step must be 1, 10 or 100")
    if "rounding_mode" in payload and payload["rounding_mode"] not in ("nearest", "up", "down"):
        raise HTTPException(400, "rounding_mode must be nearest, up or down")
    for k, label, lo, hi in (("credit_days", "Days customers get to pay", 0, 365), ("credit_interest_monthly_pct", "Overdue interest", 0, 20), ("string_low_temp_default_c", "Coldest temperature", -40, 40)):
        if payload.get(k) is not None:
            try:
                payload[k] = float(payload[k])
            except (TypeError, ValueError):
                raise HTTPException(400, f"{label}: enter a number")
            if not lo <= payload[k] <= hi:
                raise HTTPException(400, f"{label}: enter a number from {lo} to {hi}")
    if payload.get("credit_days") is not None:
        payload["credit_days"] = int(payload["credit_days"])
    await _db.pricing_config.update_one({"key": "defaults"}, {"$set": payload, "$unset": {k: "" for k in RETIRED_CONFIG_KEYS}}, upsert=True)
    doc = await _db.pricing_config.find_one({"key": "defaults"}) or {}
    return {**_pricing_config_defaults(), **{k: v for k, v in doc.items() if k not in ("_id", "key", *RETIRED_CONFIG_KEYS)}}


# ---------------------------------------------------------------------------
# SEED  (Generic fallback products + fuel types + addon groups)
# ---------------------------------------------------------------------------
@router.post("/seed")
async def seed_catalogue(request: Request):
    """Idempotent — seeds service rates, fuel types and addon groups."""
    await _require_admin(request)
    seeded = {}

    old = await _db.thresholds.find_one({"key": "pricing"}) or {}
    labor_pkw = old.get("labor_price_per_kw", 3000)

    # Service rates — installation / commissioning
    for name, scope, unit, rate in [
        ("Installation & Commissioning — On-Grid",  "on-grid",   "per_kw", labor_pkw),
        ("Installation & Commissioning — Off-Grid", "off-grid",  "per_kw", labor_pkw * 1.15),
        ("Installation & Commissioning — Hybrid",   "hybrid",    "per_kw", labor_pkw * 1.20),
        ("Installation & Commissioning — Pump",     "solar-pump","per_unit", 8000),
        ("Net-metering liaison",                    "any",       "flat",    3500),
    ]:
        if not await _db[COLLECTIONS["service"]].find_one({"name": name}):
            await _db[COLLECTIONS["service"]].insert_one({
                **ServiceRate(name=name, system_type_scope=scope, unit=unit, rate=rate).model_dump(),
                "effective_from": date.today().isoformat(),
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
    seeded["service"] = 5

    # Fuel types — replaces the hardcoded 0.28 L/kWh
    fuels = [
        {"name": "Diesel",           "unit": "litre", "energy_content_kwh_per_unit": 10.7,  "genset_efficiency_pct": 30, "default_price_per_unit": 92.0,  "co2_kg_per_unit": 2.68,
         "source_note": "MoP&NG 2024 avg + typical genset thermal-to-electrical efficiency 28-32%. 10.7 kWh/L HHV × 0.30 ≈ 3.21 kWh/L → 0.31 L/kWh (was hardcoded 0.28)."},
        {"name": "Petrol",           "unit": "litre", "energy_content_kwh_per_unit": 9.5,   "genset_efficiency_pct": 25, "default_price_per_unit": 100.0, "co2_kg_per_unit": 2.31,
         "source_note": "Typical petrol HHV; smaller petrol gensets ~25% electrical efficiency."},
        {"name": "Kerosene",         "unit": "litre", "energy_content_kwh_per_unit": 10.0,  "genset_efficiency_pct": 28, "default_price_per_unit": 60.0,  "co2_kg_per_unit": 2.53,
         "source_note": ""},
        {"name": "LPG",              "unit": "kg",    "energy_content_kwh_per_unit": 12.9,  "genset_efficiency_pct": 30, "default_price_per_unit": 55.0,  "co2_kg_per_unit": 2.98,
         "source_note": "LPG cylinder-basis; commercial rate varies by state."},
        {"name": "CNG",              "unit": "scm",   "energy_content_kwh_per_unit": 10.5,  "genset_efficiency_pct": 32, "default_price_per_unit": 80.0,  "co2_kg_per_unit": 2.02,
         "source_note": "Standard cubic metre."},
        {"name": "Grid Electricity", "unit": "kWh",   "energy_content_kwh_per_unit": 1.0,   "genset_efficiency_pct": 100,"default_price_per_unit": 7.5,   "co2_kg_per_unit": 0.82,
         "source_note": "Grid CO2 factor CEA v20."},
    ]
    for f in fuels:
        if not await _db[COLLECTIONS["fuel"]].find_one({"name": f["name"]}):
            model = FuelType(**f)
            doc = model.model_dump()
            eff = doc["energy_content_kwh_per_unit"] * (doc["genset_efficiency_pct"] / 100.0)
            doc["effective_kwh_per_unit"] = round(eff, 4)
            doc["units_per_kwh"] = round(1 / eff, 4) if eff > 0 else None
            doc["last_reviewed_date"] = date.today().isoformat()
            doc["created_at"] = datetime.now(timezone.utc).isoformat()
            await _db[COLLECTIONS["fuel"]].insert_one(doc)
    seeded["fuel"] = len(fuels)

    # Addon groups (Change 3)
    addon_groups = [
        {"name": "Safety & Protection", "display_order": 10, "description": "Surge protection devices, additional earthing, fire safety gear."},
        {"name": "Monitoring",          "display_order": 20, "description": "Wi-Fi datalogger, cloud-monitoring subscription, energy meter."},
        {"name": "Structure Upgrades",  "display_order": 30, "description": "Elevated mounting frames, cyclone-rated bolts, custom pergolas."},
        {"name": "Electrical Extras",   "display_order": 40, "description": "Additional MCBs, changeover switches, isolation transformers."},
        {"name": "Civil Work",          "display_order": 50, "description": "Foundation, plinth, cable trenching, cable trays."},
        {"name": "Water & Plumbing",    "display_order": 60, "description": "Tank, plumbing fittings, foot-valve, GI riser pipe — pump systems only."},
        {"name": "Service & AMC",       "display_order": 70, "description": "Annual maintenance contract, extended warranty, insurance."},
        {"name": "Miscellaneous",       "display_order": 99, "description": "Uncategorised add-ons."},
    ]
    for g in addon_groups:
        if not await _db[COLLECTIONS["addon_group"]].find_one({"name": g["name"]}):
            model = AddonGroup(**g)
            doc = model.model_dump()
            doc["created_at"] = datetime.now(timezone.utc).isoformat()
            await _db[COLLECTIONS["addon_group"]].insert_one(doc)
    seeded["addon_group"] = len(addon_groups)

    return {"message": "seeded", "seeded": seeded}


# ---------------------------------------------------------------------------
# ADD-ON GROUPS (Change 3) — dedicated list route because they're used inline
# ---------------------------------------------------------------------------
@router.get("/addon-groups")
async def list_addon_groups(request: Request):
    await _current_user(request)
    docs = await _db[COLLECTIONS["addon_group"]].find({"active": True}).sort("display_order", 1).to_list(200)
    return [_clean_doc(d) for d in docs]


# ---------------------------------------------------------------------------
# ATTACH — this is called from server.py
# ---------------------------------------------------------------------------
def attach(app_router, db_handle, get_current_user_fn):
    bind(db_handle, get_current_user_fn)
    app_router.include_router(router)
