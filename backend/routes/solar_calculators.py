"""The solar and pump calculators, tariffs (DISCOMs) and pincodes."""

import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel

from calculators import calculate_solution as _calc_solution, lookup_pincode as _lookup_pincode
from calculators.seed_data import get_default_discoms, get_default_pincodes
from core import _get_calc_config, db, get_current_user, logger, require_role

router = APIRouter()


class CalculateSolutionRequest(BaseModel):
    system_type: str
    pincode: Optional[str] = None
    discom_id: Optional[str] = None
    inputs: Dict[str, Any] = {}
    overrides: Dict[str, Any] = {}


async def _get_pincode_and_discom(pincode: Optional[str], discom_id: Optional[str]):
    """Return (pin_dict_or_None, discom_dict_or_None)."""
    pin_doc = None
    discom_doc = None
    if pincode:
        pin_doc = await db.pincodes.find_one({"pincode": pincode})
    # DISCOM priority: explicit discom_id > pin's discom > FALLBACK
    if discom_id:
        discom_doc = await db.discoms.find_one({"$or": [{"id": discom_id}, {"short_code": discom_id}]})
    if not discom_doc and pin_doc and pin_doc.get("discom"):
        discom_doc = await db.discoms.find_one({"$or": [{"id": pin_doc["discom"]}, {"short_code": pin_doc["discom"]}]})
    if not discom_doc:
        discom_doc = await db.discoms.find_one({"id": "FALLBACK"})
    return pin_doc, discom_doc


@router.get("/calculate/lookup/{pincode}")
async def calc_lookup_pincode(pincode: str, request: Request):
    """Debounced endpoint — returns district/state/DISCOM/yield for a PIN."""
    await get_current_user(request)
    # Preload all discoms into a code-keyed map
    all_discoms = await db.discoms.find({}).to_list(500)
    discoms_by_code = {d["id"]: d for d in all_discoms}
    pin_doc = await db.pincodes.find_one({"pincode": pincode})
    pincodes_map = {pin_doc["pincode"]: pin_doc} if pin_doc else {}
    resolved = _lookup_pincode(pincode, pincodes_map, discoms_by_code)
    # Present only category names + fixed_charge in the light response
    if resolved.get("categories"):
        resolved["categories"] = [
            {"name": c.get("name"), "fixed_charge": c.get("fixed_charge", 0),
             "export_rate": c.get("export_rate", 0),
             "slab_count": len(c.get("slabs", []))}
            for c in resolved["categories"]
        ]
    return resolved


