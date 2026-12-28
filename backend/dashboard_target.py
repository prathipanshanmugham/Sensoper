"""The monthly target panel and the best branches. Target = health_config.targets.monthly_revenue_target, or the branch's own from
health_config.location_targets; achieved = everything sold this month (direct sales, projects won, online orders, maintenance
contracts), incl. GST — the same figure as the CEO report."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from dates import add_months, month_end, month_start, today_ist
from project_numbers import margin_pct


def resolve_target(health_cfg: Dict[str, Any], location_id: Optional[str]) -> Dict[str, Any]:
    company = float((health_cfg.get("targets") or {}).get("monthly_revenue_target") or 0)
    loc_targets = health_cfg.get("location_targets") or {}
    if location_id and loc_targets.get(location_id) not in (None, "", 0):
        return {"target": float(loc_targets[location_id]), "source": "location"}
    return {"target": company, "source": "company"}


def compute_monthly_target(rows: List[Dict[str, Any]], health_cfg: Dict[str, Any], location_id: Optional[str], today: Optional[date] = None) -> Dict[str, Any]:
    """`rows` are business_numbers.sold() rows covering at least this month and the last."""
    today = today or today_ist()
    first, last = month_start(today), month_end(today)
    prev_first, prev_last = add_months(first, -1), first - timedelta(days=1)
    mine = [r for r in rows if first.isoformat() <= r["day"] <= last.isoformat()]
    achieved = sum(r["value"] for r in mine)
    previous = sum(r["value"] for r in rows if prev_first.isoformat() <= r["day"] <= prev_last.isoformat())
    day, days, left = today.day, last.day, last.day - today.day
    t = resolve_target(health_cfg, location_id)
    target, remaining = t["target"], max(t["target"] - achieved, 0.0)
    projected = achieved / day * days
    pace = "no_target" if target <= 0 else "achieved" if achieved >= target else "on_track" if projected >= target else "at_risk" if projected >= target * 0.85 else "behind"
    return {
        "month": today.strftime("%Y-%m"), "day": day, "days_in_month": days, "days_remaining": left,
        "target": round(target), "target_source": t["source"], "location_id": location_id,
        "achieved": round(achieved), "won_count": len(mine), "remaining": round(remaining), "pct": round(achieved / target * 100, 1) if target > 0 else None,
        "daily_rate": round(achieved / day), "projected": round(projected), "required_daily": round(remaining / left if left > 0 else remaining),
        "pace": pace, "previous_month_achieved": round(previous),
    }


def compute_top_locations(rows: List[Dict[str, Any]], locations: List[Dict[str, Any]], today: Optional[date] = None, limit: int = 5) -> List[Dict[str, Any]]:
    """Branches by what they sold, with this month against last month. Sales without a branch can't be ranked, so they are left out."""
    today = today or today_ist()
    this, last = today.strftime("%Y-%m"), add_months(month_start(today), -1).strftime("%Y-%m")
    names = {str(x["_id"]): x.get("name") for x in locations}
    agg: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in rows:
        if r["location_id"] in names:
            a = agg[r["location_id"]]
            a["revenue"] += r["value"]
            a["profit"] += r["profit"]
            a["known"] += r["known"]
            a["sales"] += 1
            a["this"] += r["value"] if r["day"][:7] == this else 0
            a["last"] += r["value"] if r["day"][:7] == last else 0
    out = [{"location_id": k, "name": names[k], "revenue": round(a["revenue"]), "margin": round(a["profit"]), "margin_pct": margin_pct(a["profit"], a["known"]), "projects": int(a["sales"]), "wins": int(a["sales"]),
            "this_month": round(a["this"]), "last_month": round(a["last"]), "mom_pct": round((a["this"] - a["last"]) / a["last"] * 100, 1) if a["last"] else None} for k, a in agg.items()]
    out.sort(key=lambda r: (r["revenue"], r["this_month"]), reverse=True)
    return [{**r, "rank": n + 1} for n, r in enumerate(out[:limit])]
