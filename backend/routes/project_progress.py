"""Material used on a project, how complete its record is, and its report."""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

import consumption
from core import check_module_permission, db, get_current_user, project_in_scope
from models import MaterialUsageCreate
from money import pay_day
from money_moves import project_money
from project_numbers import price_problems, project_price
from site_photos import summarise as _site_photos_summary

router = APIRouter()


# ================== MATERIAL USAGE LOGS ==================

@router.post("/material-usage")
async def create_material_usage(usage: MaterialUsageCreate, request: Request):
    user = await get_current_user(request)
    if not await project_in_scope(user, usage.project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    if min(usage.estimated_qty, usage.actual_qty, usage.wastage) < 0:
        raise HTTPException(status_code=400, detail="Quantities can't be negative")
    doc = {
        "project_id": usage.project_id,
        "item_name": usage.item_name,
        "estimated_qty": usage.estimated_qty,
        "actual_qty": usage.actual_qty,
        "wastage": usage.wastage,
        "variance": usage.actual_qty - usage.estimated_qty,
        "notes": usage.notes,
        "logged_by": user["id"],
        "logged_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.material_usage_logs.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Usage logged"}


@router.get("/material-usage/project/{project_id}")
async def get_project_material_usage(project_id: str, request: Request):
    await get_current_user(request)
    logs = await db.material_usage_logs.find({"project_id": project_id}).sort("created_at", -1).to_list(200)
    for l in logs:
        l["id"] = str(l.pop("_id"))
    return logs


@router.get("/projects/{project_id}/material-use")
async def material_use(project_id: str, request: Request):
    """What the quotation needs of each material against what the job took. Rupees only for those who may see costs."""
    user = await get_current_user(request)
    project = await project_in_scope(user, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    got = (await consumption.of_projects(db, [project]))[project_id]
    if user["role"] != "admin" and not await check_module_permission(user, "module_pricelist", "view"):
        hide = lambda r: {k: v for k, v in r.items() if k != "unit_cost" and not k.endswith("_value")}  # noqa: E731
        got = {**{k: v for k, v in got.items() if k not in ("estimated", "actual", "over", "damaged", "missing", "at_site")}, "rows": [{**hide(r), **({"items": [hide(x) for x in r["items"]]} if r["lump"] else {})} for r in got["rows"]], "hidden": True}
    return got


# ================== DATA COMPLETENESS ==================

@router.get("/projects/{project_id}/completeness")
async def get_project_completeness(project_id: str, request: Request):
    """How much of a project's record is filled in, out of 100."""
    user = await get_current_user(request)
    project = await project_in_scope(user, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    cust, loc, elec = (project.get(k) or {} for k in ("customer", "location", "electrical"))
    updates = await db.daily_updates.count_documents({"project_id": project_id}) + await db.site_diaries.count_documents({"project_id": project_id})
    parts = {
        "customer_details": (20, bool(cust.get("name") and cust.get("phone") and cust.get("address"))),
        "site_data": (20, bool(loc.get("address") or (loc.get("latitude") and loc.get("longitude")))),
        "electrical_data": (15, bool(elec.get("sanction_load_kw") and elec.get("monthly_consumption_units"))),
        "costing": (20, project_price(project) > 0 and not price_problems(project)),
        "site_docs": (10, bool(project.get("drive_folder_link")) or _site_photos_summary(project.get("site_photos"))["photos"] > 0),
        "daily_updates": (15, updates > 0),
    }
    return {"score": sum(n for n, ok in parts.values() if ok), "checks": {k: ok for k, (_, ok) in parts.items()}, "update_count": updates}


# ================== PROJECT REPORT (Per-Project Download) ==================

@router.get("/projects/{project_id}/report")
async def get_project_report(project_id: str, request: Request):
    """Everything about one project for its download, with the money worked out like the project page does."""
    user = await get_current_user(request)
    project = await project_in_scope(user, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    clean = lambda d: {**{k: v for k, v in d.items() if k != "_id"}, "id": str(d["_id"])}  # noqa: E731
    payments = [{**clean(p), "paid_on": pay_day(p)} for p in await db.payments.find({"project_id": project_id, "voided": {"$ne": True}}).to_list(None)]
    material_logs = [clean(m) for m in await db.material_usage_logs.find({"project_id": project_id}).to_list(None)]
    updates = [clean(u) for u in await db.daily_updates.find({"project_id": project_id}).sort("created_at", -1).to_list(None)]
    m = await project_money(db, project)
    return {
        "project": {"id": project_id, "ref": project.get("reference_number", ""), **{k: project.get(k) or {} for k in ("customer", "location", "electrical", "solar_system", "cost_estimation", "site_measurements")},
                    "status": project.get("status", ""), "selected_items": project.get("selected_items", []), "manual_costs": project.get("manual_costs", []), "created_at": project.get("created_at", ""), "updated_at": project.get("updated_at", "")},
        "payments": sorted(payments, key=lambda p: p["paid_on"], reverse=True),
        "price": m["price"],
        "total_paid": m["received"],
        "balance": m["due"],
        "payment_status": "Pending" if m["received"] <= 0 else "Paid" if m["due"] < 1 else "Partial",
        "material_usage": material_logs,
        "daily_updates": updates,
    }