@router.post("/calculate/solution")
async def calc_solution(payload: CalculateSolutionRequest, request: Request):
    await get_current_user(request)
    config = await _get_calc_config()
    pin_doc, discom_doc = await _get_pincode_and_discom(payload.pincode, payload.discom_id)
    if pin_doc:
        pin_doc = {k: v for k, v in pin_doc.items() if k != "_id"}
    if discom_doc:
        discom_doc = {k: v for k, v in discom_doc.items() if k != "_id"}
    computed = _calc_solution(
        system_type=payload.system_type,
        pincode=payload.pincode,
        inputs=payload.inputs,
        overrides=payload.overrides,
        config=config,
        discom=discom_doc,
        pin=pin_doc,
    )
    # Snapshot the versioned constants used, so a project saving this can replay it later
    computed["snapshot"] = {
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "config_version": config.get("updated_at"),
        "pincode": payload.pincode,
        "discom_id": (discom_doc or {}).get("id") or (discom_doc or {}).get("short_code"),
        "discom_effective_from": (discom_doc or {}).get("effective_from"),
        "specific_yield_used": computed["result"].get("specific_yield_used"),
        "cost_per_kwp_used": computed["result"].get("cost_per_kwp_used"),
    }
    # 4-stage guided-flow trace (Iter 44 Phase 2 — Change 1) — for Show Working UI
    try:
        from calculators.working import compile_stages_ongrid, compile_stages_pump, pump_roi
        st = (payload.system_type or "on-grid").lower()
        if st == "on-grid":
            computed["stages"] = compile_stages_ongrid(
                computed["result"], computed.get("breakdown", []), payload.inputs, config
            )
        elif st in ("solar-pump", "pump-dc", "pump-ac"):
            # Resolve ROI mode + fuel for pump
            mode = (payload.inputs.get("roi_mode") or "diesel").lower()
            fuel_doc = None
            fuel_id = payload.inputs.get("fuel_id")
            if fuel_id:
                try:
                    fuel_doc = await db.fuel_types.find_one({"_id": ObjectId(fuel_id)})
                except Exception:
                    fuel_doc = None
            if not fuel_doc:
                fuel_doc = await db.fuel_types.find_one({"name": "Diesel"})
            if fuel_doc:
                fuel_doc = {k: v for k, v in fuel_doc.items() if k != "_id"}
            roi_params = {
                "fuel_price": payload.inputs.get("fuel_price_per_unit"),
                "tariff_per_unit": payload.inputs.get("existing_ag_tariff"),
                "hours_per_year": payload.inputs.get("hire_hours_per_year"),
                "hire_rate": payload.inputs.get("hire_rate"),
                "crop_value_per_year": payload.inputs.get("crop_value_per_year"),
                "hours_gained_per_year": payload.inputs.get("hours_gained_per_year"),
            }
            roi = pump_roi(
                input_kw=computed["result"].get("input_power_kw", 0),
                operating_hours=payload.inputs.get("daily_operating_hours", 6),
                mode=mode, mode_params=roi_params, fuel=fuel_doc,
            )
            # Overwrite the legacy annual_saving/payback if ROI helper produced them
            if roi.get("annual_saving") and roi["annual_saving"] > 0:
                computed["result"]["annual_saving"] = roi["annual_saving"]
                if computed["result"].get("net_cost"):
                    computed["result"]["payback_years"] = round(computed["result"]["net_cost"] / roi["annual_saving"], 2)
            if roi.get("annual_co2_offset_kg"):
                computed["result"]["annual_co2_offset_kg"] = roi["annual_co2_offset_kg"]
            if roi.get("annual_fuel_units"):
                computed["result"]["fuel_offset_units_yearly"] = roi["annual_fuel_units"]
                computed["result"]["fuel_saved_units_yearly"] = roi["annual_fuel_units"]  # alias
                if fuel_doc:
                    computed["result"]["fuel_name"] = fuel_doc.get("name")
                    computed["result"]["fuel_unit"] = fuel_doc.get("unit")
            computed["roi_details"] = roi
            computed["stages"] = compile_stages_pump(
                computed["result"], computed.get("breakdown", []), payload.inputs, config, roi
            )
    except Exception as _stages_err:
        logger.warning(f"stages compilation failed: {_stages_err}")
        computed["stages"] = None
    return computed


@router.post("/calculate/pump/string-voltage")
async def validate_pump_string_voltage(payload: Dict[str, Any], request: Request):
    """Iter 45 — validates a pump string design against controller MPPT + absolute-max
    limits using per-DISCOM/pincode admin-configurable low-temp reference. Reads pump and
    panel specs from inventory_items.specs (catalogue collections were removed — this is
    now the single source of truth for both pricing and string-design specs)."""
    await get_current_user(request)
    from calculators.working import validate_string_voltage

    pump_item_id = payload.get("pump_item_id") or payload.get("pump_product_id")
    panel_item_id = payload.get("panel_item_id") or payload.get("panel_product_id")
    try:
        modules_in_series = int(payload.get("modules_in_series") or 0)
        strings_in_parallel = int(payload.get("strings_in_parallel") or 1)
    except (TypeError, ValueError):
        raise HTTPException(400, "Modules in series and strings in parallel must be whole numbers")
    if not (0 <= modules_in_series <= 100 and 1 <= strings_in_parallel <= 100):
        raise HTTPException(400, "Use 0–100 modules in series and 1–100 strings in parallel")
    pincode = payload.get("pincode")

    if not (pump_item_id and panel_item_id):
        raise HTTPException(400, "pump_item_id and panel_item_id are required")

    try:
        pump_item = await db.inventory_items.find_one({"_id": ObjectId(pump_item_id)})
        panel_item = await db.inventory_items.find_one({"_id": ObjectId(panel_item_id)})
    except Exception:
        raise HTTPException(400, "invalid item id(s)")
    if not (pump_item and panel_item):
        raise HTTPException(404, "pump or panel item not found in inventory")

    # Resolve low-temp reference: per-pincode override > global default (from pricing_config)
    site_tmin = None
    if pincode:
        pin_doc = await db.pincodes.find_one({"pincode": str(pincode)})
        if pin_doc and pin_doc.get("min_temp_c") is not None:
            site_tmin = float(pin_doc["min_temp_c"])
    if site_tmin is None:
        pc = await db.pricing_config.find_one({"key": "defaults"}) or {}
        site_tmin = float(pc.get("string_low_temp_default_c", -10))

    return validate_string_voltage(
        pump_product=pump_item.get("specs", {}), panel_product=panel_item.get("specs", {}),
        modules_in_series=modules_in_series, strings_in_parallel=strings_in_parallel,
        site_min_temp_c=site_tmin,
    )


