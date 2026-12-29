"""Solar projects: site visit → quotation → approval → installation → handover."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import project_status
from dates import now_iso
from gst_state import clean_gstin
from guard import oid
from locations import all_branches, branch_at, location_allowed, location_scope_filter
from money import paid_by_project
from project_numbers import WON, price_of, price_problems, project_kw, project_net_cost, project_price, subsidy_paid_to_us, won_day
from site_photos import normalise_for_save as _normalise_site_photos, summarise as _site_photos_summary
from core import check_module_permission, create_audit_log, db, features, get_current_user, has_option, require_role
from models import ProjectCreate, ProjectNoteAppend, ProjectUpdate
from project_pricing import _with_line_id, build_cost_estimation

router = APIRouter()


# ================== MARGIN UPDATE ==================

async def apply_margins(user: Dict[str, Any], project_id: str, item_margins: Any) -> Dict[str, Any]:
    """New margins on a project's add-on lines, checked, with the estimate worked out again. Used by the margin editor and by an
    approved margin request."""
    if not isinstance(item_margins, list) or not item_margins:
        raise HTTPException(status_code=400, detail="No margin updates provided")
    project = await project_status.find(db, project_id)
    if project.get("status") not in ("draft", "submitted", "approved"):
        raise HTTPException(status_code=400, detail=f"Margins can't change on a {project.get('status')} project")
    selected_items = [dict(i) for i in project.get("selected_items") or []]
    for m in item_margins:
        idx, pct = m.get("index"), m.get("margin_percentage", 0)
        try:
            pct = float(pct)
        except (TypeError, ValueError):
            pct = -1000.0
        if not -100 < pct <= 1000:
            raise HTTPException(status_code=400, detail="A margin must be a percentage between -100 and 1000")
        if isinstance(idx, int) and 0 <= idx < len(selected_items):
            selected_items[idx]["margin_percentage"] = pct
    estimate = await build_cost_estimation(selected_items, project.get("manual_costs", []), project.get("custom_fields"))
    await project_status.check_invoiced(db, project, estimate)
    await db.projects.update_one({"_id": project["_id"]}, {"$set": {"selected_items": selected_items, "cost_estimation": estimate, "margin_added_by": user["name"], "updated_at": now_iso()}})
    await create_audit_log(user["id"], user["name"], "update", "project_margin", project_id, {"price": project_price(project)}, {"item_margins": item_margins, "price": price_of(estimate)})
    return {"message": "Margins updated", "cost_estimation": estimate, "selected_items": selected_items}


@router.put("/projects/{project_id}/margin")
async def update_project_margin(project_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    return await apply_margins(user, project_id, (await _json(request)).get("item_margins", []))


# ── PIN backfill migration ─────────────────────────────────────────────
# Regex-based PIN detection from existing project addresses. When a PIN is
# not present, we fall back to a keyword scan for state names — safer than
# calling an external geocoder.
STATE_HINTS = [
    ("Tamil Nadu",       "TANGEDCO"),
    ("TamilNadu",        "TANGEDCO"),
    ("Kerala",           "KSEB"),
    ("Karnataka",        "BESCOM"),
    ("Bengaluru",        "BESCOM"), ("Bangalore", "BESCOM"),
    ("Chennai",          "TANGEDCO"),
    ("Coimbatore",       "TANGEDCO"),
    ("Kochi",            "KSEB"), ("Ernakulam", "KSEB"),
    ("Andhra Pradesh",   "APEPDCL"),
    ("Telangana",        "TSSPDCL"), ("Hyderabad", "TSSPDCL"),
    ("Maharashtra",      "MSEDCL"), ("Mumbai", "MSEDCL"), ("Pune", "MSEDCL"),
    ("Gujarat",          "MGVCL"),
    ("Rajasthan",        "JVVNL"),
    ("Delhi",            "BSES"),
]


class BackfillLocationsRequest(BaseModel):
    dry_run: bool = False
    only_missing: bool = True   # only touch projects without pincode/district


@router.post("/projects/backfill-locations")
async def backfill_project_locations(payload: BackfillLocationsRequest, request: Request):
    """One-shot admin migration: extract PIN codes from every project's stored
    addresses (customer.address / location.address / location.site_location_words)
    and autofill location.{pincode,district,state,discom_id} from db.pincodes
    where possible. Projects that only contain a state hint get partial fill.
    """
    import re
    user = await require_role("admin")(request)

    query = {"deleted_at": {"$exists": False}}
    if payload.only_missing:
        query["$or"] = [
            {"location.pincode": {"$in": [None, ""]}},
            {"location.pincode": {"$exists": False}},
        ]

    projects = await db.projects.find(query).to_list(10000)

    # Preload PIN + DISCOM lookups once
    pin_docs = await db.pincodes.find({}).to_list(10000)
    pincodes_map = {p["pincode"]: p for p in pin_docs}

    pin_regex = re.compile(r"\b[1-9]\d{5}\b")

    resolved = 0
    partial = 0
    unresolved = 0
    updated_ids = []
    unresolved_ids = []

    for p in projects:
        loc = p.get("location") or {}
        text_bits = " ".join([
            (p.get("customer") or {}).get("address") or "",
            loc.get("address") or "",
            loc.get("site_location_words") or "",
        ])
        update = {}

        # PIN extraction
        m = pin_regex.search(text_bits)
        if m:
            pin = m.group(0)
            update["location.pincode"] = pin
            rec = pincodes_map.get(pin)
            if rec:
                update["location.district"] = rec.get("district")
                update["location.state"] = rec.get("state")
                update["location.discom_id"] = rec.get("discom") or rec.get("discom_id")
                resolved += 1
            else:
                partial += 1

        if "location.state" not in update:
            # Fallback: state keyword hint
            lowered = text_bits.lower()
            for name, discom in STATE_HINTS:
                if name.lower() in lowered:
                    update["location.state"] = name if name not in ("TamilNadu", "Bengaluru", "Bangalore",
                                                                    "Chennai", "Coimbatore", "Kochi", "Ernakulam",
                                                                    "Hyderabad", "Mumbai", "Pune") else \
                        {"TamilNadu": "Tamil Nadu", "Bengaluru": "Karnataka", "Bangalore": "Karnataka",
                         "Chennai": "Tamil Nadu", "Coimbatore": "Tamil Nadu",
                         "Kochi": "Kerala", "Ernakulam": "Kerala",
                         "Hyderabad": "Telangana", "Mumbai": "Maharashtra", "Pune": "Maharashtra"}.get(name, name)
                    update["location.discom_id"] = discom
                    if "location.pincode" not in update:
                        partial += 1
                    break
            else:
                if "location.pincode" not in update:
                    unresolved += 1
                    unresolved_ids.append(str(p.get("_id")))

        if update and not payload.dry_run:
            await db.projects.update_one({"_id": p["_id"]}, {"$set": update})
        if update:
            updated_ids.append(str(p.get("_id")))

    return {
        "scanned": len(projects),
        "resolved_full": resolved,
        "resolved_partial": partial,
        "unresolved": unresolved,
        "dry_run": payload.dry_run,
        "updated_project_ids": updated_ids[:200],
        "unresolved_sample": unresolved_ids[:20],
        "run_by": user["email"],
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


# ================== PROJECTS ==================

IST = timezone(timedelta(hours=5, minutes=30))


def _project_date(value: Optional[str]) -> Optional[str]:
    """A valid YYYY-MM-DD (not in the future by more than a day) or None."""
    try:
        d = datetime.strptime(str(value or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    if d > (datetime.now(IST) + timedelta(days=1)).date() or d.year < 2000:
        return None
    return d.isoformat()


def _project_date_of(p: dict) -> str:
    """Stored project date, or the IST day the project was created (older projects)."""
    if p.get("project_date"):
        return p["project_date"]
    try:
        return datetime.fromisoformat(str(p.get("created_at"))).astimezone(IST).date().isoformat()
    except (TypeError, ValueError):
        return str(p.get("created_at") or "")[:10]


def _check_customer(c) -> None:
    """The GSTIN is printed on the invoice and decides CGST + SGST or IGST, so a mistyped one is refused where it is typed."""
    try:
        c.gstin = clean_gstin(c.gstin) or None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


async def _branch_of(user: Dict[str, Any], place) -> Optional[str]:
    """The branch in the site's own district, when this person works there too; else their own."""
    near = branch_at(await all_branches(db), place.district, place.address)
    return near if near and location_allowed(user, near) else user.get("branch_id")


