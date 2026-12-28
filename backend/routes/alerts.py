"""Projects that need attention, and the limits that decide it."""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from core import db, features, get_current_user, logger, require_permission, role_ok
from dates import days_between, today_ist
from locations import location_scope_filter
from models import ThresholdUpdate
from money import dues, money
from project_numbers import margin_pct, price_problems, project_profit, project_taxable, won_day
from project_status import find as find_project

router = APIRouter()


# ================== ALERT ENGINE & RISK SCORING ==================

async def _get_thresholds():
    s = await db.settings.find_one({"type": "thresholds"})
    return {
        "min_margin_pct": (s or {}).get("min_margin_pct", 8),
        "max_material_variance_pct": (s or {}).get("max_material_variance_pct", 15),
        "payment_delay_days": (s or {}).get("payment_delay_days", 30),
        "max_project_duration_days": (s or {}).get("max_project_duration_days", 90),
        "underpriced_margin_pct": (s or {}).get("underpriced_margin_pct", 5)
    }


TO_DO = {
    "low_margin": "Look at the price or the material cost again before work starts",
    "underpriced_quote": "Correct the price before it is approved",
    "cost_unknown": "Pick the stock items, or fill in the service rates, so the cost is known",
    "price_incomplete": "Complete the price before it is approved",
    "payment_delay": "Call the customer for the payment",
    "project_delay": "Find out what is holding the installation up",
    "approval_delay": "Approve it or send it back; the customer is waiting",
    "material_variance": "Ask the team why more was used",
}
LEAKS = ("low_margin", "underpriced_quote", "material_variance")      # money lost, not money that is late


def _generate_project_alerts(project, thresholds, due=None, usage=()):
    """What needs attention on one project: a thin margin while the price can still change, an unpaid bill past its date, an
    installation or an approval that is taking too long, and material used beyond the estimate. `due` is the project's row from
    money.dues(); `usage` its material-usage records."""
    alerts, st = [], project.get("status")
    pr, taxable = project_profit(project), project_taxable(project)
    pct = margin_pct(pr["profit"], pr["known"])

    # 1. margin — one alert, the more serious one; only where most of the cost is known
    if st in ("submitted", "approved") and pct is not None and pr["known"] >= taxable * 0.5:
        floor, limit = thresholds["underpriced_margin_pct"], thresholds["min_margin_pct"]
        short = round((limit - pct) / 100 * pr["known"])
        if pct < floor:
            alerts.append({"type": "underpriced_quote", "severity": "high", "message": f"Margin {pct}% is critically low (below {floor}%)", "impact": max(short, 0)})
        elif pct < limit:
            alerts.append({"type": "low_margin", "severity": "medium", "message": f"Margin {pct}% below {limit}% threshold", "impact": max(short, 0)})
    if st in ("submitted", "approved") and pr["unknown"] > taxable * 0.5 and taxable > 0:
        alerts.append({"type": "cost_unknown", "severity": "low", "message": f"Cost not known for {money(pr['unknown'])} of the {money(taxable)} price. The profit can't be judged", "impact": 0})
    if st == "submitted" and price_problems(project):
        alerts.append({"type": "price_incomplete", "severity": "medium", "message": " ".join(price_problems(project)), "impact": 0})

    # 2. unpaid after the plant was finished or invoiced
    if due and not due["running"] and due["age_days"] > thresholds["payment_delay_days"]:
        late = due["age_days"] - thresholds["payment_delay_days"]
        alerts.append({"type": "payment_delay", "severity": "high" if late > thresholds["payment_delay_days"] else "medium", "message": f"{money(due['balance'])} unpaid, {late} days past the {thresholds['payment_delay_days']}-day limit",
                       "impact": round(due["balance"])})

    # 3. taking too long
    today = today_ist()
    if st == "approved" and days_between(won_day(project), today) > thresholds["max_project_duration_days"]:
        alerts.append({"type": "project_delay", "severity": "medium", "message": f"Not completed {days_between(won_day(project), today)} days after approval (limit: {thresholds['max_project_duration_days']})", "impact": 0})
    if st == "submitted" and days_between(project.get("submitted_at"), today) > 14:
        alerts.append({"type": "approval_delay", "severity": "low", "message": f"Waiting for approval for {days_between(project.get('submitted_at'), today)} days", "impact": 0})

    # 4. material used beyond the estimate
    for u in usage:
        est, act = float(u.get("estimated_qty") or 0), float(u.get("actual_qty") or 0)
        if est > 0 and act > 0 and (act - est) / est * 100 > thresholds["max_material_variance_pct"]:
            alerts.append({"type": "material_variance", "severity": "medium", "message": f"{u.get('item_name', '')}: {round((act - est) / est * 100, 1)}% over estimated ({act:g} vs {est:g})", "impact": 0})
    return alerts


async def _alerts_for(projects):
    """{project id: alerts} — one look at the dues and the usage records for all of them."""
    thresholds = await _get_thresholds()
    due = {r["id"]: r for r in await dues(db) if r["type"] == "project" and r.get("payer") != "subsidy"}
    usage = {}
    async for u in db.material_usage_logs.find({"project_id": {"$in": [str(p["_id"]) for p in projects]}}):
        usage.setdefault(u["project_id"], []).append(u)
    return {str(p["_id"]): _generate_project_alerts(p, thresholds, due.get(str(p["_id"])), usage.get(str(p["_id"]), [])) for p in projects}


