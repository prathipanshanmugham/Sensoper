"""The CEO report: the business on one page for a period — sales, money received, profit, cash, what customers owe,
the pipeline, projects, buying and stock — each with the period before for comparison, plus a 12-month trend and branches.

GET /api/reports/ceo?period=this_month|last_month|this_quarter|this_fy|last_fy|last_30|custom&start=&end=&location_id=
Dates are India dates. Money is rupees. Admins and managers (Settings → Permissions → CEO dashboard).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

from cash_book import cash_book
from dashboard_target import resolve_target
from locations import location_scope_filter
from project_numbers import project_kw, project_margin, project_value

IST = timezone(timedelta(hours=5, minutes=30))
WON = ("approved", "completed")
LEAD_STAGES = [("new", "New"), ("contacted", "Called"), ("site_visit", "Site visit"), ("quoted", "Quote sent"), ("won", "Won")]
AGE_BANDS = [("0_30", "Up to 30 days", 0, 30), ("31_60", "31–60 days", 31, 60), ("61_90", "61–90 days", 61, 90), ("90_plus", "Over 90 days", 91, 10 ** 6)]
EXPENSE_LABEL = {"operational_expense": "Running costs", "marketing_expense": "Marketing", "partner_payment": "Subcontractors"}


def today_ist() -> date:
    return datetime.now(IST).date()


def ist_day(v: Any) -> str:
    """YYYY-MM-DD in India time from a date or a UTC timestamp."""
    if not v:
        return ""
    s = str(v)
    if len(s) <= 10:
        return s[:10]
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(IST).date().isoformat()
    except ValueError:
        return s[:10]


def _fy_start(d: date) -> date:
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


def _month_end(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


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
        s, e = _fy_start(t), t
        ps, pe = date(s.year - 1, 4, 1), date(s.year - 1, 4, 1) + (t - s)
        label = f"FY {s.year % 100:02d}-{(s.year + 1) % 100:02d} so far"
        prev_label = f"the same days of FY {(s.year - 1) % 100:02d}-{s.year % 100:02d}"
    elif period == "last_fy":
        s = date(_fy_start(t).year - 1, 4, 1)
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


def _in(day: str, a: str, b: str) -> bool:
    return bool(day) and a <= day <= b


def _r(v: float) -> float:
    return round(float(v or 0), 2)


def months_back(end: str, n: int = 12) -> List[str]:
    d = date.fromisoformat(end).replace(day=1)
    out = []
    for _ in range(n):
        out.append(d.strftime("%Y-%m"))
        d = (d - timedelta(days=1)).replace(day=1)
    return list(reversed(out))


def create_router(db, get_current_user: Callable, check_module_permission: Callable, get_health_config: Callable):
    router = APIRouter()

    async def _allowed(user) -> bool:
        if user.get("role") == "admin":
            return True
        return bool(await check_module_permission(user, "module_ceo_dashboard", "view"))

    @router.get("/reports/ceo")
    async def ceo_report(request: Request, period: str = "this_month", start: Optional[str] = None, end: Optional[str] = None,
                         location_id: Optional[str] = None):
        user = await get_current_user(request)
        if not await _allowed(user):
            raise HTTPException(status_code=403, detail="The CEO report is for owners and managers")
        p = period_range(period, start, end)
        loc = location_scope_filter(user, location_id)
        scoped_loc = loc.get("location_id") if isinstance(loc.get("location_id"), str) else (location_id or None)
        S, E, PS, PE = p["start"], p["end"], p["prev_start"], p["prev_end"]
        months = months_back(E, 12)
        lo = min(PS, months[0] + "-01")
        lo_utc = (date.fromisoformat(lo) - timedelta(days=1)).isoformat()

        # ── revenue: direct sales (incl. orders confirmed in Odoo), projects won, online orders ──
        sales = await db.sales.find({**loc, "status": {"$nin": ["cancelled", "returned"]}, "sale_date": {"$gte": lo}},
                                    {"sale_date": 1, "grand_total": 1, "lines": 1, "payments": 1, "sold_by_name": 1, "location_id": 1,
                                     "source": 1, "sale_type": 1, "created_at": 1}).to_list(50000)
        projects = await db.projects.find({**loc, "deleted_at": {"$exists": False}},
                                          {"status": 1, "approved_at": 1, "completed_at": 1, "created_at": 1, "updated_at": 1, "cost_estimation": 1,
                                           "created_by_name": 1, "location_id": 1, "custom_fields": 1, "solar_report": 1, "solar_system": 1}).to_list(20000)
        ecommerce = await db.ecommerce_orders.find({**loc, "order_status": {"$nin": ["cancelled", "returned"]}},
                                                   {"order_date": 1, "created_at": 1, "order_total": 1, "location_id": 1}).to_list(50000)

        def won_day(pr):
            return ist_day(pr.get("approved_at") or pr.get("updated_at") or pr.get("created_at"))

        rev = defaultdict(float)              # (bucket, stream) → ₹; bucket is "cur", "prev" or "YYYY-MM"
        gp = defaultdict(float)
        branch = defaultdict(float)
        people = defaultdict(float)
        items = defaultdict(lambda: {"revenue": 0.0, "units": 0.0})

        def add(day: str, stream: str, amount: float, margin: float = 0.0, loc_id=None, who=None):
            if _in(day, S, E):
                rev[("cur", stream)] += amount
                gp["cur"] += margin
                branch[loc_id or ""] += amount
                if who:
                    people[who] += amount
            if _in(day, PS, PE):
                rev[("prev", stream)] += amount
                gp["prev"] += margin
            if day[:7] in months:
                rev[(day[:7], stream)] += amount
                gp[day[:7]] += margin

        for s in sales:
            day = s.get("sale_date") or ist_day(s.get("created_at"))
            margin = sum(float(l.get("margin_amount") or 0) for l in s.get("lines") or [])
            add(day, "sales", float(s.get("grand_total") or 0), margin, s.get("location_id"), s.get("sold_by_name"))
            if _in(day, S, E):
                for l in s.get("lines") or []:
                    it = items[l.get("name") or "Item"]
                    it["revenue"] += float(l.get("line_total") or 0)
                    it["units"] += float(l.get("quantity") or 0)
        kw_won = {"cur": 0.0, "prev": 0.0}
        kw_done = {"cur": 0.0, "prev": 0.0}
        stage_count = defaultdict(int)
        for pr in projects:
            st = pr.get("status") or "draft"
            stage_count[st] += 1
            if st in WON:
                day = won_day(pr)
                add(day, "projects", project_value(pr), project_margin(pr), pr.get("location_id"), pr.get("created_by_name"))
                for b, a, z in (("cur", S, E), ("prev", PS, PE)):
                    if _in(day, a, z):
                        kw_won[b] += project_kw(pr)
            if st == "completed":
                d2 = ist_day(pr.get("completed_at") or pr.get("updated_at"))
                for b, a, z in (("cur", S, E), ("prev", PS, PE)):
                    if _in(d2, a, z):
                        kw_done[b] += project_kw(pr)
        for o in ecommerce:
            add(ist_day(o.get("order_date") or o.get("created_at")), "online", float(o.get("order_total") or 0), 0.0, o.get("location_id"))

        def revenue(bucket):
            return sum(v for (b, _), v in rev.items() if b == bucket)

        # ── money received: sale payments (any mode), project payments, other credit payments ──
        recv = defaultdict(float)
        modes = defaultdict(float)

        def got(day: str, amount: float, mode: str):
            if _in(day, S, E):
                recv["cur"] += amount
                modes[(mode or "other").lower()] += amount
            if _in(day, PS, PE):
                recv["prev"] += amount
            if day[:7] in months:
                recv[day[:7]] += amount

        sale_pay = await db.sales.find({**loc, "status": {"$nin": ["cancelled", "returned"]}, "payments.0": {"$exists": True},
                                        "$or": [{"sale_date": {"$gte": lo}}, {"payments.date": {"$gte": lo_utc}}]},
                                       {"payments": 1, "sale_date": 1, "created_at": 1}).to_list(50000)
        for s in sale_pay:
            for pmt in s.get("payments") or []:
                got(ist_day(pmt.get("date") or s.get("created_at") or s.get("sale_date")), float(pmt.get("amount") or 0), pmt.get("mode"))
        proj_ids = None
        if loc:
            proj_ids = [str(pr["_id"]) for pr in projects]
        pq: Dict[str, Any] = {"created_at": {"$gte": lo_utc}}
        if proj_ids is not None:
            pq["project_id"] = {"$in": proj_ids}
        async for pay in db.payments.find(pq, {"amount": 1, "payment_method": 1, "created_at": 1}):
            got(ist_day(pay.get("created_at")), float(pay.get("amount") or 0), pay.get("payment_method"))
        cps = await db.credit_payments.find({"created_at": {"$gte": lo_utc}}).to_list(50000)
        cids = list({ObjectId(c["credit_id"]) for c in cps if ObjectId.is_valid(c.get("credit_id") or "")})
        credit_of = {str(c["_id"]): c async for c in db.customer_credits.find({"_id": {"$in": cids}}, {"reference_type": 1, "location_id": 1})}
        for c in cps:
            cr = credit_of.get(c.get("credit_id"))
            if not cr or cr.get("reference_type") == "sale":   # sale ones are already on the sale
                continue
            if scoped_loc and cr.get("location_id") not in (scoped_loc, None):
                continue
            got(ist_day(c.get("created_at")), float(c.get("amount") or 0), c.get("payment_method"))

        # ── spending: expenses entered in Accounts, purchases placed ──
        spend = defaultdict(float)
        spend_type = defaultdict(float)
        async for e in db.account_entries.find({"entry_type": {"$in": list(EXPENSE_LABEL)}, "entry_date": {"$gte": lo}}):
            day, amt = e.get("entry_date") or "", float(e.get("amount") or 0)
            if _in(day, S, E):
                spend["cur"] += amt
                spend_type[e["entry_type"]] += amt
            if _in(day, PS, PE):
                spend["prev"] += amt
            if day[:7] in months:
                spend[day[:7]] += amt
        pos = await db.purchase_orders.find({**loc, "status": {"$ne": "rejected"}},
                                            {"status": 1, "total_amount": 1, "grand_total": 1, "created_at": 1, "order_date": 1, "supplier_name": 1}).to_list(20000)
        bought = {"cur": 0.0, "prev": 0.0}
        open_po, open_po_n = 0.0, 0
        for po in pos:
            amt = float(po.get("grand_total") or po.get("total_amount") or 0)
            day = po.get("order_date") or ist_day(po.get("created_at"))
            for b, a, z in (("cur", S, E), ("prev", PS, PE)):
                if _in(day, a, z):
                    bought[b] += amt
            if po.get("status") in ("approved", "arrived", "qc_done"):
                open_po += amt
                open_po_n += 1

        # ── owed to us now ──
        credits = await db.customer_credits.find({**({"location_id": scoped_loc} if scoped_loc else {}), "status": {"$nin": ["closed", "written_off"]},
                                                  "balance": {"$gt": 0}}, {"balance": 1, "created_at": 1, "customer_name": 1, "invoice_number": 1}).to_list(20000)
        aging = {k: 0.0 for k, *_ in AGE_BANDS}
        now = datetime.now(timezone.utc)
        for c in credits:
            try:
                dt = datetime.fromisoformat(str(c.get("created_at")).replace("Z", "+00:00"))
                days = (now - (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))).days
            except (TypeError, ValueError):
                days = 0
            for k, _, a, z in AGE_BANDS:
                if a <= days <= z:
                    aging[k] += float(c.get("balance") or 0)
                    break
        owed = sum(aging.values())
        debtors = defaultdict(float)
        for c in credits:
            debtors[c.get("customer_name") or "Customer"] += float(c.get("balance") or 0)

        # ── pipeline ──
        lq = {"$and": [{"merged_into": {"$exists": False}}] + ([{"location_id": scoped_loc}] if scoped_loc else [])}
        leads = await db.website_leads.find(lq, {"status": 1, "value": 1, "created_at": 1, "closed_at": 1}).to_list(50000)
        new_leads = {"cur": 0, "prev": 0}
        stage = {k: {"count": 0, "value": 0.0} for k, _ in LEAD_STAGES}
        won_leads = {"count": 0, "value": 0.0}
        lost_leads = 0
        for l in leads:
            cday = ist_day(l.get("created_at"))
            for b, a, z in (("cur", S, E), ("prev", PS, PE)):
                if _in(cday, a, z):
                    new_leads[b] += 1
            st = l.get("status") or "new"
            if st in ("new", "contacted", "site_visit", "quoted"):
                stage[st]["count"] += 1
                stage[st]["value"] += float(l.get("value") or 0)
            elif st == "won" and _in(ist_day(l.get("closed_at")), S, E):
                won_leads["count"] += 1
                won_leads["value"] += float(l.get("value") or 0)
            elif st == "lost" and _in(ist_day(l.get("closed_at")), S, E):
                lost_leads += 1
        stage["won"] = won_leads
        quotes = await db.material_quotes.find({**loc}, {"status": 1, "grand_total": 1, "converted_on": 1, "rejected_at": 1, "sent_at": 1, "read_only": 1}).to_list(50000)
        q_open = sum(float(q.get("grand_total") or 0) for q in quotes if q.get("status") in ("sent", "accepted"))
        q_won = [q for q in quotes if q.get("status") == "converted" and _in(q.get("converted_on") or "", S, E)]
        q_lost = [q for q in quotes if q.get("status") == "rejected" and _in(ist_day(q.get("rejected_at")), S, E)]
        decided = len(q_won) + len(q_lost)

        # ── stock ──
        inv = await db.inventory_items.find({**loc}, {"quantity": 1, "unit_price": 1, "reorder_level": 1}).to_list(50000)
        stock_value = sum(float(i.get("quantity") or 0) * float(i.get("unit_price") or 0) for i in inv if float(i.get("quantity") or 0) > 0)
        low_stock = sum(1 for i in inv if float(i.get("quantity") or 0) <= float(i.get("reorder_level") or 5))

        # ── cash & bank (company-wide) ──
        cb = await cash_book(db)
        bank = await db.account_entries.find_one({"entry_type": "account_balance"}, sort=[("entry_date", -1), ("created_at", -1)])

        # ── branches ──
        names = {str(x["_id"]): x.get("name") for x in await db.locations.find({}, {"name": 1}).to_list(500)}
        branches = sorted(({"id": k or None, "name": names.get(k) or ("Head office / no branch" if not k else "Branch"), "revenue": _r(v)}
                           for k, v in branch.items() if v), key=lambda x: -x["revenue"])

        target = resolve_target(await get_health_config(), scoped_loc) if p["key"] == "this_month" else None

        def pair(cur, prev):
            return {"value": _r(cur), "prev": _r(prev)}

        return {
            "period": p, "location_id": scoped_loc, "consolidated": not loc,
            "headline": {
                "revenue": pair(revenue("cur"), revenue("prev")),
                "received": pair(recv["cur"], recv["prev"]),
                "gross_profit": pair(gp["cur"], gp["prev"]),
                "spent": pair(spend["cur"], spend["prev"]),
                "cash_in_hand": {"value": cb["amount"], "counted": cb["counted"], "counted_on": cb["counted_on"]},
                "bank": {"value": _r((bank or {}).get("amount")), "as_of": (bank or {}).get("entry_date")},
                "owed_to_us": {"value": _r(owed), "customers": len(debtors)},
                "new_leads": pair(new_leads["cur"], new_leads["prev"]),
                "kw_won": pair(kw_won["cur"], kw_won["prev"]),
            },
            "target": {"target": target["target"], "achieved": _r(revenue("cur"))} if target and target.get("target") else None,
            "trend": [{"month": m, "revenue": _r(revenue(m)), "received": _r(recv[m]), "spent": _r(spend[m]), "gross_profit": _r(gp[m])} for m in months],
            "mix": [{"key": k, "label": lab, "value": _r(rev[("cur", k)])} for k, lab in (("sales", "Direct sales"), ("projects", "Solar projects"), ("online", "Online orders"))],
            "received_by_mode": sorted(({"mode": k, "value": _r(v)} for k, v in modes.items() if v), key=lambda x: -x["value"]),
            "pipeline": {
                "stages": [{"key": k, "label": lab, "count": stage[k]["count"], "value": _r(stage[k]["value"])} for k, lab in LEAD_STAGES],
                "lost": lost_leads, "quotes_open_value": _r(q_open), "quotes_won": len(q_won), "quotes_won_value": _r(sum(float(q.get("grand_total") or 0) for q in q_won)),
                "quote_win_rate": round(len(q_won) / decided * 100, 1) if decided else None,
            },
            "owed": {"bands": [{"key": k, "label": lab, "value": _r(aging[k])} for k, lab, *_ in AGE_BANDS],
                     "top": [{"name": n, "value": _r(v)} for n, v in sorted(debtors.items(), key=lambda x: -x[1])[:5]]},
            "spending": {"by_type": [{"key": k, "label": EXPENSE_LABEL[k], "value": _r(spend_type[k])} for k in EXPENSE_LABEL],
                         "purchases": pair(bought["cur"], bought["prev"]), "open_po_value": _r(open_po), "open_po_count": open_po_n},
            "projects": {"by_stage": [{"key": k, "count": v} for k, v in sorted(stage_count.items(), key=lambda x: -x[1])],
                         "kw_won": pair(kw_won["cur"], kw_won["prev"]), "kw_completed": pair(kw_done["cur"], kw_done["prev"])},
            "stock": {"value": _r(stock_value), "low": low_stock,
                      "top_items": [{"name": n, "revenue": _r(v["revenue"]), "units": round(v["units"], 2)} for n, v in sorted(items.items(), key=lambda x: -x[1]["revenue"])[:5]]},
            "branches": branches,
            "people": [{"name": n, "revenue": _r(v)} for n, v in sorted(people.items(), key=lambda x: -x[1])[:5] if v],
        }

    return router
