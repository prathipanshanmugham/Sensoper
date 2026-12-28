"""Company health score — five parts (sales, profit, cash, operations, team), each the average of a few measures.

gather() reads the measures from the same definitions as every other page; compute() turns them into scores against the targets
in `db.health_config`, which the owner can change without a deploy. A measure with nothing to go on (no finished project yet, no
stock levels set) is left out instead of counting as 0. Monthly snapshots are kept in `db.health_snapshots`.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, Optional

import money
from approvals_inbox import pending_items
from audit_rules import is_done
from business_numbers import by_person, is_stock_item, low_level, low_stock, pipeline, sold, summary, win_rate
import workdays
from dates import add_months, between, days_between, ist_day, month_start, now_iso, today_ist
from project_numbers import FIELDS, installed_day, margin_pct, won_day

DEFAULT_HEALTH_CONFIG = {
    "_id": "singleton",
    "weights": {
        "sales_growth": 25,
        "profitability": 25,
        "cash_collections": 20,
        "operations": 20,
        "team_compliance": 10,
    },
    "targets": {
        "monthly_revenue_target": 2500000,        # ₹25L / month
        "target_margin_pct": 20,
        "minimum_acceptable_margin_pct": 12,
        "max_collection_days": 45,
        "max_overdue_pct": 15,
        "on_time_delivery_pct": 90,
        "target_conversion_pct": 35,
        "monthly_growth_target_pct": 8,
        "avg_ticket_target": 300000,
    },
    "bands": {"strong": 80, "healthy": 65, "attention": 50},
    "top_debtor_max_share_pct": 30,
}
PILLARS = ("sales_growth", "profitability", "cash_collections", "operations", "team_compliance")


def _clip(x: float) -> float:
    return max(0.0, min(100.0, float(x)))


def _pct(part: float, whole: float) -> Optional[float]:
    return part / whole * 100 if whole else None


def more_is_better(actual: Optional[float], target: float) -> Optional[float]:
    """100 at the target or above, in proportion below it."""
    return None if actual is None else 100.0 if not target else _clip(actual / target * 100)


def less_is_better(actual: Optional[float], limit: float) -> Optional[float]:
    """100 at zero, 50 at the limit, 0 at twice the limit."""
    return None if actual is None else _clip(100 - (actual or 0) / limit * 50) if limit else (100.0 if not actual else 0.0)


async def gather(db, user: Dict[str, Any], loc: Dict[str, Any], limits: Optional[Dict[str, Any]] = None, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or today_ist()
    this, half = month_start(today), add_months(month_start(today), -5)
    last, last_to = add_months(this, -1), add_months(this, -1) + (today - this)
    projects = await db.projects.find({**loc, "deleted_at": {"$exists": False}}, {**FIELDS, "rejected_at": 1, "updated_at": 1}).to_list(None)
    rows = await sold(db, loc, half.isoformat(), None, projects)
    t, h = today.isoformat(), half.isoformat()
    month = summary([r for r in rows if r["day"] >= this.isoformat()])
    before = summary([r for r in rows if last.isoformat() <= r["day"] <= min(last_to, this - timedelta(days=1)).isoformat()])       # the same days of last month
    six = summary(rows)
    won = [p for p in projects if p.get("status") in ("approved", "completed") and won_day(p) >= h]
    lost = sum(1 for p in projects if p.get("status") == "rejected" and ist_day(p.get("rejected_at") or p.get("updated_at")) >= h)
    q_won = await db.material_quotes.count_documents({**loc, "status": "converted", "converted_on": {"$gte": h}})
    q_lost = await db.material_quotes.count_documents({**loc, "status": "rejected", "rejected_at": {"$gte": h}})
    pipe = await pipeline(db, loc, projects)
    judged = [r for r in rows if r["known"] > 0]
    owed = money.owed_summary(await money.dues(db, loc, today))
    quarter = sum(r["value"] for r in rows if r["day"] >= (today - timedelta(days=90)).isoformat())
    finished = [p for p in projects if p.get("status") == "completed" and between(installed_day(p), h, t)]
    limit = int((limits or {}).get("max_project_duration_days") or 90)
    waiting = await pending_items(db, user)
    kept = [i for i in await db.inventory_items.find({**loc, "active": {"$ne": False}}, {"quantity": 1, "reorder_level": 1, "category": 1, "is_service": 1, "active": 1}).to_list(None) if is_stock_item(i) and low_level(i) > 0]
    returns = await db.brand_returns.count_documents({**loc, "created_at": {"$gte": h}})
    people = by_person(rows)
    return {"month": month, "last_month": before, "six": six, "won": len(won) + q_won, "lost": lost + q_lost, "pipeline": pipe["quotes"]["value"] + pipe["projects"]["value"],
            "margins": [margin_pct(r["profit"], r["known"]) for r in judged], "ticket": six["value"] / six["count"] if six["count"] else None, "owed": owed,
            "days_of_sales": owed["total"] / (quarter / 90) if quarter > 0 else None, "finished": len(finished), "on_time": sum(1 for p in finished if days_between(won_day(p), installed_day(p)) <= limit), "limit_days": limit,
            "waiting": len(waiting), "waiting_long": sum(1 for i in waiting if days_between(i.get("requested_at"), today) > 3), "with_level": len(kept), "low": len(await low_stock(db, loc)),
            "returns": returns, "sales_count": six["count"], "top_person": people[0]["value"] if people else 0, "people_total": sum(p["value"] for p in people), "people": len(people), **await _team(db, today)}


async def _team(db, today: date) -> Dict[str, Any]:
    """Daily reports sent against the ones due (each person's working days since they joined: no Sundays, holidays or leave), and
    audits closed, in 30 days."""
    from core import daily_report_required
    since = today - timedelta(days=29)
    days = [since + timedelta(days=n) for n in range(30)]
    due, work = {}, await workdays.load(db, since, today)
    async for u in db.users.find({"active": {"$ne": False}}, {"role": 1, "created_at": 1, "daily_report_required": 1}):
        if daily_report_required(u):
            uid = str(u["_id"])
            due[uid] = sum(1 for d in days if d.isoformat() >= ist_day(u.get("created_at")) and not work.off(uid, d) and work.away(uid, d.isoformat()) != "leave")
    sent = await db.daily_reports.count_documents({"user_id": {"$in": list(due)}, "date": {"$gte": since.isoformat(), "$lte": today.isoformat()}})
    audits = await db.audits.find({"created_at": {"$gte": since.isoformat()}}, {"status": 1, "issues": 1}).to_list(None)
    return {"reports_due": sum(due.values()), "reports_sent": sent, "audits": len(audits), "audits_closed": sum(1 for a in audits if is_done(a))}


def _r(v: Optional[float], n: int = 1) -> Optional[float]:
    return None if v is None else round(v, n)


def compute(f: Dict[str, Any], cfg: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """Pure: the measures and the targets in, the scores out."""
    targets = {**DEFAULT_HEALTH_CONFIG["targets"], **(cfg.get("targets") or {})}
    weights = {**DEFAULT_HEALTH_CONFIG["weights"], **(cfg.get("weights") or {})}
    today = today or today_ist()
    goal = float(targets["monthly_revenue_target"] or 0)
    days_in_month = (add_months(month_start(today), 1) - month_start(today)).days
    so_far = goal * today.day / days_in_month
    growth = _pct(f["month"]["value"] - f["last_month"]["value"], f["last_month"]["value"])
    win, overdue = win_rate(f["won"], f["lost"]), _pct(f["owed"]["overdue"], f["owed"]["total"]) if f["owed"]["total"] else 0.0
    thin = _pct(sum(1 for m in f["margins"] if m is not None and m < targets["minimum_acceptable_margin_pct"]), len(f["margins"]))
    known = _pct(f["six"]["known"], f["six"]["known"] + f["six"]["unknown"])
    top_due = _pct(f["owed"]["top"][0]["value"], f["owed"]["total"]) if f["owed"]["top"] else 0.0
    on_time, top_person = _pct(f["on_time"], f["finished"]), _pct(f["top_person"], f["people_total"])
    reports, closed = _pct(f["reports_sent"], f["reports_due"]), _pct(f["audits_closed"], f["audits"])
    low, returns = _pct(f["low"], f["with_level"]), _pct(f["returns"], f["sales_count"])

    parts = {
        "sales_growth": ([("Sales against the target so far", more_is_better(f["month"]["value"], so_far)), ("Growth on last month", None if growth is None else _clip(50 + growth * 2)),
                          ("Quotations won", more_is_better(win, targets["target_conversion_pct"])), ("Quotations waiting, against a month's target", more_is_better(f["pipeline"], goal))],
                         {"this_month_revenue": round(f["month"]["value"]), "monthly_target": goal, "target_so_far": round(so_far), "last_month_same_days": round(f["last_month"]["value"]), "mom_growth_pct": _r(growth),
                          "conversion_6m_pct": win, "decided_6m": f["won"] + f["lost"], "pipeline_value": round(f["pipeline"])}),
        "profitability": ([("Margin against the target", more_is_better(f["six"]["margin_pct"], targets["target_margin_pct"])), ("Sales below the lowest margin", less_is_better(thin, 20)),
                           ("Sales with a known cost", known), ("Average sale", more_is_better(f["ticket"], targets["avg_ticket_target"]))],
                          {"avg_margin_pct": f["six"]["margin_pct"], "target_margin_pct": targets["target_margin_pct"], "below_min_margin_pct": _r(thin), "cost_known_pct": _r(known), "avg_ticket_size": _r(f["ticket"], 0)}),
        "cash_collections": ([("Overdue share", less_is_better(overdue, targets["max_overdue_pct"])), ("Days of sales owed", less_is_better(f["days_of_sales"], targets["max_collection_days"])),
                              ("Owed by the biggest customer", less_is_better(top_due, cfg.get("top_debtor_max_share_pct") or 30))],
                             {"outstanding": round(f["owed"]["total"]), "overdue": round(f["owed"]["overdue"]), "overdue_share_pct": _r(overdue), "days_of_sales_owed": _r(f["days_of_sales"], 0), "top_debtor_share_pct": _r(top_due)}),
        "operations": ([("Projects finished on time", more_is_better(on_time, targets["on_time_delivery_pct"])), ("Approvals waiting over 3 days", less_is_better(f["waiting_long"], 5)),
                        ("Stock items running low", less_is_better(low, 20)), ("Goods sent back to brands", less_is_better(returns, 5))],
                       {"on_time_delivery_pct": _r(on_time), "finished_6m": f["finished"], "limit_days": f["limit_days"], "pending_approvals": f["waiting"], "waiting_over_3_days": f["waiting_long"], "low_stock_items": f["low"],
                        "returns_6m": f["returns"]}),
        "team_compliance": ([("Sales resting on one person", less_is_better(top_person, 60)), ("Daily reports sent", more_is_better(reports, 90)), ("Audits closed", more_is_better(closed, 100))],
                            {"top_staff_revenue_share_pct": _r(top_person), "daily_reports_sent": f["reports_sent"], "daily_reports_due": f["reports_due"], "audits_30d": f["audits"], "audits_closed_30d": f["audits_closed"]}),
    }
    pillars, everything = {}, []
    for key in PILLARS:
        comps, metrics = parts[key]
        rows = [{"name": n, "score": _r(v)} for n, v in comps]
        scored = [r["score"] for r in rows if r["score"] is not None]
        pillars[key] = {"score": round(sum(scored) / len(scored), 1) if scored else None, "weight": weights.get(key, 0), "metrics": metrics, "components": rows}
        everything += [{"pillar": key, **r} for r in rows if r["score"] is not None]
    counted = {k: p for k, p in pillars.items() if p["score"] is not None and p["weight"]}
    whole = sum(p["weight"] for p in counted.values())
    score = round(sum(p["score"] * p["weight"] for p in counted.values()) / whole, 1) if whole else 0.0
    bands = {**DEFAULT_HEALTH_CONFIG["bands"], **(cfg.get("bands") or {})}
    band, verdict = next(((b, v) for b, v in (("strong", "Strong"), ("healthy", "Healthy"), ("attention", "Needs Attention")) if score >= bands[b]), ("critical", "Critical"))
    weakest = min(counted.items(), key=lambda kv: kv[1]["score"]) if counted else (PILLARS[0], {"score": 0})
    return {"score": score, "band": band, "verdict": verdict, "target_used": {"monthly_revenue_target": goal, "source": cfg.get("target_source", "company")}, "computed_at": now_iso(), "pillars": pillars,
            "dragging": sorted(everything, key=lambda x: x["score"])[:3], "left_out": [f"{r['name']}" for k in PILLARS for r in pillars[k]["components"] if r["score"] is None],
            "weakest_pillar": {"key": weakest[0], "score": weakest[1]["score"]}}


async def health_score(db, user: Dict[str, Any], loc: Dict[str, Any], cfg: Dict[str, Any], limits: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return compute(await gather(db, user, loc, limits), cfg)
