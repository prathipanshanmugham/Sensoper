"""A project's real cost and profit (project_costs.py), and the money spent for its site."""

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import project_costs
from core import check_module_permission, create_audit_log, db, get_current_user, project_in_scope, require_role
from project_numbers import _f

router = APIRouter()


class CostSettings(BaseModel):
    own_day_cost: Optional[float] = None          # what one day of one of our own people costs; 0 = don't count it


async def _day_cost() -> float:
    return _f((await db.pricing_config.find_one({"key": "defaults"}, {"own_day_cost": 1}) or {}).get("own_day_cost"))


@router.get("/projects/{project_id}/actual-cost")
async def actual_cost(project_id: str, request: Request):
    """Quoted against actual, part by part, with every line behind it, and the profit (admins)."""
    user = await get_current_user(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Profit data is restricted to admin accounts")
    project = await project_in_scope(user, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return {**(await project_costs.of_projects(db, [project]))[project_id], "status": project.get("status"), "own_day_cost": await _day_cost()}


@router.get("/projects/{project_id}/site-costs")
async def site_costs(project_id: str, request: Request):
    """The money entered in Accounts for this project: transport, labour, fees … (without the profit)."""
    user = await get_current_user(request)
    if not await check_module_permission(user, "module_credits", "view"):
        raise HTTPException(status_code=403, detail="You can't see the accounts")
    project = await project_in_scope(user, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    rows = []
    async for e in db.account_entries.find({"project_id": project_id}).sort([("entry_date", -1), ("created_at", -1)]):
        kind = project_costs.clean_type(e.get("cost_type"), e.get("description"))
        rows.append({"id": str(e["_id"]), "day": e.get("entry_date"), "what": e.get("description") or "", "amount": round(_f(e.get("amount")), 2), "cost_type": kind, "type_label": project_costs.COST_TYPES[kind][0], "paid_by": e.get("paid_by"),
                     "by": e.get("entered_by") or ""})
    return {"rows": rows, "total": round(sum(r["amount"] for r in rows), 2)}


@router.put("/project-costs/settings")
async def set_costs(body: CostSettings, request: Request):
    user = await require_role("admin")(request)
    if body.own_day_cost is None or not 0 <= body.own_day_cost <= 100000:
        raise HTTPException(status_code=400, detail="Enter what one day of one person costs, or 0 to leave it out")
    before = await _day_cost()
    await db.pricing_config.update_one({"key": "defaults"}, {"$set": {"own_day_cost": round(body.own_day_cost, 2)}}, upsert=True)
    await create_audit_log(user["id"], user["name"], "update", "own_day_cost", "defaults", {"own_day_cost": before}, {"own_day_cost": body.own_day_cost})
    return {"own_day_cost": round(body.own_day_cost, 2)}
