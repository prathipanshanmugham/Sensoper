"""Home, the monthly target and the business health score. The figures come from business_numbers, money and buying."""

from datetime import timedelta
from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

import collect
import fixed_costs
import money
from approvals_inbox import pending_count
from business_numbers import STREAMS, by_person, low_stock, sold, stock_value, summary, total, win_rate
from cash_book import cash_summary_card
from core import check_module_permission, create_audit_log, db, get_current_user, require_role, role_ok
from dashboard_target import compute_monthly_target, compute_top_locations, resolve_target
from dates import add_months, fy_start, month_start, months_back, now_iso, to_day, today_ist
from gst_book import gst_months
from health import DEFAULT_HEALTH_CONFIG, health_score
from locations import location_scope_filter
from project_numbers import FIELDS, WON
from project_pricing import _system_from_custom_fields, build_cost_estimation
from routes.readings import state_of

router = APIRouter()


# ================== DASHBOARD STATS ==================

@router.get("/dashboard/stats")
async def get_dashboard_stats(request: Request):
    """The numbers on Home and the menu badges. Staff see their own projects and sales; managers their branch; admins everything."""
    user = await get_current_user(request)
    loc, own = location_scope_filter(user), user["role"] == "staff"
    query = {**loc, "deleted_at": {"$exists": False}, **({"created_by": user["id"]} if own else {})}
    projects = await db.projects.find(query, FIELDS).to_list(None)
    stats: Dict[str, Any] = {k: 0 for k in ("draft", "submitted", "approved", "rejected", "completed", "deletion_requested", "total")}
    for p in projects:
        st = p.get("status") or "draft"
        if st in stats:
            stats[st] += 1
            stats["total"] += 1

    rows = [r for r in await sold(db, loc, None, None, projects) if not own or r["who_id"] == user["id"]]
    today = today_ist()
    this, fy = month_start(today).isoformat(), fy_start(today).isoformat()
    stats["project_revenue"] = total(r for r in rows if r["stream"] == "projects")
    stats["direct_sales_revenue"] = total(r for r in rows if r["stream"] == "sales")
    stats["total_revenue"] = total(rows)
    stats["month_revenue"] = total(r for r in rows if r["day"] >= this)
    stats["fy_revenue"] = total(r for r in rows if r["day"] >= fy)
    stats["conversion_rate"] = win_rate(stats["approved"] + stats["completed"], stats["rejected"])       # of the quotations decided, how many were won

    if user["role"] in ("admin", "manager"):
        stats["pending_approvals"] = await pending_count(db, user)
        from location_review import UNRESOLVED_Q as _UNRESOLVED_Q
        stats["location_review_count"] = await db.projects.count_documents(_UNRESOLVED_Q)
        stats["low_stock_alerts"] = len(await low_stock(db, loc))
    # New enquiries from the website, for the menu badge (anyone who can open the Website page)
    if user["role"] == "admin" or await check_module_permission(user, "module_website", "view"):
        stats["website_leads"] = await db.website_leads.count_documents({"status": "new"})
    # Leads: my follow-ups due today or overdue, plus new leads nobody has taken (the Leads menu badge)
    if user["role"] == "admin" or await check_module_permission(user, "module_leads", "view"):
        _open = ["new", "contacted", "site_visit", "quoted"]
        stats["leads_due"] = await db.website_leads.count_documents({"status": {"$in": _open}, "$or": [
            {"assigned_to": user["id"], "follow_up_on": {"$lte": today.isoformat(), "$nin": [None, ""]}},
            {"status": "new", "$or": [{"assigned_to": {"$in": [None, ""]}}, {"assigned_to": {"$exists": False}}]}]})
    if user["role"] == "admin" or await check_module_permission(user, "module_whatsapp", "view"):
        stats["wa_unread"] = await db.wa_chats.count_documents({"unread": {"$gt": 0}})
    # Customers to ask for money today, for whoever records payments
    if user["role"] == "admin" or await check_module_permission(user, "module_credits", "create"):
        ask = (await collect.customers(db, loc))["summary"]
        stats["collect_today"], stats["collect_amount"], stats["promises_not_kept"] = ask["today"], ask["today_amount"], ask["not_kept"]
        pay = [r["view"] for r in await fixed_costs.rows_of(db, loc) if r["view"]["open"]]
        stats["fixed_to_pay"], stats["fixed_amount"], stats["fixed_names"] = len(pay), round(sum(v["open_amount"] for v in pay), 2), [v["name"] for v in sorted(pay, key=lambda v: v["open"][0]["due"])][:3]
        stats["fixed_late"] = sum(1 for v in pay for d in v["open"] if d["state"] == "late")
    return stats


