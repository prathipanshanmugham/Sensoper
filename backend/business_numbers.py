"""What was sold, what is in the pipeline and what is running low — worked out once, for every dashboard and report.

A sale of any kind becomes one row:
    day        the India date it was won or billed        value    what the customer pays, incl. GST
    stream     sales | projects | online | amc            net      the same before GST
    profit     on the part whose cost is known            known    that part, before GST
                                                          unknown  the part with no known cost (never counted as profit)

Counted once and only when it is real: cancelled and returned sales, unapproved projects, cancelled online orders and
cancelled maintenance contracts are left out. Orders confirmed in Odoo count like any other sale.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional

from dates import between, ist_day, today_ist
from project_numbers import FIELDS, WON, _f, is_won, margin_pct, project_kw, project_price, project_profit, project_system_type, project_taxable, won_day

STREAMS = [("sales", "Direct sales"), ("projects", "Solar projects"), ("online", "Online orders"), ("amc", "Maintenance (AMC)")]
DEAD_SALE = ("cancelled", "returned")
DEAD_ORDER = ("cancelled", "returned", "refunded")
NOT_STOCK = ("services", "service", "deliveries", "delivery", "expenses", "labour", "labor", "installation", "subcontractor")

SALE_FIELDS = {"sale_date": 1, "created_at": 1, "grand_total": 1, "taxable_value": 1, "gst_total": 1, "lines": 1, "sold_by": 1, "sold_by_name": 1, "location_id": 1,
               "source": 1, "sale_type": 1, "invoice_number": 1, "customer": 1, "status": 1, "lead_source": 1}


# ───────────── one row per sale ─────────────
def sale_day(s: Dict[str, Any]) -> str:
    return ist_day(s.get("sale_date")) or ist_day(s.get("created_at"))


def sale_net(s: Dict[str, Any]) -> float:
    if s.get("taxable_value") is not None:
        return _f(s["taxable_value"])
    return _f(s.get("grand_total")) - _f(s.get("gst_total"))


def line_profit(ln: Dict[str, Any]) -> Dict[str, float]:
    """A direct-sale line. Without a cost it has no known profit (it used to show as 100% profit, or 0 when it came from Odoo)."""
    net = _f(ln.get("line_total")) - _f(ln.get("gst_amount"))
    cost = _f(ln.get("cost_price")) * _f(ln.get("quantity"))
    return {"profit": net - cost, "known": net, "unknown": 0.0} if cost > 0 else {"profit": 0.0, "known": 0.0, "unknown": net}


def sale_profit(s: Dict[str, Any]) -> Dict[str, float]:
    out = {"profit": 0.0, "known": 0.0, "unknown": 0.0}
    for ln in s.get("lines") or []:
        for k, v in line_profit(ln).items():
            out[k] += v
    return {k: round(v, 2) for k, v in out.items()}


def person_key(name: Any) -> str:
    """One person, however their name was typed: "RAVI KUMAR", "Ravikumar" and "ravi  kumar" are the same."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def _row(stream, day, value, net, profit, loc=None, who=None, kw=0.0, ref=None, id_=None, **extra) -> Dict[str, Any]:
    return {"stream": stream, "day": day, "value": round(value, 2), "net": round(net, 2), "profit": profit["profit"], "known": profit["known"],
            "unknown": profit["unknown"], "location_id": str(loc or ""), "who": who, "who_id": None, "kw": kw, "ref": ref, "id": str(id_ or ""), **extra}


def project_row(p: Dict[str, Any]) -> Dict[str, Any]:
    c = p.get("customer") or {}
    return _row("projects", won_day(p), project_price(p), project_taxable(p), project_profit(p), p.get("location_id"), p.get("created_by_name"), project_kw(p),
                p.get("reference_number"), p.get("_id"), customer=c.get("name"), phone=c.get("phone"), completed=p.get("status") == "completed", items=[], who_id=p.get("created_by"), system=project_system_type(p))


def sale_row(s: Dict[str, Any]) -> Dict[str, Any]:
    c = s.get("customer") or {}
    return _row("sales", sale_day(s), _f(s.get("grand_total")), sale_net(s), sale_profit(s), s.get("location_id"), s.get("sold_by_name"), 0.0,
                s.get("invoice_number"), s.get("_id"), customer=c.get("name"), phone=c.get("phone"), odoo=s.get("source") == "odoo", lead_source=s.get("lead_source"), who_id=s.get("sold_by"),
                items=[{"name": l.get("name") or "Item", "value": _f(l.get("line_total")), "units": _f(l.get("quantity"))} for l in s.get("lines") or []])


