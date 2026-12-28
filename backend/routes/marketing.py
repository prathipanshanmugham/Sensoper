"""Marketing spend and what a new customer costs."""

from collections import defaultdict
from datetime import timedelta
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, HTTPException, Request

import channels
from business_numbers import sold
from core import db, get_current_user, role_ok
from dates import to_day, today_ist
from locations import location_scope_filter
from money import customer_key

router = APIRouter()


def _period(start: Optional[str], end: Optional[str], days: int) -> Tuple[str, str]:
    for d in (start, end):
        if d and to_day(d) is None:
            raise HTTPException(status_code=400, detail="Enter the dates as YYYY-MM-DD")
    to = to_day(end) or today_ist()
    return (to_day(start) or to - timedelta(days=days)).isoformat(), to.isoformat()


@router.get("/accounts/marketing-summary")
async def marketing_summary(request: Request, start: Optional[str] = None, end: Optional[str] = None):
    user = await get_current_user(request)
    start, end = _period(start, end, 90)
    rows = await channels.spend(db, start, end, location_scope_filter(user))
    for r in rows:
        r["month"], r["campaign"], r["district"] = r["day"][:7], r["campaign"] or "-", r["district"] or "-"
    return {"period_start": start, "period_end": end, "total_spend": round(sum(r["amount"] for r in rows), 2), "entry_count": len(rows), "by_channel": channels.by(rows, "channel"),
            "by_campaign": channels.by(rows, "campaign"), "by_district": channels.by(rows, "district"), "by_month": channels.by(rows, "month")}


@router.get("/reports/cac")
async def cac_report(request: Request, start: Optional[str] = None, end: Optional[str] = None, location_id: Optional[str] = None):
    """Marketing spend against the customers who bought for the first time in the period, by the channel they first came from.
    A customer is one phone number (or one name when there is no phone), whatever they bought."""
    user = await get_current_user(request)
    if not role_ok(request, user, "admin", "manager"):
        raise HTTPException(403, "Forbidden")
    loc = location_scope_filter(user, location_id)
    start, end = _period(start, end, 365)
    spent = channels.by(await channels.spend(db, start, end, loc), "channel")
    heard = await channels.first_heard(db)
    first: Dict[str, str] = {}
    worth: Dict[str, float] = defaultdict(float)
    for r in sorted(await sold(db, loc, None, end), key=lambda r: r["day"]):
        if r["stream"] == "online" or not (r.get("customer") or r.get("phone")):
            continue                    # marketplaces don't tell us who bought
        k = customer_key(r.get("customer"), r.get("phone"))
        first.setdefault(k, r["day"])
        if r["day"] >= start:
            worth[k] += r["value"]
    new = {k: heard.get(k) or channels.UNKNOWN for k, day in first.items() if day >= start}
    per: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"customers": 0, "revenue": 0.0})
    for k, ch in new.items():
        per[ch]["customers"] += 1
        per[ch]["revenue"] += worth[k]
    total_spend, revenue, unknown = sum(spent.values()), sum(worth[k] for k in new), per[channels.UNKNOWN]["customers"] if channels.UNKNOWN in per else 0
    share = lambda a, b: round(a / b, 2) if b else None  # noqa: E731
    paid = sum(v["customers"] for ch, v in per.items() if ch != channels.UNKNOWN and ch not in channels.FREE)
    cac, ltv = share(total_spend, len(new)), round(revenue / len(new), 2) if new else 0
    rows = [{"channel": ch, "label": channels.label(ch), "spend": round(spent.get(ch, 0.0), 2), "customers": per[ch]["customers"] if ch in per else 0, "revenue": round(per[ch]["revenue"], 2) if ch in per else 0.0} for ch in sorted(set(per) | set(spent))]
    for r in rows:
        r["cac"], r["roi"] = share(r["spend"], r["customers"]) if r["spend"] else None, share(r["revenue"] - r["spend"], r["spend"]) if r["spend"] else None
    rows.sort(key=lambda r: (-r["revenue"], -r["spend"]))
    return {"period_start": start, "period_end": end, "total_spend": round(total_spend, 2), "total_customers": len(new), "unattributed_customers": unknown, "unattributed_pct": round(unknown / len(new) * 100, 1) if new else 0,
            "blended_cac": cac if total_spend else None, "paid_cac": share(total_spend, paid) if total_spend else None, "ltv": ltv, "ltv_cac_ratio": share(ltv, cac) if cac else None,
            "marketing_pct_of_revenue": round(total_spend / revenue * 100, 2) if revenue else 0, "channels": rows, "by_channel_customers": {ch: v["customers"] for ch, v in per.items()}, "spend_by_channel": spent, "total_revenue": round(revenue, 2)}