# ================== CEO DASHBOARD ==================

@router.get("/dashboard/ceo")
async def get_ceo_dashboard(request: Request, location_id: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None):
    """The health score, with the headline figures it rests on (for a period, or all time). The full picture for a period is
    GET /reports/ceo."""
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="CEO dashboard is admin/manager only")
    for d in (date_from, date_to):
        if d and to_day(d) is None:
            raise HTTPException(status_code=400, detail="date_from / date_to must be YYYY-MM-DD")
    start, end = (date_from or "")[:10] or None, (date_to or "")[:10] or None
    loc = location_scope_filter(user, location_id)
    branch = loc.get("location_id") if isinstance(loc.get("location_id"), str) else location_id
    projects = await db.projects.find({**loc, "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
    ever = await sold(db, loc, None, None, projects)
    rows = [r for r in ever if (not start or r["day"] >= start) and (not end or r["day"] <= end)]
    now = summary(rows)
    count: Dict[str, int] = {}
    for p in projects:
        count[p.get("status") or "draft"] = count.get(p.get("status") or "draft", 0) + 1
    won = sum(count.get(k, 0) for k in WON)
    owed = money.owed_summary(await money.dues(db, loc))
    stock = await db.inventory_items.find(loc, {"quantity": 1, "unit_price": 1, "category": 1, "active": 1, "is_service": 1}).to_list(None)
    months = months_back(end or today_ist(), 12)
    online = [r for r in rows if r["stream"] == "online"]
    direct = summary([r for r in rows if r["stream"] == "sales"])
    commission = sum([float(o.get("commission_total") or 0) async for o in db.ecommerce_orders.find({**loc, "order_status": {"$nin": ["cancelled", "returned", "refunded"]}}, {"commission_total": 1})])
    cfg = await _get_health_config()
    return {
        "kpis": {
            "total_revenue": round(now["value"]), "revenue_before_gst": round(now["net"]),
            "total_profit": round(now["profit"]), "margin_pct": now["margin_pct"], "cost_unknown": round(now["unknown"]),
            "conversion_rate": win_rate(won, count.get("rejected", 0)),
            "wins": won,
            "approved_projects": count.get("approved", 0),
            "active_projects": count.get("submitted", 0) + count.get("approved", 0),
            "completed_projects": count.get("completed", 0),
            "pending_approvals": await pending_count(db, user),
            "inventory_value": round(stock_value(stock)),
            "low_stock_alerts": len(await low_stock(db, loc)),
            "total_projects": len(projects),
            "total_outstanding": round(owed["total"]),
            "overdue_amount": round(owed["overdue"])
        },
        "status_distribution": [{"name": k, "value": v} for k, v in count.items()],
        "revenue_trend": [{"month": m, "revenue": round(total(r for r in ever if r["day"][:7] == m)), "projects": sum(1 for r in ever if r["day"][:7] == m and r["stream"] == "projects")} for m in months],
        "sales_funnel": {"total_leads": len(projects) - count.get("draft", 0), "quotes_generated": len(projects) - count.get("draft", 0), "approved": won, "completed": count.get("completed", 0)},
        "top_staff": [{"name": x["name"], "count": x["count"], "revenue": x["value"]} for x in by_person(rows)[:5]],
        "credit_data": {"total_outstanding": round(owed["total"]), "overdue_amount": round(owed["overdue"]), "top_debtors": [{"name": x["name"], "balance": round(x["value"])} for x in owed["top"]],
                        "aging": {b["key"]: b["value"] for b in owed["bands"]}},
        "accounts_summary": await _ceo_accounts_summary(),
        "readings_summary": await _ceo_readings_summary(),
        "health_score": await _health(user, loc, branch, cfg),
        "period": {"from": start, "to": end, "all_time": not (start or end)},
        "target": resolve_target(cfg, branch),
        "direct_sales": {"revenue": direct["value"], "margin": direct["profit"], "count": direct["count"]},
        "ecommerce": {"revenue": total(online), "commission": round(commission, 2), "net_revenue": round(total(online) - commission, 2), "count": len(online)},
        "by_stream": [{"key": k, "label": lab, "value": total(r for r in rows if r["stream"] == k)} for k, lab in STREAMS],
        "project_revenue": total(r for r in rows if r["stream"] == "projects"),
        "consolidated": not loc,
        # Iter 50 §3 — only on the consolidated view; a single-location report has nothing to rank against
        "top_locations": compute_top_locations(ever, await db.locations.find({"active": {"$ne": False}}).to_list(500)) if not loc else None,
    }


@router.get("/projects-cost-audit")
async def projects_cost_audit(request: Request, recompute: bool = False):
    """Iter 51 — which existing projects were built with the old add-ons-only total (base system missing)?
    Read-only by default; `recompute=true` (admin) rebuilds cost_estimation with the corrected maths."""
    user = await require_role("admin", "manager")(request)
    docs = await db.projects.find({"deleted_at": {"$exists": False}}, {"customer.name": 1, "status": 1, "cost_estimation": 1, "custom_fields.proposed_solution": 1, "selected_items": 1, "manual_costs": 1, "created_at": 1}).to_list(20000)
    affected, ok, no_system = [], 0, 0
    for p in docs:
        ce = p.get("cost_estimation") or {}
        sys_cost = _system_from_custom_fields(p.get("custom_fields"))["system_cost"]
        if sys_cost <= 0:
            no_system += 1
            continue
        if ce.get("system_cost") is None:   # stored total predates the fix → understated by the base system
            affected.append({"id": str(p["_id"]), "customer": (p.get("customer") or {}).get("name"), "status": p.get("status"), "created_at": p.get("created_at"),
                             "stored_total": ce.get("total_cost", 0), "missing_system_cost": round(sys_cost, 2)})
        else:
            ok += 1
    fixed = 0
    if recompute and affected:
        if user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Recompute is admin only")
        for a in affected:
            p = await db.projects.find_one({"_id": ObjectId(a["id"])})
            new_ce = await build_cost_estimation(p.get("selected_items", []), p.get("manual_costs", []), p.get("custom_fields"))
            await db.projects.update_one({"_id": p["_id"]}, {"$set": {"cost_estimation": new_ce, "updated_at": now_iso()}})
            await create_audit_log(user["id"], user["name"], "cost_recomputed", "project", a["id"], {"total_cost": a["stored_total"]}, {"total_cost": new_ce["total_cost"]})
            fixed += 1
    return {"total_projects": len(docs), "with_base_system": len(affected) + ok, "already_correct": ok, "affected": len(affected),
            "no_calculator_result": no_system, "understated_by_total": round(sum(a["missing_system_cost"] for a in affected), 2),
            "recomputed": fixed, "affected_projects": affected[:200]}


@router.get("/dashboard/monthly-target")
async def get_monthly_target(request: Request, location_id: Optional[str] = None):
    """Iter 50 §1 — Target / Achieved / Remaining for the current month, same target as the Health
    Score and same current-month revenue as the CEO report. Location: explicit param (admins),
    else the user's default/only location, else company-wide."""
    user = await get_current_user(request)
    if not location_id and user.get("role") != "admin":
        scope = user.get("location_ids") or []
        location_id = user.get("default_location_id") or (scope[0] if len(scope) == 1 else None)
    loc_filter = location_scope_filter(user, location_id)
    rows = await sold(db, loc_filter, add_months(month_start(today_ist()), -1).isoformat())
    result = compute_monthly_target(rows, await _get_health_config(), location_id if loc_filter else None)
    if location_id:
        loc = await db.locations.find_one({"_id": ObjectId(location_id)}) if ObjectId.is_valid(location_id) else None
        result["location_name"] = loc.get("name") if loc else None
    return result


async def _get_health_config():
    doc = await db.health_config.find_one({"_id": "singleton"})
    if not doc:
        await db.health_config.insert_one(dict(DEFAULT_HEALTH_CONFIG))
        return dict(DEFAULT_HEALTH_CONFIG)
    return doc


async def _health(user: Dict[str, Any], loc: Dict[str, Any], location_id: Optional[str], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """The score against the branch's own target when it has one (Iter 60: it used to be graded on the company's)."""
    goal = resolve_target(cfg, location_id)
    limits = await db.settings.find_one({"type": "thresholds"}) or {}
    return await health_score(db, user, loc, {**cfg, "targets": {**(cfg.get("targets") or {}), "monthly_revenue_target": goal["target"]}, "target_source": goal["source"]}, limits)


@router.get("/dashboard/health/score")
async def get_health_score(request: Request, location_id: Optional[str] = None):
    """The company health score today, for everything or one branch."""
    user = await require_role("admin", "manager")(request)
    return await _health(user, location_scope_filter(user, location_id), location_id, await _get_health_config())


@router.get("/dashboard/health/config")
async def get_health_config_api(request: Request):
    await get_current_user(request)
    cfg = await _get_health_config()
    cfg.pop("_id", None)
    return cfg


@router.put("/dashboard/health/config")
async def update_health_config_api(payload: Dict[str, Any], request: Request):
    """Targets, weights and bands. Only known settings, only sensible numbers; what isn't sent stays as it is (branch targets are
    sent as a whole, so one can be taken away). One setting can also be sent as "targets.monthly_revenue_target"."""
    user = await require_role("admin")(request)
    for key in [k for k in payload if "." in str(k)]:
        part, name = key.split(".", 1)
        value = payload.pop(key)
        payload[part] = {**(payload.get(part) if isinstance(payload.get(part), dict) else ((await _get_health_config()).get(part) or {}) if part == "location_targets" else {}), name: value}
    upd: Dict[str, Any] = {}
    for part in ("weights", "targets", "bands", "location_targets"):
        if isinstance(payload.get(part), dict):
            clean = {}
            for k, v in payload[part].items():
                if v in (None, "") and part == "location_targets":
                    continue            # no target of its own: the branch uses the company's
                try:
                    n = float(v)
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail=f"{str(k).replace('_', ' ')}: enter a number")
                if not 0 <= n <= 1e12:
                    raise HTTPException(status_code=400, detail=f"{str(k).replace('_', ' ')}: that number doesn't look right")
                clean[str(k)] = int(n) if n == int(n) else n
            upd.update({part: clean} if part == "location_targets" else {f"{part}.{k}": v for k, v in clean.items()})
    if payload.get("top_debtor_max_share_pct") is not None:
        upd["top_debtor_max_share_pct"] = float(payload["top_debtor_max_share_pct"])
    now = await _get_health_config()
    if sum(float(upd.get(f"weights.{k}", (now.get("weights") or {}).get(k, v))) for k, v in DEFAULT_HEALTH_CONFIG["weights"].items()) <= 0:
        raise HTTPException(status_code=400, detail="At least one part of the score needs a weight")
    await db.health_config.update_one({"_id": "singleton"}, {"$set": {**upd, "updated_at": now_iso()}}, upsert=True)
    await create_audit_log(user["id"], user["name"], "update", "health_config", "singleton", None, upd)
    doc = await db.health_config.find_one({"_id": "singleton"})
    doc.pop("_id", None)
    return doc


@router.post("/dashboard/health/snapshot")
async def snapshot_health(request: Request):
    """Persist the current health score as a monthly datapoint. Idempotent per month."""
    user = await require_role("admin", "manager")(request)
    hs = await _health(user, {}, None, await _get_health_config())
    month_key = today_ist().strftime("%Y-%m")
    snap = {
        "month": month_key,
        "score": hs["score"], "band": hs["band"], "verdict": hs["verdict"],
        "pillars": hs["pillars"], "weakest_pillar": hs["weakest_pillar"],
        "created_by": user["id"], "created_at": now_iso(),
    }
    await db.health_snapshots.update_one({"month": month_key}, {"$set": snap}, upsert=True)
    return {"month": month_key, "score": hs["score"], "message": "snapshot saved"}


@router.get("/dashboard/health/history")
async def get_health_history(request: Request, months: int = 12):
    await get_current_user(request)
    docs = await db.health_snapshots.find({}).sort("month", -1).limit(months).to_list(months)
    docs.reverse()
    return [{k: v for k, v in d.items() if k != "_id"} for d in docs]


async def _ceo_accounts_summary():
    """Cash, bank, this month's running costs and GST, and the last cash counts."""
    today = today_ist()
    first = month_start(today).isoformat()
    out: Dict[str, Any] = {"cash_on_hand": await cash_summary_card(db), "account_balance": await cash_summary_card(db, "bank")}
    out["operational_expense_mtd"] = round(sum(r["amount"] for r in await money.outflows(db, None, first) if r["cost"]), 2)
    gst = (await gst_months(db, {}, 1))[0]
    out.update({"gst_input_mtd": gst["input"], "gst_paid_mtd": gst["output"], "gst_net_mtd": gst["net"]})      # net = to pay the government for this month
    docs = await db.account_entries.find({"entry_type": "cash_on_hand", "entry_date": {"$gte": (today - timedelta(days=365)).isoformat()}}).sort("entry_date", -1).limit(30).to_list(30)
    out["cash_history"] = [{"date": d.get("entry_date"), "amount": d.get("amount", 0)} for d in reversed(docs)]
    if out["cash_on_hand"]["movements"] or not out["cash_history"]:
        out["cash_history"].append({"date": today.isoformat(), "amount": out["cash_on_hand"]["amount"]})   # where the counts stand today
    return out


async def _ceo_readings_summary():
    today = today_ist().isoformat()
    count = {"active": 0, "completed": 0, "overdue": 0}
    docs = await db.readings.find({}).to_list(None)
    for d in docs:
        st = state_of(d, today)
        if st in count:
            count[st] += 1
    return {"total": len(docs), **count}