@router.get("/calculate/config")
async def get_calc_config(request: Request):
    await get_current_user(request)
    cfg = await _get_calc_config()
    cfg.pop("_id", None)
    return cfg


def _calc_figures(v: Any, name: str = "") -> Any:
    if isinstance(v, dict):
        if name == "slabs":             # an older form sent the table as {"0": …, "1": …}
            return [_calc_figures(v[k]) for k in sorted(v, key=str)]
        return {k: _calc_figures(x, k) for k, x in v.items() if x not in (None, "")}
    if isinstance(v, list):
        return [_calc_figures(x) for x in v]
    if isinstance(v, (int, float)) and not isinstance(v, bool) and not 0 <= v <= 1e9:
        raise HTTPException(status_code=400, detail=f"{name.replace('_', ' ') or 'A figure'}: enter a number of 0 or more")
    if isinstance(v, str) and name.endswith(("_kw", "_kwh", "_kwp", "_years", "_yield", "_unit", "_liter", "_pct_per_year", "amount", "cap")):
        raise HTTPException(status_code=400, detail=f"{name.replace('_', ' ')}: enter a number")
    return v


@router.put("/calculate/config")
async def update_calc_config(payload: Dict[str, Any], request: Request):
    """What the calculator falls back on. Every figure must be a number of 0 or more; one left blank stays as it was."""
    await require_role("admin")(request)
    payload.pop("_id", None)
    payload = _calc_figures(payload)
    for group in ("cost_per_kwp", "pm_surya_ghar", "pm_kusum"):         # a group is changed figure by figure
        if isinstance(payload.get(group), dict):
            payload.update({f"{group}.{k}": v for k, v in payload.pop(group).items()})
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    await _get_calc_config()            # the defaults are on record before one of them is changed
    await db.calc_config.update_one({"_id": "singleton"}, {"$set": payload}, upsert=True)
    doc = await db.calc_config.find_one({"_id": "singleton"})
    doc.pop("_id", None)
    return doc


# ── DISCOMs ─────────────────────────────────────────────────────────────
@router.get("/calculate/discoms")
async def list_discoms(request: Request, state: Optional[str] = None, active_only: bool = True):
    await get_current_user(request)
    q = {}
    if state: q["state"] = state
    if active_only: q["active"] = True
    docs = await db.discoms.find(q).sort("name", 1).to_list(500)
    return [{k: v for k, v in d.items() if k != "_id"} for d in docs]


@router.get("/calculate/discoms/{discom_id}")
async def get_discom(discom_id: str, request: Request):
    await get_current_user(request)
    d = await db.discoms.find_one({"$or": [{"id": discom_id}, {"short_code": discom_id}]})
    if not d:
        raise HTTPException(status_code=404, detail="DISCOM not found")
    d.pop("_id", None)
    return d