def online_line(ln: Dict[str, Any], item: Optional[Dict[str, Any]] = None) -> Dict[str, float]:
    """A line of a marketplace order. Its price includes GST, so the profit is what is left after GST, the platform's commission and
    the item's cost; without a cost it has no known profit."""
    item = item or {}
    gross = _f(ln.get("quantity")) * _f(ln.get("sold_price"))
    gst = _f(ln.get("gst_percentage") if ln.get("gst_percentage") is not None else item.get("gst_percentage"))
    net, fee, cost = gross / (1 + gst / 100), _f(ln.get("commission_amount")), _f(ln.get("cost_price") or item.get("unit_price")) * _f(ln.get("quantity"))
    return {"gross": gross, "net": net, "fee": fee, "profit": net - fee - cost, "known": net, "unknown": 0.0} if cost > 0 else {"gross": gross, "net": net, "fee": fee, "profit": 0.0, "known": 0.0, "unknown": net}


async def sold(db, loc: Optional[Dict[str, Any]] = None, start: Optional[str] = None, end: Optional[str] = None,
               projects: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Every sale from `start` to `end` (India dates; either can be left out). `loc` is the branch filter
    (locations.location_scope_filter). Pass `projects` when they are already loaded."""
    loc = loc or {}
    rows: List[Dict[str, Any]] = []
    sq: Dict[str, Any] = {**loc, "status": {"$nin": list(DEAD_SALE)}}
    if start:
        sq["sale_date"] = {"$gte": start}
    async for s in db.sales.find(sq, SALE_FIELDS):
        r = sale_row(s)
        if between(r["day"], start, end):
            rows.append(r)
    if projects is None:
        projects = await db.projects.find({**loc, "status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
    for p in projects:
        if is_won(p):
            r = project_row(p)
            if between(r["day"], start, end):
                rows.append(r)
    async for o in db.ecommerce_orders.find({**loc, "order_status": {"$nin": list(DEAD_ORDER)}},
                                            {"order_date": 1, "created_at": 1, "order_total": 1, "location_id": 1, "platform_order_id": 1, "lines": 1}):
        day = ist_day(o.get("order_date") or o.get("created_at"))
        if between(day, start, end):
            parts = [online_line(ln) for ln in o.get("lines") or []]
            v = _f(o.get("order_total"))
            net = sum(x["net"] for x in parts) if parts else v
            rows.append(_row("online", day, v, net, {k: round(sum(x[k] for x in parts), 2) if parts else net if k == "unknown" else 0.0 for k in ("profit", "known", "unknown")}, o.get("location_id"), None, 0.0, o.get("platform_order_id"), o.get("_id"),
                             customer=None, phone=None, items=[]))
    gst, today = await amc_gst_pct(db), today_ist().isoformat()
    async for c in db.amc_contracts.find({**loc, "status": {"$ne": "cancelled"}}, AMC_FIELDS):
        v = contract_value(c, gst)
        day = ist_day(c.get("start_date") or c.get("created_at"))
        if v["net"] > 0 and day <= today and between(day, start, end):        # one renewed early counts from the day it starts
            rows.append(_row("amc", day, v["total"], v["net"], {"profit": 0.0, "known": 0.0, "unknown": v["net"]}, c.get("location_id"), c.get("created_by"), 0.0,
                             c.get("contract_number"), c.get("_id"), customer=c.get("customer_name"), phone=c.get("contact"), items=[]))
    return rows


AMC_FIELDS = {"start_date": 1, "end_date": 1, "created_at": 1, "annual_value": 1, "duration_months": 1, "gst_pct": 1, "contract_number": 1, "location_id": 1,
              "customer_name": 1, "contact": 1, "created_by": 1, "status": 1, "project_id": 1}


async def amc_gst_pct(db) -> float:
    s = await db.amc_settings.find_one({"key": "defaults"}, {"gst_pct": 1}) or {}
    return _f(s["gst_pct"]) if s.get("gst_pct") is not None else 18.0


def contract_value(c: Dict[str, Any], default_gst: float = 18.0) -> Dict[str, float]:
    """What a maintenance contract is worth over its whole term. The yearly value is typed before GST."""
    net = round(_f(c.get("annual_value")) * max(_f(c.get("duration_months")) or 12, 1) / 12, 2)
    pct = _f(c["gst_pct"]) if c.get("gst_pct") is not None else default_gst
    gst = round(net * pct / 100, 2)
    return {"net": net, "gst": gst, "total": round(net + gst, 2)}


def total(rows: Iterable[Dict[str, Any]], key: str = "value") -> float:
    return round(sum(r[key] for r in rows), 2)


def summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    known = total(rows, "known")
    profit = total(rows, "profit")
    return {"value": total(rows), "net": total(rows, "net"), "profit": profit, "known": known, "unknown": total(rows, "unknown"),
            "margin_pct": margin_pct(profit, known), "count": len(rows)}


def by_person(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Who sold how much. The same person under two spellings (or two logins) is one row, named as most often written."""
    val: Dict[str, float] = defaultdict(float)
    n: Dict[str, int] = defaultdict(int)
    names: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        k = person_key(r.get("who"))
        if not k:
            continue
        val[k] += r["value"]
        n[k] += 1
        names[k][str(r["who"]).strip()] += 1
    best = {k: max(v.items(), key=lambda x: (x[1], not x[0].isupper()))[0] for k, v in names.items()}
    return sorted(({"name": best[k], "value": round(v, 2), "count": n[k]} for k, v in val.items()), key=lambda x: -x["value"])


def win_rate(won: int, lost: int) -> Optional[float]:
    """Of the ones decided, how many were won; None when nothing has been decided."""
    return round(won / (won + lost) * 100, 1) if won + lost else None


# ───────────── pipeline ─────────────
OPEN_LEADS = ("new", "contacted", "site_visit", "quoted")
OPEN_QUOTES = ("sent", "accepted")


async def pipeline(db, loc: Optional[Dict[str, Any]] = None, projects: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Business that could still come in, today. Three separate counts (one customer can be in more than one, so they are not
    added up): open leads, quotations waiting for an answer, projects waiting for approval."""
    loc = loc or {}
    leads = await db.website_leads.find({**loc, "status": {"$in": list(OPEN_LEADS)}, "merged_into": {"$exists": False}}, {"status": 1, "value": 1}).to_list(None)
    quotes = await db.material_quotes.find({**loc, "status": {"$in": list(OPEN_QUOTES)}}, {"grand_total": 1, "status": 1, "source": 1, "odoo": 1}).to_list(None)
    if projects is None:
        projects = await db.projects.find({**loc, "status": {"$in": ["draft", "submitted"]}, "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
    waiting = [p for p in projects if p.get("status") == "submitted"]
    drafts = [p for p in projects if p.get("status") == "draft" and project_price(p) > 0]
    return {"leads": {"count": len(leads), "value": round(sum(_f(x.get("value")) for x in leads), 2),
                      "by_stage": {k: sum(1 for x in leads if x.get("status") == k) for k in OPEN_LEADS}},
            "quotes": {"count": len(quotes), "value": round(sum(_f(q.get("grand_total")) for q in quotes), 2)},
            "projects": {"count": len(waiting), "value": round(sum(project_price(p) for p in waiting), 2)},
            "drafts": {"count": len(drafts), "value": round(sum(project_price(p) for p in drafts), 2)}}


# ───────────── stock ─────────────
def is_stock_item(i: Dict[str, Any]) -> bool:
    """Something that sits on a shelf — not a service, delivery charge or a price-list placeholder."""
    return i.get("active") is not False and not i.get("is_service") and str(i.get("category") or "").lower() not in NOT_STOCK


def sell_price(i: Dict[str, Any]) -> float:
    """What the item sells for before GST: its cost plus its margin (at cost when no margin is set)."""
    return round(_f(i.get("unit_price")) * (1 + _f(i.get("margin_pct")) / 100), 2)


def low_level(i: Dict[str, Any]) -> float:
    """Warn at or below this many; 0 = never warn for this item."""
    return _f(i.get("reorder_level"))


def is_low(i: Dict[str, Any], moved: Optional[Iterable[str]] = None) -> bool:
    """At or below its "warn at" level. An item that has never been in stock (a product that only came in from Odoo or a price
    list) isn't low, it was never kept: `moved` holds the ids that have had stock."""
    if not is_stock_item(i) or low_level(i) <= 0:
        return False
    qty = _f(i.get("quantity"))
    if qty > low_level(i):
        return False
    return qty != 0 or moved is None or str(i.get("_id") or i.get("id")) in set(moved)


async def ever_in_stock(db) -> set:
    """Ids of the items that have had stock at some time."""
    ids = set(await db.inventory_movements.distinct("inventory_item_id"))
    async for t in db.inventory_transactions.find({"quantity": {"$nin": [0, 0.0, None]}}, {"item_id": 1}):
        ids.add(t.get("item_id"))
    return {str(x) for x in ids if x}


async def low_stock(db, loc: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    moved = await ever_in_stock(db)
    items = await db.inventory_items.find({**(loc or {}), "active": {"$ne": False}}, {"name": 1, "sku_code": 1, "category": 1, "quantity": 1, "reorder_level": 1, "unit_price": 1,
                                                                                    "zone": 1, "location_id": 1, "active": 1, "is_service": 1, "supplier": 1}).to_list(None)
    return sorted((i for i in items if is_low(i, moved)), key=lambda i: (_f(i.get("quantity")) / low_level(i), str(i.get("name") or "")))


def stock_value(items: Iterable[Dict[str, Any]]) -> float:
    """What the stock cost. A negative quantity (sold before it was received) isn't worth less than nothing."""
    return round(sum(max(_f(i.get("quantity")), 0) * _f(i.get("unit_price")) for i in items if is_stock_item(i)), 2)
