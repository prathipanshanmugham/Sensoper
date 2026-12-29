"""For the owner: what each branch earns, what each person did, and the summary of the day."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import branch_profit
import daily_summary
import performance
from ceo_report import period_range
from core import check_module_permission, create_audit_log, db, get_current_user, require_role
from dates import to_day, today_ist
from guard import oid
from locations import location_allowed, location_scope_filter

router = APIRouter()


class SummaryIn(BaseModel):
    on: Optional[bool] = None
    hour: Optional[str] = Field(None, max_length=5)          # "20:30"
    phones: Optional[List[str]] = None                       # who gets it on WhatsApp, when the company's number is linked


# ───────────── branches ─────────────
@router.get("/branch-profit")
async def branches(request: Request, period: str = "this_fy", start: Optional[str] = None, end: Optional[str] = None):
    """Sales, cost, running costs and what is left, branch by branch."""
    user = await get_current_user(request)
    p = period_range(period, start, end)
    only = None if user["role"] == "admin" else [str(x) for x in user.get("location_ids") or []] or None
    return {"period": p, **await branch_profit.work_out(db, p["start"], p["end"], only)}


# ───────────── people ─────────────
@router.get("/performance")
async def team(request: Request, period: str = "this_month", start: Optional[str] = None, end: Optional[str] = None, location_id: Optional[str] = None):
    """What each person sold, visited, finished and sent in the period."""
    user = await get_current_user(request)
    p, loc = period_range(period, start, end), location_scope_filter(user, location_id)
    rows = await performance.people(db, loc, p["start"], p["end"])
    if user["role"] != "admin" and user.get("location_ids"):
        rows = [x for x in rows if not x["branches"] or set(x["branches"]) & set(user["location_ids"])]
    if location_id:
        rows = [x for x in rows if location_id in (*x["branches"], x["home"]) or any(x[k] for k in ("sales", "installs", "visits", "calls", "quotes"))]
    total = performance.totals(rows, await performance.finished(db, loc, p["start"], p["end"]))
    return {"period": p, "rows": [{k: v for k, v in x.items() if k not in ("list", "done", "home")} for x in rows], "total": total}


@router.get("/performance/{user_id}")
async def person(user_id: str, request: Request, period: str = "this_month", start: Optional[str] = None, end: Optional[str] = None):
    """One person: the figures, what they did, and their last six months. Everyone may see their own."""
    user = await get_current_user(request)
    target = await db.users.find_one({"_id": oid(user_id, "This person")})
    if not target:
        raise HTTPException(status_code=404, detail="This person was not found")
    if user_id != user["id"]:
        if user["role"] != "admin" and not await check_module_permission(user, "module_reports", "view"):
            raise HTTPException(status_code=403, detail="You can only see your own figures")
        ids = target.get("location_ids") or []
        if ids and not any(location_allowed(user, x) for x in ids):
            raise HTTPException(status_code=403, detail="This person works at another branch")
    p = period_range(period, start, end)
    rows = await performance.people(db, {}, p["start"], p["end"], user_id)
    if not rows:
        raise HTTPException(status_code=404, detail="Nothing is known about this person")
    return {"period": p, **{k: v for k, v in rows[0].items() if k not in ("done", "home")}, "list": rows[0]["list"][:200], "months": await performance.months(db, user_id)}


# ───────────── the day ─────────────
async def _may(request: Request) -> Dict[str, Any]:
    user = await get_current_user(request)
    if user["role"] != "admin" and not await check_module_permission(user, "module_ceo_dashboard", "view"):
        raise HTTPException(status_code=403, detail="The daily summary is for owners and managers")
    if user["role"] != "admin" and user.get("location_ids"):
        raise HTTPException(status_code=403, detail="The daily summary is about the whole company. Your branch is in the CEO report")
    return user


@router.get("/daily-summary")
async def day(request: Request, date: Optional[str] = None):
    """One day: revenue, money received, spending and profit, and what needs a look. Today is worked out now; an earlier day as it was
    kept that evening, or worked out from the records when nothing was kept."""
    await _may(request)
    d = to_day(date) if date else today_ist()
    if not d or d > today_ist():
        raise HTTPException(status_code=400, detail="Pick today or an earlier day")
    out = await daily_summary.of(db, d)
    s = await daily_summary.settings(db)
    return {**out, "settings": s, "days": await daily_summary.last_days(db)}


@router.post("/daily-summary/{date}/again")
async def again(date: str, request: Request):
    """Works an earlier day out once more, for what was entered late."""
    await _may(request)
    d = to_day(date)
    if not d or d > today_ist():
        raise HTTPException(status_code=400, detail="Pick today or an earlier day")
    await daily_summary.keep(db, d)
    return await daily_summary.of(db, d)


@router.put("/daily-summary/settings")
async def set_summary(body: SummaryIn, request: Request):
    user = await require_role("admin")(request)
    before = await daily_summary.settings(db)
    after = await daily_summary.save_settings(db, body.model_dump(exclude_unset=True))
    await create_audit_log(user["id"], user.get("name", ""), "update", "daily_summary", "main", before, after)
    return after