@router.post("/calculate/discoms")
async def create_discom(payload: Dict[str, Any], request: Request):
    await require_role("admin")(request)
    if not payload.get("id"):
        raise HTTPException(status_code=400, detail="'id' is required")
    existing = await db.discoms.find_one({"id": payload["id"]})
    if existing:
        raise HTTPException(status_code=400, detail="DISCOM id already exists")
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    payload["active"] = payload.get("active", True)
    await db.discoms.insert_one(payload)
    return {"message": "DISCOM created", "id": payload["id"]}


@router.put("/calculate/discoms/{discom_id}")
async def update_discom(discom_id: str, payload: Dict[str, Any], request: Request):
    await require_role("admin")(request)
    payload.pop("_id", None)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    res = await db.discoms.update_one({"$or": [{"id": discom_id}, {"short_code": discom_id}]}, {"$set": payload})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="DISCOM not found")
    return {"message": "DISCOM updated"}


@router.delete("/calculate/discoms/{discom_id}")
async def delete_discom(discom_id: str, request: Request):
    await require_role("admin")(request)
    if discom_id == "FALLBACK":
        raise HTTPException(status_code=400, detail="Cannot delete FALLBACK DISCOM")
    res = await db.discoms.delete_one({"id": discom_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="DISCOM not found")
    return {"message": "DISCOM deleted"}


# ── Pincodes ────────────────────────────────────────────────────────────
@router.get("/calculate/pincodes")
async def list_pincodes(request: Request, state: Optional[str] = None, q: Optional[str] = None, limit: int = 100):
    await get_current_user(request)
    query = {}
    if state: query["state"] = state
    if q:
        query["$or"] = [{"pincode": {"$regex": f"^{re.escape(q)}"}}, {"district": {"$regex": re.escape(q), "$options": "i"}}]
    docs = await db.pincodes.find(query).limit(limit).to_list(limit)
    return [{k: v for k, v in d.items() if k != "_id"} for d in docs]


@router.post("/calculate/pincodes")
async def create_pincode(payload: Dict[str, Any], request: Request):
    await require_role("admin", "manager")(request)
    if not payload.get("pincode") or len(payload["pincode"]) != 6:
        raise HTTPException(status_code=400, detail="pincode must be 6 digits")
    existing = await db.pincodes.find_one({"pincode": payload["pincode"]})
    if existing:
        raise HTTPException(status_code=400, detail="PIN already exists")
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    await db.pincodes.insert_one(payload)
    return {"message": "PIN created"}


@router.post("/calculate/pincodes/import")
async def import_pincodes_csv(request: Request, file: UploadFile = File(...)):
    """Bulk-import PINs from a CSV (up to 20 MB). Accepts the India-Post schema:
        Pincode, StateName, District, Region, Country, ... — or a compact
        schema: pincode, district, state, latitude, longitude, discom
    De-duplicates by `pincode`. Skips rows with invalid PINs. Returns
    { inserted, skipped_existing, skipped_invalid, total_after }.
    """
    import csv, io
    await require_role("admin")(request)
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File exceeds 20 MB limit")
    try:
        text = content.decode("utf-8-sig", errors="replace")
    except Exception:
        raise HTTPException(status_code=400, detail="Could not decode CSV as UTF-8")

    reader = csv.DictReader(io.StringIO(text))
    # Normalise header aliases
    def _get(row, *names):
        for n in names:
            for k in row:
                if k and k.strip().lower() == n.lower():
                    return (row[k] or "").strip()
        return ""

    # Preload existing PINs to skip
    existing = await db.pincodes.find({}, {"pincode": 1}).to_list(200000)
    existing_set = {d["pincode"] for d in existing}

    # State → DISCOM fallback
    from calculators.geo import STATE_FALLBACK
    state_to_discom = {s: v["discom"] for s, v in STATE_FALLBACK.items()}
    state_to_yield = {s: v["yield"] for s, v in STATE_FALLBACK.items()}

    to_insert = []
    inserted = 0
    skipped_existing = 0
    skipped_invalid = 0
    now_iso = datetime.now(timezone.utc).isoformat()

    for row in reader:
        pin = _get(row, "Pincode", "pincode", "PIN Code", "PIN")
        if not pin or len(pin) != 6 or not pin.isdigit():
            skipped_invalid += 1
            continue
        if pin in existing_set:
            skipped_existing += 1
            continue
        existing_set.add(pin)

        district = _get(row, "District", "district", "Districtname", "DistrictName")
        state = _get(row, "StateName", "State", "state")
        # normalise state casing
        state_norm = state.strip().title() if state else ""
        # map common state name spellings
        state_lookup = {"Tamilnadu": "Tamil Nadu", "Andhrapradesh": "Andhra Pradesh"}
        state = state_lookup.get(state_norm.replace(" ", ""), state_norm)

        lat = _get(row, "Latitude", "latitude", "lat")
        lon = _get(row, "Longitude", "longitude", "lon", "lng")
        try: lat_f = float(lat) if lat else None
        except (ValueError, TypeError): lat_f = None
        try: lon_f = float(lon) if lon else None
        except (ValueError, TypeError): lon_f = None

        discom = _get(row, "discom", "DISCOM") or state_to_discom.get(state) or None
        sy = state_to_yield.get(state, 4.5)

        to_insert.append({
            "pincode": pin,
            "district": district or "Unknown",
            "state": state or "Unknown",
            "discom": discom,
            "latitude": lat_f, "longitude": lon_f,
            "specific_yield_kwh_per_kwp_day": sy,
            "peak_sun_hours": round(sy / 0.75, 2),
            "region_cost_factor": 1.0,
            "created_at": now_iso,
        })

        # Insert in chunks of 5000 for memory safety
        if len(to_insert) >= 5000:
            await db.pincodes.insert_many(to_insert, ordered=False)
            inserted += len(to_insert)
            to_insert = []

    if to_insert:
        await db.pincodes.insert_many(to_insert, ordered=False)
        inserted += len(to_insert)

    total = await db.pincodes.count_documents({})
    return {
        "inserted": inserted,
        "skipped_existing": skipped_existing,
        "skipped_invalid": skipped_invalid,
        "total_after": total,
        "file_size_kb": round(len(content) / 1024, 1),
    }


# ── Seed defaults (idempotent) ──────────────────────────────────────────
@router.post("/calculate/seed-defaults")
async def seed_calc_defaults(request: Request):
    await require_role("admin")(request)
    created_discoms = 0
    created_pins = 0
    for d in get_default_discoms():
        existing = await db.discoms.find_one({"id": d["id"]})
        if existing: continue
        payload = dict(d)
        payload["created_at"] = datetime.now(timezone.utc).isoformat()
        await db.discoms.insert_one(payload)
        created_discoms += 1
    for p in get_default_pincodes():
        existing = await db.pincodes.find_one({"pincode": p["pincode"]})
        if existing: continue
        payload = dict(p)
        payload["created_at"] = datetime.now(timezone.utc).isoformat()
        await db.pincodes.insert_one(payload)
        created_pins += 1
    return {
        "discoms_created": created_discoms,
        "pincodes_created": created_pins,
        "total_discoms": await db.discoms.count_documents({}),
        "total_pincodes": await db.pincodes.count_documents({}),
    }


class BillSavingsRequest(BaseModel):
    monthly_units_pre: float
    monthly_generation: float
    discom_id: Optional[str] = None
    category_name: Optional[str] = "Domestic"
    net_metering: bool = True


@router.post("/calculate/bill-savings")
async def calc_bill_savings(payload: BillSavingsRequest, request: Request):
    """Slab-aware pre-vs-post bill comparison. Standalone endpoint for the UI to
    show a clear 3-number savings breakdown without recomputing the full solution."""
    await get_current_user(request)
    from calculators.tariffs import compute_bill_savings as _cbs, pick_category as _pk
    _, discom_doc = await _get_pincode_and_discom(None, payload.discom_id)
    category = _pk(discom_doc, payload.category_name)
    return _cbs(payload.monthly_units_pre, payload.monthly_generation, category,
                net_metering=payload.net_metering)