@router.post("/projects")
async def create_project(project: ProjectCreate, request: Request):
    user = await get_current_user(request)
    _check_customer(project.customer)
    
    # Build selected items list for cost calculation
    selected_items_data = [_with_line_id(si.model_dump()) for si in project.selected_items]
    manual_costs_data = [mc.model_dump() for mc in project.manual_costs]
    
    project_doc = {
        "customer": project.customer.model_dump(),
        "location": project.location.model_dump(),
        "electrical": project.electrical.model_dump(),
        "solar_system": project.solar_system.model_dump(),
        "mounting": project.mounting.model_dump(),
        "additional": project.additional.model_dump(),
        "selected_items": selected_items_data,
        "manual_costs": manual_costs_data,
        "site_images": project.site_images,
        "drive_folder_name": project.drive_folder_name or "",
        "drive_folder_link": project.drive_folder_link or "",
        "drive_folder_id": project.drive_folder_id or "",
        "site_measurements": project.site_measurements or {},
        "custom_fields": project.custom_fields or {},
        "solar_report": project.solar_report or None,
        "calculation_snapshot": project.calculation_snapshot or None,
        "terms_id": project.terms_id or None,
        "invoice_terms_id": project.invoice_terms_id or None,
        "reference_project_id": project.reference_project_id or None,
        "installation_date": project.installation_date or None,
        "commissioning_date": project.commissioning_date or None,
        "notes": project.notes or "",
        "notes_history": [],
        "project_date": _project_date(project.project_date) or datetime.now(IST).date().isoformat(),
        "status": "draft",
        "location_id": await _branch_of(user, project.location),
        "created_by": user["id"],
        "created_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    
    if project.site_photos:
        project_doc["site_photos"], project_doc["site_photos_pending"] = await _normalise_site_photos(db, project.site_photos, None)

    # Calculate cost estimation from selected items
    project_doc["cost_estimation"] = await build_cost_estimation(selected_items_data, manual_costs_data, project_doc.get("custom_fields"))
    
    result = await db.projects.insert_one(project_doc)
    # Iter 60 — resolve district now, or land the project on the "Needs Location Review" queue (never a silent "Unknown")
    try:
        await features.location_review.try_autoresolve(result.inserted_id)
    except Exception as _e:  # noqa: BLE001
        logging.getLogger("server").warning("location autoresolve failed for %s: %s", result.inserted_id, _e)
    
    # Auto-generate reference number
    ref_number = f"SCR-{str(result.inserted_id)[-6:].upper()}"
    await db.projects.update_one(
        {"_id": result.inserted_id},
        {"$set": {"reference_number": ref_number}}
    )
    
    await create_audit_log(
        user["id"], user["name"], "create", "project",
        str(result.inserted_id), None, {"customer": project.customer.name, "status": "draft"}
    )
    if project_doc.get("site_photos_pending"):
        features.drive_sync.schedule(str(result.inserted_id))
    
    return {
        "id": str(result.inserted_id),
        "message": "Project created successfully"
    }


def _completed_on(p: dict) -> Optional[str]:
    """When the project was completed: the completion stamp, else its commissioning date; never a draft's edit time."""
    if p.get("status") != "completed":
        return None
    return p.get("completed_at") or p.get("commissioning_date") or p.get("updated_at")


def _reference_metrics(derived: dict, system_kw: Any, system_type: Any = None) -> dict:
    """Savings figures shown on reference sites, rounded — and dropped when they're physically impossible
    (quotes saved by an older calculator could add fuel savings to a grid system: ROI 2,900%, payback 0.8 years)."""
    d = dict(derived or {})
    def f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    kw = f(system_kw) or 0.0
    payback, roi, monthly = f(d.get("payback_years")), f(d.get("roi_pct")), f(d.get("monthly_savings"))
    pump = "pump" in str(system_type or "").lower()   # a pump replacing diesel can genuinely pay back inside a year
    implausible = (roi is not None and roi > 1000) or (not pump and (
        (payback is not None and 0 < payback < 1) or
        (kw > 0 and monthly is not None and monthly > kw * 2500)))   # > ₹2,500 a month per kW isn't possible from grid savings alone
    if implausible:
        for k in ("monthly_savings", "annual_savings", "lifetime_savings", "roi_pct", "payback_years"):
            d[k] = None
        d["figures_need_refresh"] = True
    for k, v in list(d.items()):
        if isinstance(v, float):
            d[k] = round(v, 2) if abs(v) < 100 else round(v)
    return d


def compute_till_date_metrics(project: dict, derived: dict) -> dict:
    """Calculate live 'savings till date' metrics for a project based on its
    installation/commissioning date. Returns None if neither explicit date is set —
    we never use `updated_at` as a stand-in because that would attribute savings
    to projects that were never actually installed."""
    from datetime import datetime as _dt, timezone as _tz
    derived = derived or {}
    install_str = project.get("installation_date") or project.get("commissioning_date")
    if not install_str:
        return None
    try:
        # Accept ISO date or full timestamp
        s = str(install_str).replace("Z", "+00:00")
        if "T" in s:
            install_dt = _dt.fromisoformat(s)
        else:
            install_dt = _dt.fromisoformat(s + "T00:00:00+00:00")
        if install_dt.tzinfo is None:
            install_dt = install_dt.replace(tzinfo=_tz.utc)
    except Exception:
        return None
    now = _dt.now(_tz.utc)
    if install_dt > now:
        return {
            "installation_date": install_str,
            "months_elapsed": 0, "years_elapsed": 0.0,
            "savings_inr": 0, "units_generated": 0, "co2_kg": 0, "fuel_litres": 0,
        }
    days = (now - install_dt).total_seconds() / 86400.0
    months = days / 30.4375
    years = days / 365.25
    annual_savings = float(derived.get("annual_savings") or 0)
    annual_gen = float(derived.get("annual_generation_units") or 0)
    co2_year = float(derived.get("co2_kg_year") or 0)
    fuel_year = float(derived.get("diesel_petrol_saved_liters_yearly") or 0)
    return {
        "installation_date": install_str,
        "months_elapsed": round(months, 1),
        "years_elapsed": round(years, 2),
        "savings_inr": round(annual_savings * years),
        "units_generated": round(annual_gen * years),
        "co2_kg": round(co2_year * years),
        "fuel_litres": round(fuel_year * years),
    }


@router.get("/projects/reference-candidates")
async def get_reference_candidates(request: Request, q: Optional[str] = None):
    """Return completed projects suitable to attach as a reference to a new quotation.
    Lightweight summary — customer name, system size, location, key metrics.
    Used by the New Project wizard's 'Reference Site' dropdown."""
    await get_current_user(request)
    query = {"deleted_at": {"$exists": False}, "status": "completed"}
    projects = await db.projects.find(query).sort("updated_at", -1).limit(200).to_list(200)
    out = []
    for p in projects:
        cust = p.get("customer", {}) or {}
        loc = p.get("location", {}) or {}
        cf = p.get("custom_fields", {}) or {}
        ps = cf.get("proposed_solution", {}) or {}
        derived = ps.get("_derived", {}) or {}
        # Pull system size from proposed_solution or legacy solar_report
        sr = p.get("solar_report", {}) or {}
        system_size = ps.get("system_size_kw") or (sr.get("sizing") or {}).get("kwp_recommended") or None
        derived = _reference_metrics(derived, system_size, ps.get("system_type"))
        # Image preference: completion_media first, then site_images, then drive folder
        image_url = None
        for m in (p.get("completion_media") or []):
            if m.get("type") == "image" and m.get("url"):
                image_url = m["url"]; break
        if not image_url:
            for s in (p.get("site_images") or []):
                if s:
                    image_url = s; break
        till = compute_till_date_metrics(p, derived)
        item = {
            "id": str(p["_id"]),
            "reference_number": p.get("reference_number", f"SCR-{str(p['_id'])[-6:].upper()}"),
            "name": p.get("project_name") or cust.get("name", "Unnamed"),
            "customer_name": cust.get("name", ""),
            "phone": cust.get("phone", ""),
            "location": loc.get("address", ""),
            "system_size_kw": system_size,
            "image_url": image_url,
            "completed_at": _completed_on(p),
            "installation_date": p.get("installation_date"),
            "commissioning_date": p.get("commissioning_date"),
            "till_date": till,
            "metrics": {
                "monthly_savings": derived.get("monthly_savings"),
                "annual_savings": derived.get("annual_savings"),
                "lifetime_savings": derived.get("lifetime_savings"),
                "roi_pct": derived.get("roi_pct"),
                "payback_years": derived.get("payback_years"),
                "annual_generation_units": derived.get("annual_generation_units"),
                "co2_kg_year": derived.get("co2_kg_year"),
                "diesel_petrol_saved_liters_yearly": derived.get("diesel_petrol_saved_liters_yearly"),
            }
        }
        # Filter by q (search by customer/location/reference number)
        if q:
            qlow = q.lower()
            hay = " ".join([
                str(item.get("name") or ""),
                str(item.get("customer_name") or ""),
                str(item.get("location") or ""),
                str(item.get("reference_number") or ""),
            ]).lower()
            if qlow not in hay:
                continue
        out.append(item)
    return out


@router.get("/projects/{project_id}/reference-summary")
async def get_reference_summary(project_id: str, request: Request):
    """Full reference summary for a project — used to render the
    'Reference Project Performance' section in PDFs / preview modal."""
    await get_current_user(request)
    p = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    if not p:
        raise HTTPException(status_code=404, detail="Reference project not found")
    cust = p.get("customer", {}) or {}
    loc = p.get("location", {}) or {}
    cf = p.get("custom_fields", {}) or {}
    ps = cf.get("proposed_solution", {}) or {}
    derived = _reference_metrics(ps.get("_derived", {}) or {}, ps.get("system_size_kw") or ((p.get("solar_report") or {}).get("sizing") or {}).get("kwp_recommended"), ps.get("system_type"))
    image_url = None
    for m in (p.get("completion_media") or []):
        if m.get("type") == "image" and m.get("url"):
            image_url = m["url"]; break
    if not image_url:
        for s in (p.get("site_images") or []):
            if s:
                image_url = s; break
    return {
        "id": str(p["_id"]),
        "reference_number": p.get("reference_number", f"SCR-{str(p['_id'])[-6:].upper()}"),
        "customer_name": cust.get("name", ""),
        "phone": cust.get("phone", ""),
        "location": loc.get("address", ""),
        "system_size_kw": ps.get("system_size_kw") or (p.get("solar_report", {}) or {}).get("sizing", {}).get("kwp_recommended"),
        "panel_count": ps.get("panel_count"),
        "inverter_kw": ps.get("inverter_kw"),
        "total_cost": ps.get("total_cost"),
        "subsidy": ps.get("subsidy"),
        "completed_at": _completed_on(p),
        "installation_date": p.get("installation_date"),
        "commissioning_date": p.get("commissioning_date"),
        "till_date": compute_till_date_metrics(p, derived),
        "image_url": image_url,
        "metrics": derived,
        "notes": p.get("notes", ""),
    }


@router.get("/projects")
async def get_projects(request: Request, status: Optional[str] = None, location_id: Optional[str] = None):
    user = await get_current_user(request)
    
    query = {"deleted_at": {"$exists": False}}  # Exclude soft-deleted projects
    
    # Staff can only see their own projects
    if user["role"] == "staff":
        query["created_by"] = user["id"]
    
    if status:
        query["status"] = status

    loc_filter = location_scope_filter(user, location_id)
    if loc_filter:
        query.update(loc_filter)
    
    projects = await db.projects.find(query).sort("created_at", -1).to_list(None)
    paid = await paid_by_project(db, [str(p["_id"]) for p in projects if p.get("status") in WON])
    
    return [
        {
            "id": str(p["_id"]),
            "price": project_price(p),
            "net_cost": project_net_cost(p),
            "received": round(sum((paid.get(str(p["_id"])) or {}).values()), 2),
            "deletion_requested": bool(p.get("deletion_requested")),
            "reference_number": p.get("reference_number", f"SCR-{str(p['_id'])[-6:].upper()}"),
            "customer": p["customer"],
            "location": p["location"],
            "status": p["status"],
            "cost_estimation": p.get("cost_estimation", {}),
            "created_by": p.get("created_by"),
            "created_by_name": p.get("created_by_name", "Unknown"),
            "created_at": p["created_at"],
            "updated_at": p["updated_at"],
            "location_id": p.get("location_id"),
            "system_size_kw": project_kw(p) or None,
            "project_date": _project_date_of(p),
        }
        for p in projects
    ]


@router.get("/projects/{project_id}/inverter-password")
async def get_inverter_password(project_id: str, request: Request):
    """The customer's inverter-app password for this project — shown on request and recorded in the activity log."""
    user = await get_current_user(request)
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}}, {"created_by": 1, "inverter_login": 1, "reference_number": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if user["role"] != "admin" and not await check_module_permission(user, "module_projects", "view"):
        raise HTTPException(status_code=403, detail="Your role can’t open projects. An admin can change this in Settings → Permissions.")
    if user["role"] == "staff" and project.get("created_by") != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    pwd = (project.get("inverter_login") or {}).get("password") or ""
    if not pwd:
        raise HTTPException(status_code=404, detail="No inverter password saved for this project")
    await create_audit_log(user["id"], user["name"], "inverter_password_viewed", "project", project_id, None, {"reference": project.get("reference_number")})
    return {"password": pwd}


@router.get("/projects/{project_id}")
async def get_project(project_id: str, request: Request):
    user = await get_current_user(request)
    
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Staff can only see their own projects
    if user["role"] == "staff" and project["created_by"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Get deletion request if exists
    deletion_request = None
    if project.get("deletion_requested") or project["status"] == "deletion_requested":
        dr = await db.deletion_requests.find_one({"project_id": project_id, "status": "pending"})
        if dr:
            deletion_request = {
                "id": str(dr["_id"]),
                "requested_by": dr["requested_by_name"],
                "reason": dr["reason"],
                "requested_at": dr["requested_at"]
            }
    
    return {
        "id": str(project["_id"]),
        "reference_number": project.get("reference_number", f"SCR-{str(project['_id'])[-6:].upper()}"),
        "customer": project.get("customer") or {},
        "location": project.get("location") or {},
        "electrical": project.get("electrical") or {},
        "solar_system": project.get("solar_system") or {},
        "mounting": project.get("mounting") or {},
        "additional": project.get("additional") or {},
        "selected_items": project.get("selected_items", []),
        "manual_costs": project.get("manual_costs", []),
        "site_images": project.get("site_images", []),
        "drive_folder_name": project.get("drive_folder_name", ""),
        "drive_folder_link": project.get("drive_folder_link", ""),
        "drive_folder_id": project.get("drive_folder_id", ""),
        "project_date": _project_date_of(project),
        "site_photos": project.get("site_photos") or {},
        "site_photos_drive": project.get("site_photos_drive") or {},
        "site_photos_summary": _site_photos_summary(project.get("site_photos")),
        "site_measurements": project.get("site_measurements", {}),
        "custom_fields": project.get("custom_fields", {}),
        "solar_report": project.get("solar_report"),
        "calculation_snapshot": project.get("calculation_snapshot"),
        "terms_id": project.get("terms_id"),
        "invoice_terms_id": project.get("invoice_terms_id"),
        "amc_interest": project.get("amc_interest"),
        "team_ids": project.get("team_ids", []),
        "reference_project_id": project.get("reference_project_id"),
        "installation_date": project.get("installation_date"),
        "commissioning_date": project.get("commissioning_date"),
        "notes": (project.get("notes") if project.get("notes") is not None else (project.get("additional", {}) or {}).get("shadow_analysis_notes") or ""),
        "notes_history": project.get("notes_history", []),
        "completion_media": project.get("completion_media", []),
        "completion_drive_link": project.get("completion_drive_link", ""),
        # the password itself is sent only on request (GET …/inverter-password), and every look is logged
        "inverter_login": {**{k: v for k, v in (project.get("inverter_login") or {}).items() if k != "password"},
                           "has_password": bool((project.get("inverter_login") or {}).get("password"))},
        "customer_feedback": project.get("customer_feedback"),
        "status": project.get("status") or "draft",
        "cost_estimation": project.get("cost_estimation", {}),
        "price": project_price(project),
        "net_cost": project_net_cost(project),
        "price_problems": price_problems(project),
        "subsidy_paid_to": "company" if subsidy_paid_to_us(project) else "customer",
        "invoice_number": project.get("invoice_number"),
        "status_history": project.get("status_history", []),
        "reapproval_reason": project.get("reapproval_reason"),
        "created_by": project["created_by"],
        "created_by_name": project.get("created_by_name", "Unknown"),
        "created_at": project.get("created_at"),
        "updated_at": project.get("updated_at") or project.get("created_at"),
        "approved_by": project.get("approved_by"),
        "approved_at": project.get("approved_at"),
        "won_on": won_day(project) if project.get("status") in WON else None,
        "completed_at": project.get("completed_at"),
        "rejection_reason": project.get("rejection_reason"),
        "margin_added_by": project.get("margin_added_by"),
        "deletion_request": deletion_request
    }


# what can still change after handover (documents, dates and notes — never the price or the scope)
_ALWAYS = {"notes"}
_PAPERS = {"terms_id", "invoice_terms_id"}
_AFTER_HANDOVER = _ALWAYS | _PAPERS | {"installation_date", "commissioning_date", "site_photos", "site_images", "drive_folder_name", "drive_folder_link", "drive_folder_id", "subsidy_paid_to", "location_id"}


@router.put("/projects/{project_id}")
async def update_project(project_id: str, updates: ProjectUpdate, request: Request):
    """Save changes. A rejected quotation that is corrected becomes a draft again. When the price or the scope of an approved
    order changes, it goes back for approval — unless the person changing it may approve quotations. The status itself changes
    only through submit / approve / reject / complete / status."""
    user = await get_current_user(request)
    project = await project_status.find(db, project_id)
    st = project.get("status") or "draft"
    if updates.status and updates.status != st:          # it used to be dropped in silence: the caller was told "saved" and nothing had changed
        raise HTTPException(status_code=400, detail="The status can't be changed here. Submit, approve, reject or complete the project instead.")
    given = {k for k, v in updates.model_dump(exclude_unset=True).items() if v is not None and k != "status"}
    if updates.customer:
        if "gstin" not in updates.customer.model_fields_set:        # a caller that doesn't know the field must not wipe it
            updates.customer.gstin = (project.get("customer") or {}).get("gstin")
        elif (updates.customer.gstin or "") != ((project.get("customer") or {}).get("gstin") or ""):
            _check_customer(updates.customer)

    if user["role"] == "staff":
        if project["created_by"] != user["id"]:
            raise HTTPException(status_code=403, detail="Access denied")
        if st not in ("draft", "rejected") and not given <= _ALWAYS:
            raise HTTPException(status_code=400, detail="Can only edit draft projects. This one is " + project_status.LABEL.get(st, st).lower())
    elif st == "completed" and not given <= _AFTER_HANDOVER:
        raise HTTPException(status_code=400, detail="This project is completed. Dates, photos, terms and notes can still change; to change the price or the system, set it back to Approved first.")
    elif st not in ("draft", "submitted", "approved", "rejected", "completed") and not given <= _ALWAYS | _PAPERS:
        raise HTTPException(status_code=400, detail=f"A project that is {st.replace('_', ' ')} can't be edited")

    update_data: Dict[str, Any] = {"updated_at": now_iso()}
    if updates.location_id and updates.location_id != project.get("location_id"):
        if user["role"] == "staff" or not location_allowed(user, updates.location_id) or not await db.locations.find_one({"_id": oid(updates.location_id, "Branch"), "active": {"$ne": False}}, {"_id": 1}):
            raise HTTPException(status_code=403, detail="Only a manager moves a project to another of their branches")
        update_data["location_id"] = updates.location_id
    for part in ("customer", "location", "electrical", "solar_system", "mounting", "additional"):
        if getattr(updates, part):
            update_data[part] = getattr(updates, part).model_dump()
    for k in ("site_images", "drive_folder_name", "drive_folder_link", "drive_folder_id", "site_measurements", "custom_fields", "solar_report", "calculation_snapshot", "notes", "subsidy_paid_to"):
        if getattr(updates, k) is not None:
            update_data[k] = getattr(updates, k)
    for k in ("terms_id", "invoice_terms_id", "reference_project_id", "installation_date", "commissioning_date"):     # "" clears it
        if getattr(updates, k) is not None:
            update_data[k] = getattr(updates, k) or None
    if "terms_id" in update_data and update_data["terms_id"] != project.get("terms_id"):
        update_data["terms_auto"] = False          # chosen by hand
    if update_data.get("installation_date") and update_data.get("commissioning_date") and update_data["commissioning_date"] < update_data["installation_date"]:
        raise HTTPException(status_code=400, detail="The commissioning date can't be before the installation date")
    if updates.site_photos is not None:
        # Keeps the stored record (incl. Drive copy state) for photos already on the project
        update_data["site_photos"], update_data["site_photos_pending"] = await _normalise_site_photos(db, updates.site_photos, project.get("site_photos"))
    if updates.project_date is not None and _project_date(updates.project_date):
        update_data["project_date"] = _project_date(updates.project_date)
    if updates.selected_items is not None:
        update_data["selected_items"] = [_with_line_id(si.model_dump()) for si in updates.selected_items]
    if updates.manual_costs is not None:
        update_data["manual_costs"] = [mc.model_dump() for mc in updates.manual_costs]

    # Recalculate cost if items changed
    if "selected_items" in update_data or "manual_costs" in update_data or "custom_fields" in update_data:
        update_data["cost_estimation"] = await build_cost_estimation(update_data.get("selected_items", project.get("selected_items", [])), update_data.get("manual_costs", project.get("manual_costs", [])),
                                                                     update_data.get("custom_fields", project.get("custom_fields")))
        await project_status.check_invoiced(db, project, update_data["cost_estimation"])

    changes = project_status.what_changed(project, {**project, **update_data})
    note = None
    if st == "approved" and changes:
        if not await has_option(user, "can_approve_quotation"):
            update_data.update({"status": "submitted", "submitted_at": update_data["updated_at"], "reapproval_reason": f"Changed after approval: {', '.join(changes)}"})
        note = {"from": st, "to": update_data.get("status", st), "at": update_data["updated_at"], "by": user["name"], "reason": f"Changed after approval: {', '.join(changes)}"}
    elif st == "rejected" and given - _ALWAYS - _PAPERS:
        update_data["status"] = "draft"
        note = {"from": st, "to": "draft", "at": update_data["updated_at"], "by": user["name"], "reason": "Corrected after it was rejected"}

    r = await db.projects.update_one({"_id": project["_id"], "status": project.get("status")}, {"$set": update_data, **({"$push": {"status_history": note}} if note else {})})
    if r.matched_count == 0:
        raise HTTPException(status_code=409, detail="Someone else just changed this project's status. Reload the page and save again")
    await create_audit_log(user["id"], user["name"], "update", "project", project_id, {"price": project_price(project), "status": st} if changes else None,
                           {"changed": changes or sorted(given), **({"price": project_price({**project, **update_data})} if changes else {})})
    if update_data.get("site_photos_pending"):
        features.drive_sync.schedule(project_id)
    if "location_id" in update_data:          # what was spent for its site goes along
        await db.account_entries.update_many({"project_id": project_id}, {"$set": {"location_id": update_data["location_id"]}})
    return {"message": "Saved. The change needs approval again" if update_data.get("status") == "submitted" else "Project updated successfully", "status": update_data.get("status", st), "changes": changes}


@router.post("/projects/{project_id}/notes")
async def append_project_note(project_id: str, payload: ProjectNoteAppend, request: Request):
    """Append a timestamped note entry to the project's notes_history.
    Allowed for any project status — including completed — so the team can keep
    adding service / handover / follow-up updates after delivery."""
    user = await get_current_user(request)
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    # Staff may only append to their own projects; admin/manager can touch any
    if user["role"] == "staff" and project["created_by"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Note text is required")
    entry = {
        "id": str(ObjectId()),
        "text": text,
        "author_id": user["id"],
        "author_name": user["name"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$push": {"notes_history": entry},
         "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    await create_audit_log(user["id"], user["name"], "append_note", "project", project_id, None, {"len": len(text)})
    return {"message": "Note appended", "entry": entry}


async def _json(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


@router.post("/projects/{project_id}/submit")
async def submit_project(project_id: str, request: Request):
    user = await get_current_user(request)
    project = await project_status.find(db, project_id)
    if user["role"] == "staff" and project["created_by"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    if project["status"] not in ("draft", "rejected"):
        raise HTTPException(status_code=400, detail="Only draft projects can be submitted")
    await project_status.move(db, user, project, "submitted")
    await create_audit_log(user["id"], user["name"], "submit", "project", project_id)
    return {"message": "Project submitted for review", "price_problems": price_problems(project)}


@router.post("/projects/{project_id}/approve")
async def approve_project(project_id: str, request: Request):
    """Say yes to a quotation. One without a price, or with a line that has no GST rate, is sent back to be corrected; an admin
    can approve it anyway ({"anyway": true})."""
    user = await require_role("admin", "manager")(request)
    project = await project_status.find(db, project_id)
    if project["status"] != "submitted":
        raise HTTPException(status_code=400, detail="Only submitted projects can be approved")
    await project_status.move(db, user, project, "approved", anyway=bool((await _json(request)).get("anyway")))
    await create_audit_log(user["id"], user["name"], "approve", "project", project_id, None, {"price": project_price(project)})
    return {"message": "Project approved"}


@router.post("/projects/{project_id}/reject")
async def reject_project(project_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    reason = str((await _json(request)).get("reason") or "").strip()[:500] or "No reason provided"
    project = await project_status.find(db, project_id)
    if project["status"] != "submitted":
        raise HTTPException(status_code=400, detail="Only submitted projects can be rejected")
    await project_status.move(db, user, project, "rejected", reason)
    await create_audit_log(user["id"], user["name"], "reject", "project", project_id, None, {"reason": reason})
    return {"message": "Project rejected"}


@router.post("/projects/{project_id}/complete")
async def complete_project(project_id: str, request: Request):
    user = await require_role("admin", "manager")(request)

    try:
        body = await request.json()
    except Exception:
        body = {}

    # New schema: completion_drive_link + inverter_login (manual entry).
    # completion_media kept for backward-compat.
    completion_media = body.get("completion_media", [])
    completion_drive_link = (body.get("completion_drive_link") or "").strip()
    inverter_login = body.get("inverter_login") or {}
    customer_feedback = body.get("customer_feedback", "")

    # At least one proof of completion: drive link OR legacy media
    if not completion_drive_link and (not completion_media or len(completion_media) == 0):
        raise HTTPException(status_code=400, detail="Completion Drive link is required")
    # Validate drive link format if provided
    if completion_drive_link and not (completion_drive_link.startswith("http://") or completion_drive_link.startswith("https://")):
        raise HTTPException(status_code=400, detail="Completion Drive link must be a valid URL")
    # inverter_login must be a dict if provided
    if inverter_login and not isinstance(inverter_login, dict):
        raise HTTPException(status_code=400, detail="inverter_login must be an object")

    project = await project_status.find(db, project_id)
    if project["status"] != "approved":
        raise HTTPException(status_code=400, detail="Only approved projects can be completed")

    update_doc = {
        "completion_media": completion_media,
        "completion_drive_link": completion_drive_link,
        "inverter_login": {
            "url": (inverter_login.get("url") or "").strip(),
            "username": (inverter_login.get("username") or "").strip(),
            "password": (inverter_login.get("password") or "").strip(),
            "notes": (inverter_login.get("notes") or "").strip(),
        } if inverter_login else {},
        "customer_feedback": customer_feedback,
    }
    if body.get("commissioning_date"):
        update_doc["commissioning_date"] = str(body["commissioning_date"])[:10]
    await project_status.move(db, user, project, "completed", extra=update_doc)
    await create_audit_log(user["id"], user["name"], "complete", "project", project_id)
    return {"message": "Project marked as completed"}


@router.put("/projects/{project_id}/reference")
async def update_reference_number(project_id: str, request: Request):
    """Update project reference number (Admin/Manager only)"""
    current_user = await require_role("admin", "manager")(request)
    body = await request.json()
    ref = body.get("reference_number", "").strip()
    if not ref:
        raise HTTPException(status_code=400, detail="Reference number is required")
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$set": {"reference_number": ref, "updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    await create_audit_log(current_user["id"], current_user["name"], "update", "project_reference", project_id, None, {"reference_number": ref})
    return {"message": "Reference number updated", "reference_number": ref}


@router.put("/projects/{project_id}/status")
async def update_project_status(project_id: str, request: Request):
    """Manually change project status (Admin/Manager only)"""
    current_user = await require_role("admin", "manager")(request)
    body = await _json(request)
    project = await project_status.find(db, project_id)
    new_status, reason = str(body.get("status") or "").strip(), str(body.get("reason") or "").strip()[:500]
    await project_status.move(db, current_user, project, new_status, reason, anyway=bool(body.get("anyway")))
    await create_audit_log(current_user["id"], current_user["name"], "update", "project_status", project_id, {"status": project["status"]}, {"status": new_status}, reason or None)
    return {"message": f"Status changed to {new_status}", "status": new_status}


@router.get("/projects/{project_id}/gallery")
async def project_gallery(project_id: str):
    """The site photos behind the QR code on the PDF. Anyone with the link can open it, so every word from the project is escaped."""
    from html import escape
    project = await db.projects.find_one({"_id": oid(project_id, "Project"), "deleted_at": {"$exists": False}}, {"site_images": 1, "completion_media": 1, "customer.name": 1, "reference_number": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    site_images, media = [u for u in project.get("site_images") or [] if isinstance(u, str)], [m for m in project.get("completion_media") or [] if isinstance(m, dict)]
    customer_name = escape(str((project.get("customer") or {}).get("name") or "Project"))
    ref = escape(str(project.get("reference_number") or f"SCR-{str(project['_id'])[-6:].upper()}"))
    picture = lambda src, alt: f'<div style="break-inside:avoid;margin-bottom:12px;"><img src="{escape(src)}" alt="{escape(alt)}" style="width:100%;border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,.1);" loading="lazy" /></div>'  # noqa: E731
    img_tags = "".join(picture(u, f"Site photo {i + 1}") for i, u in enumerate(site_images))
    media_tags = ""
    for m in media:
        url, ct = f"/api/files/{m.get('storage_path') or ''}", str(m.get("content_type") or "")
        if ct.startswith("video/"):
            media_tags += f'<div style="break-inside:avoid;margin-bottom:12px;"><video controls style="width:100%;border-radius:8px;" preload="metadata"><source src="{escape(url)}" type="{escape(ct)}"></video></div>'
        elif ct.startswith("image/"):
            media_tags += picture(url, str(m.get("filename") or "Photo"))

    html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{customer_name} - Site Gallery</title>
    <style>*{{margin:0;padding:0;box-sizing:border-box}}body{{font-family:system-ui,sans-serif;background:#f8fafc;color:#1e293b;padding:24px;max-width:900px;margin:0 auto}}
    h1{{font-size:1.5rem;margin-bottom:4px}}h2{{font-size:1.1rem;color:#475569;margin:24px 0 12px;border-bottom:2px solid #e2e8f0;padding-bottom:6px}}
    .ref{{color:#64748b;font-size:.9rem;margin-bottom:20px}}.grid{{columns:2;column-gap:16px}}@media(max-width:600px){{.grid{{columns:1}}}}</style></head>
    <body><h1>{customer_name}</h1><p class="ref">{ref} &bull; Sensoper Controls &amp; Renewables</p>"""
    
    if img_tags:
        html += f'<h2>Site Images ({len(site_images)})</h2><div class="grid">{img_tags}</div>'
    if media_tags:
        html += f'<h2>Completion Media</h2><div class="grid">{media_tags}</div>'
    if not img_tags and not media_tags:
        html += '<p style="text-align:center;padding:40px;color:#94a3b8;">No images available for this project.</p>'
    
    html += '</body></html>'
    return HTMLResponse(content=html)
