"""The CEO report: the business on one page for a period — sales, money received, profit, cash, what customers owe,
the pipeline, projects, buying and stock — each with the period before for comparison, plus a 12-month trend and branches.

Every figure comes from the shared definitions (business_numbers, money, buying), so it matches the page it links to.

GET /api/reports/ceo?period=this_month|last_month|this_quarter|this_fy|last_fy|last_30|custom&start=&end=&location_id=
Dates are India dates. Money is rupees. Admins and managers (Settings → Permissions → CEO dashboard).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request

import money
from approvals_inbox import pending_count
from business_numbers import OPEN_LEADS, STREAMS, by_person, low_stock, pipeline, sold, stock_value, summary, total, win_rate
from buying import bought
from dashboard_target import resolve_target
from dates import between, fy_start, ist_day, months_back, today_ist
from locations import location_scope_filter
from project_numbers import FIELDS, WON, _f, installed_day, project_kw

LEAD_STAGES = [("new", "New"), ("contacted", "Called"), ("site_visit", "Site visit"), ("quoted", "Quote sent"), ("won", "Won")]


def period_range(period: str, start: Optional[str] = None, end: Optional[str] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """The period asked for and the one before it (same length, or the matching month/quarter/year)."""
    t = today or today_ist()
    if period == "custom":
        try:
            s, e = date.fromisoformat(str(start)[:10]), date.fromisoformat(str(end)[:10])
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Pick a start and an end date")
        if e < s:
            raise HTTPException(status_code=400, detail="The end date is before the start date")
        if (e - s).days > 3 * 366:
            raise HTTPException(status_code=400, detail="Pick at most three years")
        n = (e - s).days + 1
        ps, pe = s - timedelta(days=n), s - timedelta(days=1)
        label = f"{s.strftime('%d %b %Y')} – {e.strftime('%d %b %Y')}"
        prev_label = "the same number of days before"
    elif period == "last_month":
        e = t.replace(day=1) - timedelta(days=1)
        s = e.replace(day=1)
        pe = s - timedelta(days=1)
        ps = pe.replace(day=1)
        label, prev_label = s.strftime("%B %Y"), ps.strftime("%B %Y")
    elif period == "this_quarter":
        q0 = ((t.month - 4) % 12) // 3          # Indian FY quarters: Apr–Jun, Jul–Sep, Oct–Dec, Jan–Mar
        m = (4 + 3 * q0 - 1) % 12 + 1
        s = date(t.year if m <= t.month else t.year - 1, m, 1)
        e = t
        pm = (m - 4) % 12 + 1
        ps = date(s.year if pm < m else s.year - 1, pm, 1)
        pe = s - timedelta(days=1)
        label = f"Q{q0 + 1} so far ({s.strftime('%b')}–{t.strftime('%b %Y')})"
        prev_label = f"Q{(q0 - 1) % 4 + 1} ({ps.strftime('%b')}–{pe.strftime('%b %Y')})"
    elif period == "this_fy":
        s, e = fy_start(t), t
        ps, pe = date(s.year - 1, 4, 1), date(s.year - 1, 4, 1) + (t - s)
        label = f"FY {s.year % 100:02d}-{(s.year + 1) % 100:02d} so far"
        prev_label = f"the same days of FY {(s.year - 1) % 100:02d}-{s.year % 100:02d}"
    elif period == "last_fy":
        s = date(fy_start(t).year - 1, 4, 1)
        e = date(s.year + 1, 3, 31)
        ps, pe = date(s.year - 1, 4, 1), date(s.year, 3, 31)
        label, prev_label = f"FY {s.year % 100:02d}-{(s.year + 1) % 100:02d}", f"FY {ps.year % 100:02d}-{s.year % 100:02d}"
    elif period == "last_30":
        s, e = t - timedelta(days=29), t
        ps, pe = s - timedelta(days=30), s - timedelta(days=1)
        label, prev_label = "Last 30 days", "the 30 days before"
    else:   # this_month (default): month so far vs the same days of last month
        s, e = t.replace(day=1), t
        pe_full = s - timedelta(days=1)
        ps = pe_full.replace(day=1)
        pe = min(ps + (t - s), pe_full)
        label = t.strftime("%B %Y") + " so far"
        prev_label = f"the same days of {ps.strftime('%B')}"
        period = "this_month"
    return {"key": period, "start": s.isoformat(), "end": e.isoformat(), "label": label,
            "prev_start": ps.isoformat(), "prev_end": pe.isoformat(), "prev_label": prev_label}


def _r(v: float) -> float:
    return round(float(v or 0), 2)


def _pair(cur, prev, **more) -> Dict[str, Any]:
    return {"value": _r(cur), "prev": _r(prev), **more}


def _sum(rows: List[Dict[str, Any]], a: str, b: str) -> float:
    return sum(r["amount"] for r in rows if a <= r["day"] <= b)


async def _leads(db, loc, S, E, PS, PE) -> Dict[str, Any]:
    """New enquiries in the period, where the open ones stand today, and the ones won or lost in the period."""
    new = {"cur": 0, "prev": 0}
    stage = {k: {"count": 0, "value": 0.0} for k, _ in LEAD_STAGES}
    lost = 0
    async for x in db.website_leads.find({**loc, "merged_into": {"$exists": False}}, {"status": 1, "value": 1, "created_at": 1, "closed_at": 1}):
        day, st, closed = ist_day(x.get("created_at")), x.get("status") or "new", ist_day(x.get("closed_at"))
        new["cur"] += between(day, S, E)
        new["prev"] += between(day, PS, PE)
        if st in OPEN_LEADS or st == "won" and between(closed, S, E):
            stage[st]["count"] += 1
            stage[st]["value"] += _f(x.get("value"))
        elif st == "lost" and between(closed, S, E):
            lost += 1
    return {"new": new, "stage": stage, "lost": lost}


async def _checks(db, loc, now: Dict[str, Any], bank: Dict[str, Any], cash: Dict[str, Any], limits: List[Dict[str, Any]], today: date) -> List[Dict[str, str]]:
    """What would make these figures better, in one line each with where to fix it."""
    out = []
    if now["unknown"] > 0:
        out.append({"text": f"The cost isn't known for {money.money(now['unknown'])} of the sales in this period, so the profit leaves them out.", "link": "/dashboard/data-check"})
    if bank["counted"] is None:
        out.append({"text": "No bank balance has been entered yet. Enter it once and it keeps itself up to date.", "link": "/dashboard/credits"})
    if cash["amount"] < 0:
        out.append({"text": "Cash in hand is below zero. Count the cash again.", "link": "/dashboard/credits"})
    for x in limits:
        if not x["entered"]:
            out.append({"text": f"Nobody has entered how much of the {x['name']} overdraft is used, so its whole limit counts as used.", "link": f"/dashboard/loans?loan={x['id']}"})
        elif x["over_limit"]:
            out.append({"text": f"The {x['name']} overdraft is {money.money(-x['available'])} over its limit.", "link": f"/dashboard/loans?loan={x['id']}"})
    if not loc:
        untold = sum(1 for r in await money.outflows(db, {}, (today - timedelta(days=60)).isoformat()) if r["mode"] == "other")
        if untold:
            out.append({"text": (f"{untold} payments in the last 60 days don't say how they were paid, so cash and bank leave them out." if untold > 1
                                 else "One payment in the last 60 days doesn't say how it was paid, so cash and bank leave it out."), "link": "/dashboard/credits?section=out"})
    return out


async def build(db, user: Dict[str, Any], p: Dict[str, Any], location_id: Optional[str], health_config: Dict[str, Any]) -> Dict[str, Any]:
    loc = location_scope_filter(user, location_id)
    one_branch = loc.get("location_id") if isinstance(loc.get("location_id"), str) else None
    S, E, PS, PE, today = p["start"], p["end"], p["prev_start"], p["prev_end"], today_ist()
    months = months_back(E, 12)
    lo = min(PS, months[0] + "-01")

    projects = await db.projects.find({**loc, "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
    rows = await sold(db, loc, lo, None, projects)
    cur, prev = [r for r in rows if S <= r["day"] <= E], [r for r in rows if PS <= r["day"] <= PE]
    now, before = summary(cur), summary(prev)

    ins, outs = await money.receipts(db, loc, lo), await money.outflows(db, loc, lo)
    income, costs = [r for r in ins if r["income"]], [r for r in outs if r["cost"]]
    modes: Dict[str, float] = defaultdict(float)
    for r in income:
        if S <= r["day"] <= E:
            modes[r["mode"]] += r["amount"]
    kinds: Dict[str, float] = defaultdict(float)
    for r in costs:
        if S <= r["day"] <= E:
            kinds[r["kind"]] += r["amount"]
    purchases = await bought(db, loc, None, None)
    open_orders = [b for b in purchases if b["open"]]

    dues = await money.dues(db, loc, today)
    owed = money.owed_summary(dues)
    leads = await _leads(db, loc, S, E, PS, PE)
    pipe = await pipeline(db, loc, projects)
    quotes = await db.material_quotes.find(loc, {"status": 1, "grand_total": 1, "converted_on": 1, "rejected_at": 1}).to_list(None)
    q_won = [q for q in quotes if q.get("status") == "converted" and between(ist_day(q.get("converted_on")), S, E)]
    q_lost = [q for q in quotes if q.get("status") == "rejected" and between(ist_day(q.get("rejected_at")), S, E)]

    stock = await db.inventory_items.find(loc, {"quantity": 1, "unit_price": 1, "category": 1, "active": 1, "is_service": 1}).to_list(None)
    cash, bank, limits = await money.book(db, "cash"), await money.book(db, "bank"), await money.overdrafts(db)
    names = {str(x["_id"]): x.get("name") for x in await db.locations.find({}, {"name": 1}).to_list(None)}
    branch: Dict[str, float] = defaultdict(float)
    items: Dict[str, Dict[str, float]] = defaultdict(lambda: {"revenue": 0.0, "units": 0.0})
    for r in cur:
        branch[r["location_id"]] += r["value"]
        for it in r["items"]:
            items[it["name"]]["revenue"] += it["value"]
            items[it["name"]]["units"] += it["units"]
    stage: Dict[str, int] = defaultdict(int)
    for x in projects:
        stage[x.get("status") or "draft"] += 1

    def kw_won(a, b):
        return sum(r["kw"] for r in rows if r["stream"] == "projects" and a <= r["day"] <= b)

    def kw_done(a, b):
        return sum(project_kw(x) for x in projects if x.get("status") == "completed" and between(installed_day(x), a, b))

    def of_month(rs, m, key="amount"):
        return sum(r[key] for r in rs if r["day"][:7] == m)

    target = resolve_target(health_config, one_branch) if p["key"] == "this_month" else None
    return {
        "period": p, "location_id": one_branch or location_id, "consolidated": not loc,
        "headline": {
            "revenue": _pair(now["value"], before["value"], net=now["net"], count=now["count"]),
            "received": _pair(_sum(income, S, E), _sum(income, PS, PE), all_in=_r(_sum(ins, S, E))),
            "gross_profit": _pair(now["profit"], before["profit"], margin_pct=now["margin_pct"], known=now["known"], unknown=now["unknown"]),
            "spent": _pair(_sum(costs, S, E), _sum(costs, PS, PE), all_out=_r(_sum(outs, S, E))),
            "cash_in_hand": {"value": cash["amount"], "counted": cash["counted"], "counted_on": cash["counted_on"]},
            "bank": {"value": bank["amount"], "as_of": bank["counted_on"], "counted": bank["counted"], "movements": bank["movements"]},
            "overdraft": {"limit": _r(sum(x["limit"] for x in limits)), "used": _r(sum(x["used"] for x in limits)), "available": _r(sum(x["available"] for x in limits)), "entered": all(x["entered"] for x in limits),
                          "as_of": min(x["as_of"] for x in limits), "interest_month": _r(sum(x["interest_month"] for x in limits))} if limits else None,
            "owed_to_us": {"value": owed["total"], "customers": owed["customers"], "overdue": owed["overdue"], "running": owed["running"], "running_projects": owed["running_projects"]},
            "new_leads": _pair(leads["new"]["cur"], leads["new"]["prev"]),
            "kw_won": _pair(kw_won(S, E), kw_won(PS, PE)),
        },
        "target": {"target": target["target"], "achieved": now["value"], "source": target["source"]} if target and target.get("target") else None,
        "trend": [{"month": m, "revenue": _r(of_month(rows, m, "value")), "received": _r(of_month(income, m)), "spent": _r(of_month(costs, m)), "gross_profit": _r(of_month(rows, m, "profit"))} for m in months],
        "mix": [{"key": k, "label": lab, "value": total(r for r in cur if r["stream"] == k)} for k, lab in STREAMS],
        "received_by_mode": sorted(({"mode": k, "label": money.MODE_LABEL.get(k, k), "value": _r(v)} for k, v in modes.items() if v), key=lambda x: -x["value"]),
        "pipeline": {
            "stages": [{"key": k, "label": lab, "count": leads["stage"][k]["count"], "value": _r(leads["stage"][k]["value"])} for k, lab in LEAD_STAGES],
            "lost": leads["lost"], "quotes_open": pipe["quotes"]["count"], "quotes_open_value": pipe["quotes"]["value"], "quotes_won": len(q_won), "quotes_won_value": _r(sum(_f(q.get("grand_total")) for q in q_won)),
            "quote_win_rate": win_rate(len(q_won), len(q_lost)), "projects_waiting": pipe["projects"], "projects_in_draft": pipe["drafts"],
        },
        "owed": {"bands": owed["bands"], "top": owed["top"], "overdue": owed["overdue"], "running": owed["running"]},
        "spending": {"by_type": sorted(({"key": k, "label": money.KIND_LABEL.get(k, k), "value": _r(v)} for k, v in kinds.items() if v), key=lambda x: -x["value"]),
                     "purchases": _pair(sum(b["total"] for b in purchases if S <= b["day"] <= E), sum(b["total"] for b in purchases if PS <= b["day"] <= PE)),
                     "open_po_value": _r(sum(b["total"] for b in open_orders)), "open_po_count": len(open_orders), "in_both": sum(1 for b in purchases if b["also"] and S <= b["day"] <= E)},
        "projects": {"by_stage": [{"key": k, "count": v} for k, v in sorted(stage.items(), key=lambda x: -x[1])], "win_rate": win_rate(sum(stage[k] for k in WON), stage["rejected"]),
                     "kw_won": _pair(kw_won(S, E), kw_won(PS, PE)), "kw_completed": _pair(kw_done(S, E), kw_done(PS, PE))},
        "stock": {"value": stock_value(stock), "low": len(await low_stock(db, loc)),
                  "top_items": [{"name": n, "revenue": _r(v["revenue"]), "units": round(v["units"], 2)} for n, v in sorted(items.items(), key=lambda x: -x[1]["revenue"])[:5]]},
        "approvals": await pending_count(db, user),
        "branches": sorted(({"id": k or None, "name": names.get(k) or ("No branch set" if not k else "Branch"), "revenue": _r(v)} for k, v in branch.items() if v), key=lambda x: -x["revenue"]),
        "people": [{"name": x["name"], "revenue": x["value"], "count": x["count"]} for x in by_person(cur)[:5]],
        "checks": await _checks(db, loc, now, bank, cash, limits, today),
    }


def create_router(db, get_current_user: Callable, check_module_permission: Callable, get_health_config: Callable):
    router = APIRouter()

    @router.get("/reports/ceo")
    async def ceo_report(request: Request, period: str = "this_month", start: Optional[str] = None, end: Optional[str] = None,
                         location_id: Optional[str] = None):
        user = await get_current_user(request)
        if user.get("role") != "admin" and not await check_module_permission(user, "module_ceo_dashboard", "view"):
            raise HTTPException(status_code=403, detail="The CEO report is for owners and managers")
        return await build(db, user, period_range(period, start, end), location_id, await get_health_config())

    return router