def _calc_risk_score(alerts):
    score = 0
    for a in alerts:
        if a["severity"] == "high": score += 25
        elif a["severity"] == "medium": score += 15
        else: score += 5
    return min(score, 100)


@router.get("/alerts/dashboard")
async def get_alerts_dashboard(request: Request):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Alerts dashboard requires admin/manager")
    thresholds = await _get_thresholds()
    projects = await db.projects.find({**location_scope_filter(user), "deleted_at": {"$exists": False}, "status": {"$in": ["submitted", "approved", "completed"]}}).to_list(None)
    by_project = await _alerts_for(projects)
    all_alerts = []
    project_risks = []
    for p in projects:
        pid = str(p["_id"])
        alerts = by_project[pid]
        risk = _calc_risk_score(alerts)
        for a in alerts:
            a["project_id"] = pid
            a["project_ref"] = p.get("reference_number", "")
            a["customer"] = p.get("customer", {}).get("name", "")
        all_alerts.extend(alerts)
        if risk > 0:
            project_risks.append({"id": pid, "ref": p.get("reference_number",""), "customer": p.get("customer",{}).get("name",""), "risk_score": risk, "risk_level": "High" if risk > 60 else "Medium" if risk > 30 else "Low", "alert_count": len(alerts), "status": p.get("status",""), "alerts": [{"type": a["type"], "severity": a["severity"], "message": a["message"], "impact": a["impact"], "to_do": TO_DO.get(a["type"])} for a in alerts]})
    total_leakage = sum(a.get("impact", 0) for a in all_alerts if a["type"] in LEAKS)
    by_type = {}
    for a in all_alerts:
        by_type.setdefault(a["type"], {"count": 0, "impact": 0})
        by_type[a["type"]]["count"] += 1
        by_type[a["type"]]["impact"] += a.get("impact", 0)
    chart_data = [{"name": k.replace("_", " ").title(), "value": v["impact"]} for k, v in by_type.items() if v["impact"] > 0]
    if user["role"] == "admin":
        try:
            await features.vault.sync_rotation_alerts()  # Iter 56: overdue credential rotations → bell
        except Exception as e:
            logger.warning(f"vault rotation alert sync skipped: {e}")
    if user["role"] in ("admin", "manager"):
        try:
            await features.amc_sales.sync_offer_notifications()  # plants old enough for an AMC offer → bell
        except Exception as e:
            logger.warning(f"AMC offer alert sync skipped: {e}")
    _nq = {"channel": "in_app", "user_id": user["id"], "status": "pending", "notify_at": {"$lte": datetime.now(timezone.utc).isoformat()}}
    due_notifs = await db.notifications.count_documents(_nq)
    notif_rows = [{"id": str(n["_id"]), "kind": n.get("kind", "amc"), "title": n.get("title"), "message": n.get("message"), "link": n.get("link") or "/dashboard/amc", "notify_at": n.get("notify_at")}
                  async for n in db.notifications.find(_nq).sort("notify_at", -1).limit(8)]
    return {
        "total_leakage": round(total_leakage),
        "unpaid": round(sum(a["impact"] for a in all_alerts if a["type"] == "payment_delay")),
        "total_alerts": len(all_alerts) + due_notifs,
        "notifications_due": due_notifs,
        "notifications": notif_rows,
        "risky_projects": len(project_risks),
        "top_risks": sorted(project_risks, key=lambda x: x["risk_score"], reverse=True)[:10],
        "projects": sorted(project_risks, key=lambda x: (-x["risk_score"], -sum(a["impact"] for a in x["alerts"]))),
        "alerts_by_type": by_type,
        "chart_data": chart_data,
        "thresholds": thresholds
    }


@router.get("/alerts/project/{project_id}")
async def get_project_alerts(project_id: str, request: Request):
    await get_current_user(request)
    project = await find_project(db, project_id)
    alerts = (await _alerts_for([project]))[str(project["_id"])]
    risk = _calc_risk_score(alerts)
    suggestions = [TO_DO[a["type"]] for a in alerts if a["type"] in TO_DO]
    return {"risk_score": risk, "risk_level": "High" if risk > 60 else "Medium" if risk > 30 else "Low", "alerts": alerts, "suggestions": list(dict.fromkeys(suggestions))}


@router.get("/settings/thresholds")
async def get_thresholds(request: Request):
    await get_current_user(request)
    return await _get_thresholds()


@router.put("/settings/thresholds")
async def update_thresholds(body: ThresholdUpdate, request: Request):
    await require_permission(request, "can_manage_company")
    update = {}
    if body.min_margin_pct is not None: update["min_margin_pct"] = body.min_margin_pct
    if body.max_material_variance_pct is not None: update["max_material_variance_pct"] = body.max_material_variance_pct
    if body.payment_delay_days is not None: update["payment_delay_days"] = body.payment_delay_days
    if body.max_project_duration_days is not None: update["max_project_duration_days"] = body.max_project_duration_days
    if body.underpriced_margin_pct is not None: update["underpriced_margin_pct"] = body.underpriced_margin_pct
    await db.settings.update_one({"type": "thresholds"}, {"$set": {**update, "type": "thresholds"}}, upsert=True)
    return {"message": "Thresholds updated"}
