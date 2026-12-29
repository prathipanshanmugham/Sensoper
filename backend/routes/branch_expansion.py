"""Where to open the next branch."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core import db, get_current_user, require_role, role_ok
from dates import add_months, now_iso, today_ist
from expansion import DEFAULT_EXPANSION_CONFIG, compute_district_scores, simulate_breakeven as _simulate_be
from money import dues
from project_numbers import FIELDS

router = APIRouter()


async def _get_expansion_config():
    doc = await db.expansion_config.find_one({"_id": "singleton"})
    if not doc:
        await db.expansion_config.insert_one(dict(DEFAULT_EXPANSION_CONFIG))
        return dict(DEFAULT_EXPANSION_CONFIG)
    return doc


async def _districts(months: int) -> Dict[str, Any]:
    """Every district, from the company's own branches (Settings → Locations) — there used to be a second list only this page read."""
    start = add_months(today_ist(), -months).isoformat() if months else None
    return compute_district_scores(
        await db.projects.find({"deleted_at": {"$exists": False}}, {**FIELDS, "custom_fields.proposed_solution.pump_hp": 1}).to_list(None), await dues(db),
        await db.brand_returns.find({}, {"project_id": 1}).to_list(None), await db.locations.find({"active": {"$ne": False}}).to_list(None), await _get_expansion_config(),
        await db.website_leads.find({"merged_into": {"$exists": False}}, {"district": 1, "created_at": 1}).to_list(None), start)


@router.get("/expansion/overview")
async def expansion_overview(request: Request, state: Optional[str] = None, months: int = 0):
    """months: 0 = everything so far, 12 = the last year …"""
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Expansion module is admin/manager only")
    result = await _districts(max(0, min(months, 120)))
    if state:
        result["districts"] = [d for d in result["districts"] if d["state"] == state]
    return result


@router.get("/expansion/district/{district}")
async def expansion_district(district: str, request: Request, months: int = 0):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Forbidden")
    match = next((d for d in (await _districts(max(0, min(months, 120))))["districts"] if d["district"].lower() == district.lower()), None)
    if not match:
        raise HTTPException(status_code=404, detail="District not found")
    return match


class BreakEvenSimRequest(BaseModel):
    district: Optional[str] = None
    monthly_run_rate: float = 0
    monthly_branch_cost: float = 250000
    setup_capex: float = 1500000
    target_margin_pct: float = 20
    current_monthly_projects: float = 0
    current_avg_ticket: float = 300000


@router.post("/expansion/simulate")
async def expansion_simulate(payload: BreakEvenSimRequest, request: Request):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Forbidden")
    return _simulate_be(
        monthly_run_rate=payload.monthly_run_rate,
        target_margin_pct=payload.target_margin_pct,
        monthly_branch_cost=payload.monthly_branch_cost,
        setup_capex=payload.setup_capex,
        current_monthly_projects=payload.current_monthly_projects,
        current_avg_ticket=payload.current_avg_ticket,
    )


@router.get("/expansion/config")
async def expansion_get_config(request: Request):
    await get_current_user(request)
    cfg = await _get_expansion_config()
    cfg.pop("_id", None)
    return cfg


@router.put("/expansion/config")
async def expansion_update_config(payload: Dict[str, Any], request: Request):
    await require_role("admin")(request)
    payload.pop("_id", None)
    payload["updated_at"] = now_iso()
    await db.expansion_config.update_one({"_id": "singleton"}, {"$set": payload}, upsert=True)
    doc = await db.expansion_config.find_one({"_id": "singleton"})
    doc.pop("_id", None)
    return doc


@router.get("/expansion/branches")
async def list_branches(request: Request):
    """The company's branches, as kept in Settings → Locations (add a branch or its map position there)."""
    await get_current_user(request)
    docs = await db.locations.find({"active": {"$ne": False}}).sort("name", 1).to_list(None)
    return [{"id": str(d["_id"]), **{k: d.get(k) for k in ("name", "code", "type", "district", "state", "latitude", "longitude")}} for d in docs]
