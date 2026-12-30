"""The Reports page: one function per report. Each reads the same sales, receipts, dues, costs and stock as Home, Accounts and the
CEO report (business_numbers, money, buying, stock, amc_terms), so a figure can't differ between two pages.

Dates are India days, both ends included; without dates a report covers everything. A report with nothing in it returns no rows —
the page says so (they used to return a made-up row of zeros, which then went into the Excel file).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional

from bson import ObjectId

import branch_profit as branches
import channels
import collect
import consumption
import money
import performance
from audit_rules import is_done, late_points, open_points
from business_numbers import DEAD_ORDER, DEAD_SALE, STREAMS, by_person, is_stock_item, low_level, low_stock, online_line, sale_day, sale_net, sold, summary, total, win_rate
from buying import bought, is_rfq, pair_duplicates, po_day, po_net, po_total
from dates import between, days_between, fy_start, ist_day, months_back, to_day, today_ist
from project_numbers import FIELDS, WON, _f, installed_day, is_won, margin_pct, project_kw, project_price, project_system_type, won_day

STREAM = {**dict(STREAMS), "projects": "Solar project", "sales": "Direct sale", "online": "Online order", "amc": "Maintenance contract"}


@dataclass
class Ask:
    """What was asked for: the branch filter, the period and the filters on the page."""
    db: Any
    user: Dict[str, Any]
    loc: Dict[str, Any] = field(default_factory=dict)
    start: Optional[str] = None
    end: Optional[str] = None
    system_type: Optional[str] = None
    status: Optional[str] = None
    project_id: Optional[str] = None
    movement_type: Optional[str] = None
    district: Optional[str] = None
    speciality: Optional[str] = None
    platform_id: Optional[str] = None
    category: Optional[str] = None
    supplier: Optional[str] = None

    def has(self, day: Any) -> bool:
        return True if not (self.start or self.end) else between(ist_day(day), self.start, self.end)

    def dated(self, key: str) -> Dict[str, Any]:
        """The period on a field that holds plain days."""
        q = {k: v for k, v in (("$gte", self.start), ("$lte", self.end)) if v}
        return {key: q} if q else {}

    async def projects(self, **more) -> List[Dict[str, Any]]:
        q: Dict[str, Any] = {**self.loc, "deleted_at": {"$exists": False}, **more}
        if self.project_id and ObjectId.is_valid(self.project_id):
            q["_id"] = ObjectId(self.project_id)
        if self.status:
            q["status"] = self.status
        rows = await self.db.projects.find(q, {**FIELDS, "rejected_at": 1, "updated_at": 1, "customer_feedback": 1}).to_list(None)
        return [p for p in rows if not self.system_type or project_system_type(p) == self.system_type]

    async def sold(self) -> List[Dict[str, Any]]:
        rows = await sold(self.db, self.loc, self.start, self.end)
        return [r for r in rows if r["stream"] == "projects" and r["system"] == self.system_type] if self.system_type else rows


def _out(title: str, summary_: Dict[str, Any], tabs: Any, chart: Any = (), **more) -> Dict[str, Any]:
    """tabs: rows, or {tab name: rows} — the first tab opens by itself."""
    tabs = tabs if isinstance(tabs, dict) else {"all": tabs}
    return {"title": title, "summary": summary_, "tables": tabs, "chart_data": chart if isinstance(chart, list) else _bars(chart), **more}


def _bars(d: Any, top: int = 10) -> List[Dict[str, Any]]:
    rows = [{"name": str(k)[:24], "value": round(v, 1) if isinstance(v, float) else v} for k, v in dict(d).items() if v]
    return sorted(rows, key=lambda r: -r["value"])[:top]


def _months(d: Dict[str, float], n: int = 12) -> List[Dict[str, Any]]:
    """One bar a month, none skipped."""
    if not d:
        return []
    return [{"name": to_day(f"{m}-01").strftime("%b %y"), "value": round(d.get(m, 0.0))} for m in months_back(max(d) + "-01", n) if m >= min(d)]


def _name(x: Any) -> str:
    return str(x or "").strip() or "—"


def _pct(part: float, whole: float) -> Optional[float]:
    return round(part / whole * 100, 1) if whole else None


def _avg(values: Iterable[float], n: int = 1) -> Optional[float]:
    v = [float(x) for x in values]
    return round(sum(v) / len(v), n) if v else None


# ───────────── sales and money ─────────────
async def sales_revenue(a: Ask) -> Dict[str, Any]:
    rows = sorted(await a.sold(), key=lambda r: r["day"], reverse=True)
    s = summary(rows)
    asked = [p for p in await a.projects() if a.has(p.get("created_at"))]
    lost = sum(1 for p in await a.projects() if p.get("status") == "rejected" and a.has(p.get("rejected_at") or p.get("updated_at")))
    won = sum(1 for r in rows if r["stream"] == "projects")
    heard = await channels.first_heard(a.db)
    who = lambda r: channels.label(heard.get(money.customer_key(r.get("customer"), r.get("phone"))))  # noqa: E731
    src: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"leads": 0, "customers": set(), "revenue": 0.0})
    async for x in a.db.website_leads.find({**a.loc, "merged_into": {"$exists": False}}, {"channel": 1, "source": 1, "created_at": 1}):
        if a.has(x.get("created_at")):
            from crm import channel_of
            src[channels.label(channel_of(x))]["leads"] += 1
    month: Dict[str, float] = defaultdict(float)
    for r in rows:
        src[who(r)]["customers"].add(money.customer_key(r.get("customer"), r.get("phone")))
        src[who(r)]["revenue"] += r["value"]
        month[r["day"][:7]] += r["value"]
    return _out("Sales & Revenue Report", {"revenue": round(s["value"]), "revenue_before_gst": round(s["net"]), "sales_count": s["count"], "projects_won_count": won, "win_rate_pct": win_rate(won, lost) or 0},
                {"sales": [{"date": r["day"], "customer": _name(r.get("customer")), "ref": r["ref"], "type": STREAM[r["stream"]], "sold_by": _name(r["who"]), "source": who(r), "before_gst": round(r["net"]), "total": round(r["value"])} for r in rows],
                 "by_person": [{"person": p["name"], "sales": p["count"], "revenue": round(p["value"])} for p in by_person(rows)],
                 "lead_sources": sorted(({"source": k, "leads": v["leads"], "customers": len(v["customers"]), "revenue": round(v["revenue"])} for k, v in src.items()), key=lambda r: (-r["revenue"], -r["leads"])),
                 "quotations": [{"date": ist_day(p.get("created_at")), "customer": _name((p.get("customer") or {}).get("name")), "ref": p.get("reference_number"), "status": p.get("status"), "kw": project_kw(p),
                                 "price": round(project_price(p)), "made_by": _name(p.get("created_by_name"))} for p in sorted(asked, key=lambda p: str(p.get("created_at")), reverse=True)]}, _months(month))


async def profit_leakage(a: Ask) -> Dict[str, Any]:
    """Profit against the lowest margin allowed (Alerts → Settings). Only what has a cost can be judged; the rest is shown apart."""
    from credit_interest import effective_rate, interest_cost, load_rate_inputs
    limits = await a.db.settings.find_one({"type": "thresholds"}) or {}
    floor = _f(limits.get("min_margin_pct") if limits.get("min_margin_pct") is not None else 8)
    rows, short = [], 0.0
    sales = [r for r in await a.sold() if r["stream"] in ("projects", "sales")]
    for r in sorted(sales, key=lambda r: r["day"], reverse=True):
        pct, leak = margin_pct(r["profit"], r["known"]), round(max(floor / 100 * r["known"] - r["profit"], 0)) if r["known"] else 0
        short += leak
        rows.append({"date": r["day"], "customer": _name(r.get("customer")), "ref": r["ref"], "type": STREAM[r["stream"]], "total": round(r["value"]), "gst": round(r["value"] - r["net"]), "before_gst": round(r["net"]),
                     "profit": round(r["profit"]) if r["known"] else None, "margin_pct": pct, "cost_not_known": round(r["unknown"]) or None, "short_of_the_lowest_margin": leak or None,
                     "check": "Sold below cost" if pct is not None and pct < 0 else f"Below {floor:g}%" if leak else "Cost missing" if r["unknown"] else ""})
    s = summary(sales)
    use = consumption.by_item((await _material(a)).values())
    rates = await load_rate_inputs(a.db)
    late, per = [], defaultdict(lambda: {"records": 0, "balance": 0.0, "interest_cost": 0.0})
    for d in await money.dues(a.db, a.loc):
        if d["overdue_days"] <= 0:
            continue
        rate = effective_rate({"interest_rate_override": d.get("interest_rate_override"), "customer_name": d["customer"]}, rates["default_pct"], rates["customer_rates"])
        cost = interest_cost(d["balance"], rate["monthly_pct"], d["overdue_days"])
        late.append({"customer": d["customer"], "ref": d["ref"], "balance": round(d["balance"]), "due_on": d["due_on"], "days_late": d["overdue_days"], "monthly_rate_pct": rate["monthly_pct"], "interest_cost": round(cost)})
        p = per[d["customer"]]
        p["records"], p["balance"], p["interest_cost"] = p["records"] + 1, p["balance"] + d["balance"], p["interest_cost"] + cost
    late.sort(key=lambda r: -r["interest_cost"])
    held = sum(r["interest_cost"] for r in late)
    return _out("Profit & Leakage Report", {"sales_before_gst_value": round(s["net"]), "profit_value": round(s["profit"]), "margin_pct": s["margin_pct"] if s["margin_pct"] is not None else 0, "cost_not_known_value": round(s["unknown"]),
                                            "short_of_lowest_margin_value": round(short), "credit_interest_cost": round(held)},
                {"profit": rows, "material_variance": [{"item": x["item"], "estimated": x["quoted"], "actual": x["actual"], "variance": round(x["actual"] - x["quoted"], 2), "wastage": round(x["damaged"] + x["missing"], 2)} for x in use],
                 "credit_interest": late, "credit_by_customer": sorted(({"customer": k, "bills": v["records"], "balance": round(v["balance"]), "interest_cost": round(v["interest_cost"])} for k, v in per.items()), key=lambda r: -r["interest_cost"])},
                {"Profit": round(max(s["profit"], 0)), "Cost": round(s["known"] - s["profit"]), "Cost not known": round(s["unknown"]), "GST": round(s["value"] - s["net"]), "Short of the lowest margin": round(short), "Credit interest": round(held)})


async def project_costs(a: Ask) -> Dict[str, Any]:
    """What each won project really cost (goods sent, subcontractors, money spent for the site) against its quotation. A finished job
    counts in the period it was finished, a running one in the period it was won."""
    import project_costs as costs
    q: Dict[str, Any] = {**a.loc, "deleted_at": {"$exists": False}, "status": {"$in": list(WON)}}
    ps = [p for p in await a.db.projects.find(q, costs.NEED).to_list(None)
          if (not a.system_type or project_system_type(p) == a.system_type) and a.has(installed_day(p) or won_day(p))]
    pics = await costs.of_projects(a.db, ps)
    done, running = [], []
    for p in sorted(ps, key=lambda p: installed_day(p) or won_day(p), reverse=True):
        x = pics[str(p["_id"])]
        part = {r["key"]: r["actual"] for r in x["parts"]}
        row = {"customer": _name((p.get("customer") or {}).get("name")), "ref": p.get("reference_number"), "project_id": str(p["_id"]), "price_before_gst": round(x["price"]), "material": round(part["material"]), "labour": round(part["labour"]),
               "transport": round(part["transport"]), "other_costs": round(part["other"]), "not_entered_yet": round(x["missing_cost"]) or None, "profit": round(x["profit"]) if not x["not_known"] else None, "margin_pct": x["margin_pct"] if not x["not_known"] else None,
               "quoted_profit": round(x["quoted_profit"]) if x["quoted_profit"] is not None else None, "check": "Cost not known: " + ", ".join(x["not_known"][:3]) if x["not_known"] else "" if x["complete"] else "Not entered: " + ", ".join(m["what"] for m in x["missing"][:3])}
        (done if x["finished"] else running).append(row)
    know = [r for r in done if r["profit"] is not None]
    value = sum(r["price_before_gst"] for r in know)
    return _out("Project profit, actual", {"finished_projects_count": len(done), "sales_before_gst_value": round(sum(r["price_before_gst"] for r in done)), "cost_so_far_value": round(sum(r["material"] + r["labour"] + r["transport"] + r["other_costs"] for r in done)),
                                           "not_entered_yet_value": round(sum(r["not_entered_yet"] or 0 for r in done)), "profit_value": round(sum(r["profit"] for r in know)), "margin_pct": margin_pct(sum(r["profit"] for r in know), value) or 0},
                {"finished": done, "running_projects": running},
                {k: sum(r[f] for r in done) for k, f in (("Material", "material"), ("Labour", "labour"), ("Transport", "transport"), ("Other costs", "other_costs"))})


async def subsidy_papers(a: Ask) -> Dict[str, Any]:
    """Subsidy and net meter of every won project: the step each is at, whose turn it is, how long it waits."""
    import paperwork
    rows = [r for r in await paperwork.board(a.db, a.loc) if not a.end or any(not s["done_on"] or s["done_on"] <= a.end for s in r["steps"])]
    s = paperwork.summary(rows, (a.start or fy_start(today_ist()).isoformat()))
    line = lambda r: {"customer": r["customer"], "project": r["ref"], "system_kw": r["kw"], "next_step": r["now_text"], "turn": {"us": "Us", "eb": "EB", "gov": "Scheme"}.get(r["who"], ""), "waiting_days": r["waiting"], "late": r["late"], "application_number": r["application_number"], "subsidy_amount": r["amount"] or None, "looked_after_by": r["owner_name"] or "", "last_note": (r["last_note"] or {}).get("what") or ""}  # noqa: E731
    dates = lambda r: {"customer": r["customer"], "project": r["ref"], **{x["label"].lower().replace(" ", "_"): x["done_on"] for x in r["steps"]}}  # noqa: E731
    return _out("Subsidy and net meter", {"open_count": s["open"], "late_count": s["late"], "our_turn_count": s["ours"], "with_the_eb_count": s["eb"], "subsidy_still_to_come_value": s["to_come"], "subsidy_received_value": s["received"]},
                {"open": [line(r) for r in rows if not r["finished"]], "done": [line(r) for r in rows if r["finished"]], "home_dates": [dates(r) for r in rows if r["track"] == "home"], "meter_dates": [dates(r) for r in rows if r["track"] == "meter"]}, Counter(r["now_text"] for r in rows if not r["finished"]))


async def serial_numbers(a: Ask) -> Dict[str, Any]:
    """Every panel, inverter and battery with its number: in the store, at sites and sold, and the warranty claims."""
    import serials
    rows = await serials.view(a.db, await a.db.serials.find(a.loc).sort([("item_name", 1), ("serial", 1)]).to_list(None))
    say = lambda v: "DCR" if v else "NDCR" if v is False else ""  # noqa: E731
    inside = lambda d: (not a.start or (d or "") >= a.start) and (not a.end or (d or "") <= a.end)  # noqa: E731
    out = [r for r in rows if r["at"] in ("project", "sale") and inside(r["installed_on"] or r["out_on"] or "")]
    full = lambda r: {"serial_number": r["serial"], "item": r["item_name"], "dcr": say(r["dcr"]), "customer": r["where"], "result": r["state"], "date": r["installed_on"] or r["out_on"], "supplier": r["supplier"] or "", "warranty_until": r["warranty"]["until"]}  # noqa: E731
    ends = [r for r in rows if r["at"] in ("project", "sale") and r["warranty"]["left_days"] is not None and 0 <= r["warranty"]["left_days"] <= 90]
    return _out("Serial numbers", {"in_store_count": sum(r["at"] == "store" for r in rows), "at_sites_count": sum(r["at"] == "project" for r in rows), "sold_count": sum(r["at"] == "sale" for r in rows), "dcr_panels_count": sum(r["dcr"] is True for r in rows), "ndcr_panels_count": sum(r["dcr"] is False for r in rows), "warranty_claims_open_count": sum(bool(r["claim"]) for r in rows)}, {
        "out": [full(r) for r in out], "in_store": [{"serial_number": r["serial"], "item": r["item_name"], "dcr": say(r["dcr"]), "came_on": r["in_on"], "supplier": r["supplier"] or "", "purchase": r["po_number"] or ""} for r in rows if r["at"] == "store"],
        "claims": [{"serial_number": r["serial"], "item": r["item_name"], "customer": r["where"], "problem": r["claim"]["problem"], "claimed_on": r["claim"]["on"], "from": r["claim"].get("supplier") or "", "claim_number": r["claim"].get("claim_no") or ""} for r in rows if r["claim"]],
        "warranty_ending": [full(r) for r in sorted(ends, key=lambda r: r["warranty"]["left_days"])]}, Counter(r["state"] for r in rows))


async def odoo_match(a: Ask) -> Dict[str, Any]:
    """Odoo against what is entered here (Accounts → Match with Odoo): one tab for each kind of record, the open differences first."""
    import odoo_match as match
    from locations import location_allowed
    say = {"same": "Same", "differs": "Differs", "maybe": "Maybe the same", "only_odoo": "Only in Odoo", "only_here": "Only here", "order": "Odoo order shown here", "not_billed": "No bill in Odoo"}
    what = {"total": "total", "paid": "paid", "gst": "GST", "order": "order and bill", "gst_rate": "GST rate", "cost": "cost", "price": "selling price", "stock": "stock", "returned": "returned here", "cancelled": "cancelled here"}
    got, tabs, count = await match.compare(a.db, a.start), {}, Counter()
    for k, rows in got.items():
        rows = [r for r in rows if all(location_allowed(a.user, (r[s] or {}).get("location_id")) for s in ("odoo", "here")) and (not a.end or ((r["odoo"] or r["here"]).get("day") or "") <= a.end)]
        rows.sort(key=lambda r: (r["state"] in ("same", "order") or bool(r["fine"]), r["state"], (r["odoo"] or r["here"]).get("day") or ""))
        count.update(say[r["state"]] for r in rows if r["state"] in match.OPEN and not r["fine"])
        if k == "items":
            tabs[k] = [{"item": r["here"]["who"], "code": r["here"]["number"], "result": say[r["state"]], "difference": "; ".join(f"{what[d['what']]} {d['odoo']:g} in Odoo, {d['here']:g} here" for d in r["diffs"])} for r in rows if r["diffs"]]
        else:
            tabs[k] = [{"date": (r["odoo"] or r["here"]).get("day"), "name": (r["odoo"] or r["here"]).get("who"), "result": "Left as it is" if r["fine"] and r["state"] in match.OPEN else say[r["state"]], "in_odoo": (r["odoo"] or {}).get("number") or "", "odoo_amount": (r["odoo"] or {}).get("amount"),
                        "here": (r["here"] or {}).get("number") or (r["here"] or {}).get("label") or "", "our_amount": (r["here"] or {}).get("amount"), "difference": "; ".join(f"{what[d['what']]} {money.money(d['odoo'])} in Odoo, {money.money(d['here'])} here" for d in r["diffs"]) or (r["fine"] or {}).get("note", "")} for r in rows]
    s = {k: match.summary(v) for k, v in got.items()}
    return _out("Match with Odoo", {"still_to_settle_count": sum(x["open"] for x in s.values()), "same_count": sum(x["same"] + x["order"] for x in s.values()), "bills_only_in_odoo_value": (s.get("sales") or {}).get("only_odoo_total", 0), "bills_only_here_value": (s.get("sales") or {}).get("only_here_total", 0),
                                    "payments_only_in_odoo_value": (s.get("received") or {}).get("only_odoo_total", 0), "payments_only_here_value": (s.get("received") or {}).get("only_here_total", 0)}, tabs or {"sales": []}, count)


async def customer_credit(a: Ask) -> Dict[str, Any]:
    """Who owes what today, from the same list as Accounts → Customer dues: by customer and age, with what they promised. The period
    is for the promises and the calls; what is owed is owed whenever it was billed."""
    kind = {"credit": "Bill", "sale": "Direct sale", "project": "Solar project", "amc": "Maintenance contract", "odoo": "Odoo invoice"}
    all_ = await money.dues(a.db, a.loc)
    row = lambda d: {"customer": d["customer"], "phone": d["phone"], "type": kind.get(d["type"], d["type"]), "ref": d["ref"], "total": round(d["total"]), "paid": round(d["paid"]), "balance": round(d["balance"]),  # noqa: E731
                     "billed_on": d["billed_on"], "due_on": d["due_on"], "days_late": d["overdue_days"]}
    now, run = [d for d in all_ if not d["running"]], [d for d in all_ if d["running"]]
    who, owed = await collect.customers(a.db, a.loc), money.owed_summary(all_)
    people = sorted(who["rows"], key=lambda r: (-r["late"], -r["owed"]))
    said = [c for c in await collect.said(a.db, who["rows"]) if a.has(c["day"])]
    ageing = [{"customer": r["name"], "phone": r["phone"], **{f"{'over_90' if k == '90_plus' else 'up_to_30' if k == '0_30' else f'from_{k[:2]}_to_{k[3:]}'}_days_amount": round(v) for k, v in r["bands"].items()}, "total": round(r["owed"]), "late_amount": round(r["late"]), "days_late": r["overdue_days"],
               "last_asked": (r["last"] or {}).get("day"), "promised_amount": round(r["promise"]["promise_amount"]) if r["promise"] else None, "promised_for": (r["promise"] or {}).get("promise_on"),
               "promise": collect.RESULT[r["promise"]["result"]] if r["promise"] else "", "ask_again_on": r["next_on"]} for r in people]
    return _out("Customer Credit Report", {"outstanding": round(owed["total"]), "overdue_amount": round(owed["overdue"]), "customers_count": owed["customers"], "ask_today_count": who["summary"]["today"],
                                           "promised_amount": round(who["summary"]["promised_amount"]), "running_projects_balance": round(owed["running"])},
                {"ageing": ageing, "to_collect": [row(d) for d in now], "late": [row(d) for d in now if d["overdue_days"] > 0], "running_projects": [{k: v for k, v in row(d).items() if k not in ("due_on", "days_late")} for d in run],
                 "promises": [{"promised_on": c["day"], "customer": c["name"], "promised_amount": round(c["promise_amount"]), "promised_for": c["promise_on"], "came_amount": round(c["got"]), "result": collect.RESULT[c["result"]], "asked_by": c["by"], "note": c["text"] or ""} for c in said if c["promise_on"]],
                 "calls": [{"date": c["day"], "customer": c["name"], "how": collect.HOW.get(c["how"], c["how"]), "said": collect.SAID.get(c["said"], collect.SAID["other"])[0], "note": c["text"] or "", "ask_again_on": c["promise_on"] or c["next_on"], "asked_by": c["by"]} for c in said]},
                [{"name": b["label"], "value": round(b["value"])} for b in owed["bands"] if b["value"]])


async def expenses(a: Ask) -> Dict[str, Any]:
    """What the business spent to run. Paying a supplier or a loan's principal moves money but isn't an expense, so those are under Accounts → Money out."""
    rows = sorted((r for r in await money.outflows(a.db, a.loc, a.start, a.end) if r["cost"]), key=lambda r: r["day"], reverse=True)
    kinds: Dict[str, float] = defaultdict(float)
    month: Dict[str, float] = defaultdict(float)
    for r in rows:
        kinds[money.KIND_LABEL.get(r["kind"], r["kind"])] += r["amount"]
        month[r["day"][:7]] += r["amount"]
    return _out("Expenses Report", {"total_spent_amount": round(sum(kinds.values())), **{f"{k.lower().replace(' ', '_')}_amount": round(v) for k, v in sorted(kinds.items(), key=lambda x: -x[1])[:5]}},
                {"all": [{"date": r["day"], "type": money.KIND_LABEL.get(r["kind"], r["kind"]), "for": _name(r["what"]), "ref": r["ref"] or "", "paid_by": money.MODE_LABEL.get(r["mode"], r["mode"]), "amount": round(r["amount"], 2)} for r in rows],
                 "by_type": [{"type": k, "amount": round(v), "share_pct": _pct(v, sum(kinds.values()))} for k, v in sorted(kinds.items(), key=lambda x: -x[1])],
                 "by_month": [{"month": m, "amount": round(v)} for m, v in sorted(month.items(), reverse=True)]}, dict(kinds))


async def operational_expense(a: Ask) -> Dict[str, Any]:
    es = [e async for e in a.db.account_entries.find({"entry_type": "operational_expense", **a.dated("entry_date")}).sort("entry_date", -1) if money._in_branch(a.loc, e.get("location_id"))]
    month: Dict[str, float] = defaultdict(float)
    kinds: Dict[str, float] = defaultdict(float)
    for e in es:
        month[str(e.get("entry_date"))[:7]] += _f(e.get("amount"))
        kinds[_name(e.get("category")).replace("—", "Not said")] += _f(e.get("amount"))
    spent = sum(month.values())
    return _out("Operational Expense Report", {"total_expense": round(spent, 2), "entries_count": len(es), "average_amount": round(spent / len(es), 2) if es else 0, "months_count": len(month)},
                {"all": [{"date": ist_day(e.get("entry_date")), "for": _name(e.get("description")), "paid_by": money.MODE_LABEL.get(money.mode_of(e.get("paid_by"))), "amount": round(_f(e.get("amount")), 2), "entered_by": e.get("entered_by") or ""} for e in es],
                 "by_month": [{"month": m, "amount": round(v)} for m, v in sorted(month.items(), reverse=True)]}, _months(month))


async def fixed_costs(a: Ask) -> Dict[str, Any]:
    """Rent, EB, software and the like: the list, every due day of the period with what was paid, and month by month."""
    import fixed_costs as fixed
    says = {"paid": "Paid", "part": "Paid in part", "skipped": "Wasn't due", "late": "Missed", "due": "Due now", "later": "To come"}
    today, rows, days = today_ist(), await fixed.rows_of(a.db, a.loc), []
    month: Dict[str, Dict[str, float]] = defaultdict(lambda: {"due_amount": 0.0, "paid": 0.0, "missed_amount": 0.0})
    kinds: Dict[str, float] = defaultdict(float)
    lst = []
    for r in rows:
        v = r["view"]
        mine = [d for d in fixed.days_of(r["cost"], r["entries"], today, to_day(a.end) or today) if a.has(d["due"])]
        for d in mine:
            days.append({"due": d["due"], "cost": v["name"], "branch": v["branch"] or "Every branch", "amount": d["usual"], "paid": d["paid"], "paid_on": d["paid_on"] or "", "days_late": max(0, days_between(d["due"], d["paid_on"] or today.isoformat())) if d["state"] in ("paid", "part", "late") else 0, "status": says[d["state"]]})
            if d["state"] != "skipped":
                m = month[d["due"][:7]]
                m["due_amount"], m["paid"], m["missed_amount"] = m["due_amount"] + (d["paid"] if d["state"] == "paid" else d["usual"]), m["paid"] + d["paid"], m["missed_amount"] + (d["left"] if d["state"] == "late" else 0)
        if not v["stopped"]:
            kinds[v["kind_label"]] += v["per_month"]
        lst.append({"cost": v["name"], "kind": v["kind_label"], "branch": v["branch"] or "Every branch", "comes": v["every_label"].capitalize(), "amount": v["amount"], "per_month_amount": 0 if v["stopped"] else v["per_month"], "next_due": v["next_due"] or "", "paid": round(sum(d["paid"] for d in mine), 2),
                    "missed_amount": round(sum(d["left"] for d in mine if d["state"] == "late"), 2), "status": "Stopped" if v["stopped"] else "Missed" if v["state"] == "late" else "To pay" if v["state"] == "due" else "Up to date"})
    t = fixed.totals(rows, today)
    return _out("Fixed Costs Report", {"fixed_costs_count": t["count"], "per_month_amount": t["per_month"], "per_year_amount": t["per_year"], "paid_amount": round(sum(d["paid"] for d in days), 2), "missed_amount": round(sum(x["missed_amount"] for x in lst), 2)} if rows else {},
                {"list": lst, "due_days": sorted(days, key=lambda d: (d["due"], d["cost"]), reverse=True), "by_month": [{"month": m, **{k: round(x, 2) for k, x in v.items()}} for m, v in sorted(month.items(), reverse=True)]}, [{"name": k, "value": round(v)} for k, v in sorted(kinds.items(), key=lambda x: -x[1])])


async def compliance_tax(a: Ask) -> Dict[str, Any]:
    """GST on bills that were raised, against GST on purchases. (It used to add up the GST of drafts and rejected quotations.)"""
    from gst_book import gst_months
    bills = []
    async for s in a.db.sales.find({**a.loc, "status": {"$nin": list(DEAD_SALE)}}):
        if a.has(sale_day(s)):
            c = s.get("customer") or {}
            bills.append({"date": sale_day(s), "invoice": s.get("invoice_number"), "customer": _name(c.get("name")), "gstin": c.get("gstin") or "", "type": "Direct sale (Odoo)" if s.get("source") == "odoo" else "Direct sale",
                          "taxable": round(sale_net(s), 2), "cgst": round(_f(s.get("cgst")), 2), "sgst": round(_f(s.get("sgst")), 2), "igst": round(_f(s.get("igst")), 2), "gst": round(_f(s.get("gst_total")), 2), "total": round(_f(s.get("grand_total")), 2)})
    async for i in a.db.project_invoices.find({"invoice_number": {"$exists": True}, "status": {"$ne": "cancelled"}}):
        if a.has(i.get("invoice_date")) and money._in_branch(a.loc, i.get("location_id")):
            c, tax = i.get("customer") or {}, [_f(i.get(k)) for k in ("total_cgst", "total_sgst", "total_igst")]
            bills.append({"date": ist_day(i.get("invoice_date")), "invoice": i.get("invoice_number"), "customer": _name(c.get("name")), "gstin": c.get("gstin") or i.get("customer_gstin") or "", "type": "Solar project",
                          "taxable": round(_f(i.get("grand_total")) - sum(tax), 2), "cgst": round(tax[0], 2), "sgst": round(tax[1], 2), "igst": round(tax[2], 2), "gst": round(sum(tax), 2), "total": round(_f(i.get("grand_total")), 2)})
    bills.sort(key=lambda r: (r["date"], str(r["invoice"])), reverse=True)
    buys = sorted(await bought(a.db, a.loc, a.start, a.end), key=lambda r: r["day"], reverse=True)
    out, inp = total(bills, "gst"), total(buys, "gst")
    book = await gst_months(a.db, a.loc, 12)
    return _out("Compliance & Tax Report", {"gst_on_sales_amount": round(out), "gst_on_purchases_amount": round(inp), "difference_amount": round(out - inp), "tax_invoices_count": len(bills)},
                {"tax_invoices": bills, "purchases": [{"date": b["day"], "order": b["ref"], "supplier": b["vendor"], "taxable": b["net"], "gst": b["gst"], "total": b["total"], "check": "" if b["gst"] > 0 else "GST not entered"} for b in buys],
                 "by_month": [{"month": m["label"], "gst_on_sales": m["output"], "gst_on_purchases": m["input"], "difference": m["net"], "paid": m["paid"]} for m in book if m["output"] or m["input"] or m["paid"]]},
                [{"name": m["label"], "value": round(m["output"])} for m in reversed(book[:6]) if m["output"]])


# ───────────── projects and people ─────────────
async def project_execution(a: Ask) -> Dict[str, Any]:
    limits = await a.db.settings.find_one({"type": "thresholds"}) or {}
    allowed, today = int(_f(limits.get("max_project_duration_days")) or 90), today_ist().isoformat()
    ps = [p for p in await a.projects() if (is_won(p) or a.status) and a.has(won_day(p) if is_won(p) else p.get("created_at"))]
    done: Dict[str, float] = {}
    async for d in a.db.site_diaries.find({"progress_pct": {"$ne": None}}, {"project_id": 1, "progress_pct": 1}):
        done[str(d.get("project_id"))] = max(done.get(str(d.get("project_id")), 0.0), _f(d.get("progress_pct")))
    paid = await money.paid_by_project(a.db, [str(p["_id"]) for p in ps])
    rows = []
    for p in sorted(ps, key=lambda p: won_day(p) or ist_day(p.get("created_at")), reverse=True):
        pid, start, end = str(p["_id"]), won_day(p) if is_won(p) else "", installed_day(p)
        days, price, got = days_between(start, end or today) if start else None, project_price(p), sum((paid.get(str(p["_id"])) or {}).values())
        rows.append({"customer": _name((p.get("customer") or {}).get("name")), "ref": p.get("reference_number"), "status": p.get("status"), "system_type": project_system_type(p), "kw": project_kw(p), "won_on": start, "finished_on": end,
                     "days": days, "on_time": "" if days is None else "Late" if days > allowed else "Yes" if end else "Running", "done_pct": 100 if end else round(done.get(pid, 0)), "paid_pct": _pct(got, price), "staff": _name(p.get("created_by_name"))})
    finished = [r for r in rows if r["finished_on"]]
    return _out("Project Execution Report", {"projects_count": len(rows), "running_count": sum(1 for r in rows if r["status"] == "approved"), "finished_count": len(finished), "kw_finished_count": round(sum(r["kw"] for r in finished), 1),
                                             "average_days_count": _avg(r["days"] for r in finished if r["days"] is not None) or 0, "late_count": sum(1 for r in rows if r["on_time"] == "Late")}, rows, Counter(r["status"] for r in rows))


async def customer_satisfaction(a: Ask) -> Dict[str, Any]:
    ps = [p for p in await a.projects() if p.get("status") == "completed" and a.has(installed_day(p))]
    rows = [{"customer": _name((p.get("customer") or {}).get("name")), "ref": p.get("reference_number"), "finished_on": installed_day(p), "feedback": p.get("customer_feedback") or "Not asked yet"} for p in ps]
    stars = [{"customer": _name(t.get("customer_name")), "ticket": t.get("ticket_number"), "date": ist_day(t.get("resolved_at") or t.get("created_at")), "rating": t["customer_satisfaction_rating"]}
             async for t in a.db.support_tickets.find({**a.loc, "customer_satisfaction_rating": {"$gt": 0}}) if a.has(t.get("resolved_at") or t.get("created_at"))]
    said = sum(1 for p in ps if p.get("customer_feedback"))
    return _out("Customer Satisfaction Report", {"finished_projects_count": len(ps), "feedback_received_count": said, "feedback_rate": _pct(said, len(ps)) or 0, "average_support_stars_count": _avg((s["rating"] for s in stars), 2) or 0},
                {"projects": rows, "support_ratings": stars}, {"With feedback": said, "Not asked yet": len(ps) - said})


async def _people(a: Ask) -> List[Dict[str, Any]]:
    return await performance.people(a.db, a.loc, a.start or "2000-01-01", a.end or today_ist().isoformat())


async def team_performance(a: Ask) -> Dict[str, Any]:
    rows = [{"staff": p["name"], "leads": p["leads"], "leads_won": p["leads_won"], "calls": p["calls"], "visits": p["visits"], "quotations": p["quotes"], "projects_won": p["won"], "win_rate_pct": p["win_rate"], "installations_finished": p["installs"], "installed_kw": p["installs_kw"], "sales": p["sales"],
             "revenue": round(p["sales_value"]), "profit": round(p["profit"])} for p in await _people(a) if p["quotes"] or p["sales"] or p["leads"] or p["installs"] or p["visits"] or p["calls"]]
    return _out("Team Performance Report", {"staff_count": len(rows), "revenue": sum(r["revenue"] for r in rows), "average_revenue": round(sum(r["revenue"] for r in rows) / len(rows)) if rows else 0,
                                            "best_seller": rows[0]["staff"] if rows and rows[0]["revenue"] else "—"}, rows, {r["staff"]: r["revenue"] for r in rows})


async def employee_performance(a: Ask) -> Dict[str, Any]:
    marks: Dict[str, Dict[str, Any]] = {}
    async for s in a.db.employee_scores.find({}).sort([("period", 1), ("created_at", 1)]):
        marks[str(s.get("user_id"))] = s
    people = await _people(a)
    rows = [{"staff": p["name"], "role": p["role"], "leads": p["leads"], "calls": p["calls"], "visits": p["visits"], "quotations": p["quotes"], "installations_finished": p["installs"], "sales": p["sales"], "revenue": round(p["sales_value"]), "daily_reports_sent": p["reports"], "daily_reports_due": p["reports_due"],
             "present_days": p["present"], "manual_score": (marks.get(p["id"]) or {}).get("score"), "score_period": (marks.get(p["id"]) or {}).get("period") or "", "notes": (marks.get(p["id"]) or {}).get("notes") or ""} for p in people]
    return _out("Employee Performance Report", {"staff_count": len(rows), "scored_staff_count": sum(1 for r in rows if r["manual_score"] is not None), "daily_reports_count": sum(r["daily_reports_sent"] for r in rows),
                                                "quotations_per_person_count": _avg(r["quotations"] for r in rows) or 0}, rows, {r["staff"]: r["revenue"] for r in rows})


async def branch_profit(a: Ask) -> Dict[str, Any]:
    """What each branch earned, and what was left after what it cost to run (branch_profit.py)."""
    mine = None if a.user.get("role") == "admin" else [str(x) for x in a.user.get("location_ids") or []] or None
    d = await branches.work_out(a.db, a.start, a.end, [a.loc["location_id"]] if a.loc.get("location_id") else mine)
    busy = lambda b: bool(b and (b["count"] or b["costs"] or b["collected"]))  # noqa: E731
    shown = [*d["branches"], *([d["none"]] if busy(d["none"]) else [])] if any(busy(b) for b in [*d["branches"], d["none"]]) else []
    rows = [{"branch": b["name"], "number_of_sales": b["count"], "sales_value": round(b["sales"]), "before_gst": round(b["net"]), "gross_profit": round(b["gross"]), "cost_not_known": round(b["unknown"]) or None, "running_costs_amount": round(b["costs"]), "left_over_amount": round(b["result"]), "left_over_pct": b["result_pct"],
             "part_of_shared_costs_amount": round(b.get("share") or 0), "after_shared_costs_amount": round(b.get("after_share", b["result"])), "installed_kw": b["kw"], "received_amount": round(b["collected"]), "customers_owe_amount": round(b["owed"])} for b in shown]
    t = d["total"]
    return _out("Branch Profit Report", {"sales_value": round(t["sales"]), "gross_profit": round(t["gross"]), "running_costs_amount": round(t["costs"]), "left_over_amount": round(t["result"]), "without_a_branch_value": round((d["none"] or {}).get("sales", 0))},
                {"branches": rows, "costs": [{"branch": b["name"], "what": k["label"], "amount": round(k["value"])} for b in shown for k in b["kinds"]]}, {r["branch"]: r["left_over_amount"] for r in rows if r["left_over_amount"]})


async def partner_performance(a: Ask) -> Dict[str, Any]:
    from partners import job_money
    ids = {str(p["_id"]) async for p in a.db.projects.find(a.loc, {"_id": 1})} if a.loc else None
    jobs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    async for j in a.db.partner_assignments.find({"status": {"$ne": "cancelled"}, **a.dated("assigned_date")}):
        if ids is None or str(j.get("project_id")) in ids:
            jobs[str(j.get("partner_id"))].append(j)
    pays: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    async for p in a.db.partner_payments.find({"assignment_id": {"$in": [str(j["_id"]) for js in jobs.values() for j in js]}}):
        pays[str(p["assignment_id"])].append(p)
    rows = []
    async for p in a.db.partners.find({"_id": {"$in": [ObjectId(i) for i in jobs if ObjectId.is_valid(i)]}}):
        if a.district and a.district.lower() not in [str(d).lower() for d in p.get("service_districts") or []] or a.speciality and a.speciality not in (p.get("specialities") or []):
            continue
        js = jobs[str(p["_id"])]
        m = [job_money(j, pays[str(j["_id"])]) for j in js]
        dated = [j for j in js if j.get("actual_completion") and j.get("expected_completion")]
        rows.append({"partner": p.get("name"), "type": "Own team" if p.get("partner_type") == "internal_team" else "Subcontractor", "districts": ", ".join(p.get("service_districts") or []), "jobs": len(js),
                     "on_time_pct": _pct(sum(1 for j in dated if j["actual_completion"][:10] <= j["expected_completion"][:10]), len(dated)), "rating": _avg((j["quality_rating"] for j in js if j.get("quality_rating")), 2),
                     "work_value": round(sum(_f(j.get("gross_amount")) for j in js)), "paid": round(sum(x["paid"] for x in m)), "to_pay_now": round(sum(x["payable_now"] for x in m)), "held_back": round(sum(x["retention_open"] for x in m))})
    rows.sort(key=lambda r: -r["work_value"])
    return _out("Partner Performance Report", {"partners_count": len(rows), "on_time_pct": _avg(r["on_time_pct"] for r in rows if r["on_time_pct"] is not None) or 0, "to_pay_now_amount": sum(r["to_pay_now"] for r in rows),
                                               "held_back_amount": sum(r["held_back"] for r in rows)}, rows, {r["partner"]: r["work_value"] for r in rows})


# ───────────── goods ─────────────
GONE = ("sale_out", "sale_return", "sale_edit_adjustment", "ecommerce_sale_out", "ecommerce_return_in", "delivery_out", "delivery_cancelled", "project_return", "reconciliation_return")
FAST = 5            # times taken out in the period


async def _shelf(db) -> Any:
    """What a category is called: its name in the list ("MPPT Charge Controller"), else its key in plain words."""
    names = {c.get("slug"): c.get("name") async for c in db.inventory_categories.find({}, {"slug": 1, "name": 1})}
    return lambda key: names.get(key) or str(key or "other").replace("_", " ").capitalize()


async def inventory_material(a: Ask) -> Dict[str, Any]:
    shelf = await _shelf(a.db)
    items = [i for i in await a.db.inventory_items.find(a.loc).to_list(None) if i.get("active", True) and is_stock_item(i)]
    low = {str(i["_id"]) for i in await low_stock(a.db, a.loc)}
    since = a.start or (today_ist() - timedelta(days=30)).isoformat()
    until = a.end or today_ist().isoformat()
    out: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"times": 0, "qty": 0.0, "last": ""})
    async for m in a.db.inventory_movements.find({"movement_type": {"$in": list(GONE)}}, {"inventory_item_id": 1, "quantity": 1, "created_at": 1}):
        day = ist_day(m.get("created_at"))
        if between(day, since, until):
            r, q = out[str(m.get("inventory_item_id"))], _f(m.get("quantity"))
            r["qty"] -= q
            if q < 0:
                r["times"], r["last"] = r["times"] + 1, max(r["last"], day)
    moves = []
    for i in items:
        r = out[str(i["_id"])]
        moves.append({"product": i.get("name"), "sku": i.get("sku_code") or "", "in_stock": _f(i.get("quantity")), "times_out": r["times"], "quantity_out": round(max(r["qty"], 0), 2), "last_out": r["last"],
                      "stock_value": round(_f(i.get("quantity")) * _f(i.get("unit_price"))), "movement": "Fast" if r["times"] >= FAST else "Slow" if r["times"] else "Not moving"})
    moves.sort(key=lambda r: (-r["times_out"], -r["stock_value"]))
    asked = str(a.movement_type or "all").strip().lower().replace("_", " ")
    use = consumption.by_item((await _material(a)).values())
    cats: Dict[str, float] = defaultdict(float)
    for i in items:
        cats[shelf(i.get("category"))] += _f(i.get("quantity")) * _f(i.get("unit_price"))
    idle = sum(r["stock_value"] for r in moves if r["movement"] == "Not moving" and r["in_stock"] > 0)
    return _out("Inventory & Material Report", {"items_count": len(items), "stock_value": round(sum(cats.values())), "low_stock_count": len(low), "not_moving_value": round(idle), "movement_days_count": days_between(since, until) + 1},
                {"stock_levels": [{"name": i.get("name"), "sku": i.get("sku_code") or "", "category": shelf(i.get("category")), "quantity": _f(i.get("quantity")), "cost_each": round(_f(i.get("unit_price")), 2),
                                   "value": round(_f(i.get("quantity")) * _f(i.get("unit_price"))), "warn_below": low_level(i) or None, "low": "Yes" if str(i["_id"]) in low else ""} for i in sorted(items, key=lambda i: str(i.get("name")).lower())],
                 "low_stock": [{"name": i.get("name"), "quantity": _f(i.get("quantity")), "warn_below": low_level(i), "short_by": round(max(low_level(i) - _f(i.get("quantity")), 0), 2)} for i in items if str(i["_id"]) in low],
                 "movement": [m for m in moves if asked in ("all", m["movement"].lower())],
                 "material_usage": [{"item": x["item"], "estimated": x["quoted"], "actual": x["actual"], "variance": round(x["actual"] - x["quoted"], 2), "wastage": round(x["damaged"] + x["missing"], 2),
                                     "status": "Excess" if x["actual"] > x["quoted"] else "Short" if x["actual"] < x["quoted"] else "OK"} for x in use]}, dict(cats))


async def inbound(a: Ask) -> Dict[str, Any]:
    """Every order once: one that is in both Odoo and here is listed here, with its Odoo number. Price enquiries aren't orders."""
    pos = await a.db.purchase_orders.find(a.loc).to_list(None)
    pairs = pair_duplicates(pos)
    odoo_no = {mine: next((p.get("po_number") for p in pos if str(p["_id"]) == o), None) for o, mine in pairs.items()}
    rows = []
    for po in sorted(pos, key=po_day, reverse=True):
        if is_rfq(po) or str(po["_id"]) in pairs or not a.has(po_day(po)):
            continue
        items, qc, tr = po.get("items") or [], po.get("qc") or {}, po.get("transport") or {}
        ordered, came = sum(_f(i.get("qty") or i.get("quantity")) for i in items), sum(_f(r.get("qty_received")) for r in po.get("received_items") or [])
        rows.append({"date": po_day(po), "order": po.get("po_number"), "odoo_order": odoo_no.get(str(po["_id"])) or "", "supplier": _name(po.get("supplier_name")), "items": len(items), "ordered": ordered,
                     "received": ordered if po.get("source") == "odoo" and po.get("status") == "completed" else came, "before_gst": round(po_net(po)), "total": round(po_total(po)), "status": str(po.get("status") or "").replace("_", " "),
                     "check_result": qc.get("overall") or "", "transporter": tr.get("transporter") or "", "vehicle": tr.get("vehicle") or "", "stored_in": po.get("storage_location") or ""})
    live = [r for r in rows if r["status"] not in ("cancelled", "rejected", "pending")]
    return _out("Inbound Report", {"orders_count": len(rows), "completed_count": sum(1 for r in rows if r["status"] == "completed"), "total_value": sum(r["total"] for r in live), "suppliers_count": len({r["supplier"] for r in live})}, rows,
                Counter(r["status"].capitalize() for r in rows))


async def outbound(a: Ask) -> Dict[str, Any]:
    rows = []
    async for d in a.db.deliveries.find(a.loc).sort("created_at", -1):
        day = ist_day(d.get("dispatch_date") or d.get("created_at"))
        if a.has(day):
            rows.append({"dispatched": day, "number": d.get("number") or "", "customer": _name(d.get("customer_name")), "items": len(d.get("items") or []), "from_stock": "Yes" if d.get("stock_taken") else "", "transporter": d.get("transporter_name") or "",
                         "vehicle": d.get("vehicle_number") or "", "distance_km": _f(d.get("distance_km")), "delivered": ist_day(d.get("delivered_at") or d.get("delivery_date")) if d.get("status") == "delivered" else "", "status": d.get("status")})
    live = [r for r in rows if r["status"] != "cancelled"]
    return _out("Outbound Report", {"deliveries_count": len(live), "delivered_count": sum(1 for r in live if r["status"] == "delivered"), "on_the_way_count": sum(1 for r in live if r["status"] == "dispatched"),
                                    "distance_km_count": round(sum(r["distance_km"] for r in live))}, rows, Counter(str(r["status"]).capitalize() for r in rows))


async def _material(a: Ask) -> Dict[str, Dict[str, Any]]:
    """{project id: its material, quoted against taken} for the jobs won in the period that had goods sent, with the project itself."""
    ps = [p async for p in a.db.projects.find({**a.loc, "status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, consumption.NEED) if a.has(won_day(p))]
    got = await consumption.of_projects(a.db, ps)
    return {str(p["_id"]): {**got[str(p["_id"])], "project": p} for p in ps if got[str(p["_id"])]["state"] != "none"}


async def excess_material(a: Ask) -> Dict[str, Any]:
    """The material of every job: what the quotation allowed, what it took, and what was damaged, left behind or can't be accounted for."""
    got = await _material(a)
    rows = [{"project": (g["project"].get("customer") or {}).get("name") or g["project"].get("reference_number"), "number": g["project"].get("reference_number"), "won_on": won_day(g["project"]), "checked": "Yes" if g["state"] == "checked" else "No", "quoted_value": g["estimated"], "taken_value": g["actual"],
             "more_than_quoted_value": g["over"], "damaged_value": g["damaged"], "left_at_site_value": g["at_site"], "not_accounted_for_value": g["missing"], "no_cost_for": ", ".join(g["no_cost"][:3])} for g in got.values()]
    rows.sort(key=lambda r: -r["more_than_quoted_value"])
    items = [{"item": x["item"], "projects": x["projects"], "quoted": x["quoted"], "taken": x["actual"], "difference_qty": round(x["actual"] - x["quoted"], 2), "damaged_qty": x["damaged"], "not_accounted_for_qty": x["missing"], "difference_value": x["value"]} for x in consumption.by_item(got.values())]
    each = [{"project": (g["project"].get("customer") or {}).get("name"), "item": r["name"], "quoted": None if r["lump"] else r["quoted"], "taken": None if r["lump"] else r["actual"], "quoted_value": r["quoted_value"], "taken_value": r["actual_value"], "difference_value": r["over_value"], "difference_pct": r["over_pct"]} for g in got.values() for r in g["rows"] if r["started"]]
    kw = [{"material": x["name"], "finished_projects": x["projects"], "quotations_allow_per_kw_amount": x["allowed_per_kw"], "jobs_took_per_kw_amount": x["took_per_kw"], "difference_per_kw_amount": x["took_per_kw"] - x["allowed_per_kw"]} for x in consumption.per_kw(got.values())]
    t = lambda k: round(sum(r[k] for r in rows), 2)  # noqa: E731
    return _out("Material: quoted and taken", {"projects_count": len(rows), "quoted_value": t("quoted_value"), "taken_value": t("taken_value"), "more_than_quoted_value": t("more_than_quoted_value"), "damaged_value": t("damaged_value"), "left_at_site_value": t("left_at_site_value"), "not_accounted_for_value": t("not_accounted_for_value")},
                {"projects": rows, "items": items, "each_item": each, "per_kw": kw}, {r["project"]: r["more_than_quoted_value"] for r in rows if r["more_than_quoted_value"] > 0})


async def brand_returns(a: Ask) -> Dict[str, Any]:
    from reports_brand_returns import brand_returns_report
    r = await brand_returns_report(a)
    return {**_out("Brand Returns Report", r.pop("summary"), r.pop("rows"), r.pop("chart_data")), **r}


async def assets(a: Ask, only: Optional[tuple] = None) -> Dict[str, Any]:
    from assets import GONE, _book_value
    docs = await a.db.assets.find({"active": {"$ne": False}, **a.loc, **({"category": {"$in": list(only)}} if only else {})}).to_list(None)
    fixes: Dict[str, float] = defaultdict(float)
    async for m in a.db.asset_maintenance.find({"asset_id": {"$in": [str(d["_id"]) for d in docs]}}):
        if a.has(m.get("date") or m.get("created_at")):
            fixes[m["asset_id"]] += _f(m.get("cost"))
    rows = [{"code": d.get("asset_code"), "name": d.get("name"), "category": str(d.get("category") or "").replace("_", " "), "status": str(d.get("status") or "").replace("_", " "), "with": d.get("assigned_to_name") or "",
             "bought_for": round(_f(d.get("purchase_cost")), 2), "worth_now": _book_value(d), "repair_cost": round(fixes.get(str(d["_id"]), 0.0), 2)} for d in docs]
    out_ = sum(1 for d in docs if d.get("status") == "issued")
    return _out("Tools Utilisation Report" if only else "Assets Register Report", {"assets_count" if not only else "tools_count": len(rows), "worth_now_value": round(sum(r["worth_now"] for r in rows), 2), "with_people_count": out_,
                                                                                   "in_use_pct": _pct(out_, sum(1 for d in docs if d.get("status") not in GONE)) or 0, "repair_cost": round(sum(fixes.values()), 2)}, rows, Counter(r["status"].capitalize() for r in rows))


async def tools(a: Ask) -> Dict[str, Any]:
    return await assets(a, ("power_tool", "hand_tool", "test_equipment"))


# ───────────── service, marketing, online ─────────────
async def amc(a: Ask) -> Dict[str, Any]:
    from amc_terms import view
    cs = [c for c in await view(a.db, await a.db.amc_contracts.find(a.loc).to_list(None)) if a.has(c.get("start_date"))]
    act = [c for c in cs if c["status"] == "active"]
    went_on, ended = sum(1 for c in cs if c["renewed"]), sum(1 for c in cs if c["status"] in ("expired", "cancelled"))
    kinds: Dict[str, float] = defaultdict(float)
    for c in act:
        kinds[c.get("plan_name") or str(c.get("contract_type") or "other").replace("-", " ").capitalize()] += _f(c.get("annual_value"))
    return _out("AMC Contracts Report", {"active_contracts_count": len(act), "yearly_value": round(sum(_f(c.get("annual_value")) for c in act)), "collected_value": round(total(cs, "total_collected")), "outstanding": round(total(cs, "outstanding")),
                                         "renewal_rate": _pct(went_on, went_on + ended) or 0},
                [{"contract": c.get("contract_number"), "customer": _name(c.get("customer_name")), "plan": c.get("plan_name") or c.get("contract_type"), "kw": _f(c.get("system_capacity_kw")), "starts": c.get("start_date"), "ends": c.get("end_date"),
                  "status": c["status_label"], "yearly_value": round(_f(c.get("annual_value"))), "billed": round(c["total_billed"]), "collected": round(c["total_collected"]), "outstanding": round(c["outstanding"]),
                  "visits_done": c["visits_completed"], "visits_left": c["visits_remaining"]} for c in sorted(cs, key=lambda c: str(c.get("start_date")), reverse=True)], dict(kinds))


async def marketing(a: Ask) -> Dict[str, Any]:
    """Leads from the Leads page against the money spent, channel by channel. (It used to add up numbers typed into old daily updates.)"""
    from crm import channel_of
    from website import OPEN_STATUSES, STATUSES
    leads = [x for x in await a.db.website_leads.find({**a.loc, "merged_into": {"$exists": False}}).to_list(None) if a.has(x.get("created_at"))]
    spent = channels.by(await channels.spend(a.db, a.start, a.end, a.loc), "channel")
    rows = []
    for ch in sorted({channel_of(x) for x in leads} | set(spent)):
        mine = [x for x in leads if channel_of(x) == ch]
        st = Counter(x.get("status") or "new" for x in mine)
        rows.append({"channel": channels.label(ch), "leads": len(mine), "open": sum(st[s] for s in OPEN_STATUSES), "won": st["won"], "lost": st["lost"], "win_rate_pct": win_rate(st["won"], st["lost"]),
                     "won_value": round(sum(_f(x.get("value")) for x in mine if x.get("status") == "won")), "spent": round(spent.get(ch, 0.0)), "cost_per_lead": round(spent.get(ch, 0.0) / len(mine)) if mine and spent.get(ch) else None})
    rows.sort(key=lambda r: (-r["leads"], -r["spent"]))
    st = Counter(x.get("status") or "new" for x in leads)
    return _out("Marketing Report", {"leads_count": len(leads), "won_count": st["won"], "win_rate_pct": win_rate(st["won"], st["lost"]) or 0, "spent_amount": round(sum(spent.values())), "cost_per_lead": round(sum(spent.values()) / len(leads)) if leads else 0},
                {"channels": rows, "leads": [{"date": ist_day(x.get("created_at")), "name": _name(x.get("name")), "place": x.get("city") or x.get("area") or x.get("district") or "", "channel": channels.label(channel_of(x)), "status": STATUSES.get(x.get("status"), x.get("status")),
                                              "value": round(_f(x.get("value"))) or None, "with": x.get("assigned_to_name") or ""} for x in sorted(leads, key=lambda x: str(x.get("created_at")), reverse=True)]},
                {STATUSES.get(k, k): st[k] for k in STATUSES if st[k]})


async def reading_analysis(a: Ask) -> Dict[str, Any]:
    """Units made against the estimate, over the months that have a reading (a month read twice is one month of estimate)."""
    rows, month, est_all, act_all = [], defaultdict(float), 0.0, 0.0
    async for d in a.db.readings.find({}):
        logs = [x for x in d.get("generation_logs") or [] if not (a.start or a.end) or (a.start or "")[:7] <= str(x.get("date"))[:7] <= ((a.end or "9999-12")[:7])]
        months, made = {str(x.get("date"))[:7] for x in logs}, sum(_f(x.get("kwh")) for x in logs)
        est = _f(d.get("estimated_monthly_kwh")) * len(months)
        for x in logs:
            month[str(x.get("date"))[:7]] += _f(x.get("kwh"))
        diff = _pct(made - est, est) if est else None
        rows.append({"site": d.get("site_name"), "customer": d.get("customer_name") or "", "device": d.get("device_id") or "", "months_read": len(months), "units_made_kwh": round(made, 1), "units_expected_kwh": round(est, 1), "difference_pct": diff,
                     "status": "No readings" if not logs else "No estimate" if diff is None else "Above" if diff > 5 else "Below" if diff < -5 else "As expected"})
        if est and logs:
            est_all, act_all = est_all + est, act_all + made
    good = {m: v for m, v in month.items() if to_day(f"{m}-01")}
    return _out("Reading Analysis Report", {"sites_count": len(rows), "units_made_kwh": round(sum(month.values()), 1), "units_expected_kwh": round(est_all, 1), "difference_pct": _pct(act_all - est_all, est_all) or 0}, rows, _months(good))


async def ecommerce(a: Ask) -> Dict[str, Any]:
    """Online orders. Cancelled and returned orders aren't sales; returns are counted on their own."""
    db = a.db
    orders = [o for o in await db.ecommerce_orders.find({**a.loc, **({"platform_id": a.platform_id} if a.platform_id else {})}).to_list(None) if a.has(o.get("order_date") or o.get("created_at"))]
    platforms = {str(p["_id"]): p.get("name") async for p in db.ecommerce_platforms.find({}, {"name": 1})}
    items = {str(i["_id"]): i async for i in db.inventory_items.find({}, {"name": 1, "category": 1, "unit_price": 1, "gst_percentage": 1})}
    of = lambda ln: items.get(str(ln.get("inventory_item_id"))) or {}  # noqa: E731
    want, shelf = str(a.category or "").strip().lower(), await _shelf(db)
    asked_for = lambda it: want.replace(" ", "_") in str(it.get("category") or "").lower() or want in shelf(it.get("category")).lower()  # noqa: E731
    blank = lambda: {"revenue": 0.0, "units": 0.0, "commission": 0.0, "profit": 0.0, "net": 0.0, "no_cost": 0.0, "orders": 0, "returns": 0}  # noqa: E731
    by_place, by_item, by_month = defaultdict(blank), defaultdict(blank), defaultdict(blank)
    sold_n = back = 0
    for o in orders:
        lines = [ln for ln in o.get("lines") or [] if not want or asked_for(of(ln))]
        if not lines or o.get("order_status") == "cancelled":
            continue
        gone = o.get("order_status") in DEAD_ORDER
        back, sold_n = back + gone, sold_n + 1
        value = sum(_f(ln.get("quantity")) * _f(ln.get("sold_price")) for ln in lines) if want else _f(o.get("order_total"))
        fee = sum(_f(ln.get("commission_amount")) for ln in lines) if want else _f(o.get("commission_total"))
        for b in (by_place[_name(platforms.get(str(o.get("platform_id"))))], by_month[ist_day(o.get("order_date") or o.get("created_at"))[:7]]):
            b["orders"] += 1
            b["returns"] += gone
            if not gone:
                b["revenue"], b["commission"], b["units"] = b["revenue"] + value, b["commission"] + fee, b["units"] + sum(_f(ln.get("quantity")) for ln in lines)
        for ln in lines:
            b, q = by_item[_name(of(ln).get("name") or ln.get("name"))], _f(ln.get("quantity"))
            b["orders"] += 1
            b["returns"] += gone
            if not gone:
                x = online_line(ln, of(ln))
                b["revenue"], b["units"], b["commission"], b["profit"], b["net"], b["no_cost"] = b["revenue"] + x["gross"], b["units"] + q, b["commission"] + x["fee"], b["profit"] + x["profit"], b["net"] + x["net"], b["no_cost"] + x["unknown"]
    rnd = lambda v: {k: round(x, 2) for k, x in v.items() if k not in ("profit", "net", "no_cost")}  # noqa: E731
    rows = sorted(({"item": k, "units": v["units"], "revenue": round(v["revenue"], 2), "commission": round(v["commission"], 2), "net_margin": None if v["no_cost"] else round(v["profit"], 2),
                    "net_margin_pct": None if v["no_cost"] else _pct(v["profit"], v["net"]), "return_rate_pct": _pct(v["returns"], v["orders"])} for k, v in by_item.items()), key=lambda r: -(r["net_margin"] or 0))
    judged, live = [r for r in rows if r["net_margin"] is not None], Counter([x.get("status") async for x in db.ecommerce_listings.find({}, {"status": 1})])
    revenue, fees = sum(v["revenue"] for v in by_place.values()), sum(v["commission"] for v in by_place.values())
    return _out("Ecommerce Report", {"total_revenue": round(revenue, 2), "total_commission": round(fees, 2), "net_margin": round(sum(r["net_margin"] for r in judged), 2), "total_orders": sold_n, "return_rate_pct": _pct(back, sold_n) or 0,
                                     "listings_live": live["live"], "listings_draft": live["draft"]}, rows, {k: v["revenue"] for k, v in by_place.items()},
                platform_rows=[{"platform": k, **rnd(v)} for k, v in by_place.items()], monthly_rows=[{"month": k, **rnd(v)} for k, v in sorted(by_month.items())], best_skus=judged[:5], worst_skus=sorted(judged, key=lambda r: r["net_margin"])[:5])


async def customer_support(a: Ask) -> Dict[str, Any]:
    from support import _breach_flags, _get_sla_config, _hours_between, hours_to_fix
    tickets = [t for t in await a.db.support_tickets.find({**a.loc, **({"district": a.district} if a.district else {})}).to_list(None) if a.has(t.get("created_at"))]
    sla = await _get_sla_config(a.db)
    rows, answer, fix, stars, breaches = [], [], [], [], Counter()
    cats, prio, places = Counter(), Counter(), Counter()
    month: Dict[str, List[Any]] = defaultdict(list)
    tech: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: {"hours": [], "stars": [], "done": []})
    for t in sorted(tickets, key=lambda t: str(t.get("created_at")), reverse=True):
        r = {**{k: v for k, v in t.items() if k != "_id"}, "id": str(t["_id"])}
        flags, star = _breach_flags(r, sla), int(_f(t.get("customer_satisfaction_rating")))
        breaches["answer"] += bool(flags["breached_response_sla"])
        breaches["fix"] += bool(flags["breached_resolution_sla"])
        cats[t.get("category") or "other"] += 1
        prio[t.get("priority") or "medium"] += 1
        places[t.get("district") or "Unknown"] += 1
        month[ist_day(t.get("created_at"))[:7]].append(star)
        if t.get("first_response_at"):
            answer.append(_hours_between(t["created_at"], t["first_response_at"]))
        hours = hours_to_fix(t) if t.get("resolved_at") else None
        if hours is not None:
            fix.append(hours)
        if star:
            stars.append(star)
        if t.get("assigned_to_name") and t.get("status") in ("resolved", "closed"):
            x = tech[t["assigned_to_name"]]
            x["done"].append(1)
            if star:
                x["stars"].append(star)
            if hours is not None:
                x["hours"].append(hours)
        rows.append({"ticket_number": t.get("ticket_number"), "customer": t.get("customer_name"), "category": str(t.get("category") or "").replace("_", " "), "priority": t.get("priority"), "district": t.get("district") or "", "status": t.get("status"),
                     "assigned_to": t.get("assigned_to_name") or "", "created_at": ist_day(t.get("created_at")), "resolved_at": ist_day(t.get("resolved_at")), "sla_bucket": flags["sla_bucket"], "csat": star or None})
    top = [{"category": c, "count": n} for c, n in cats.most_common(5)]
    return _out("Customer Support Report", {"tickets_count": len(rows), "response_breach_pct": _pct(breaches["answer"], len(rows)) or 0, "resolution_breach_pct": _pct(breaches["fix"], len(rows)) or 0, "average_hours_to_answer_count": _avg(answer) or 0,
                                            "average_hours_to_fix_count": _avg(fix) or 0, "average_stars_count": _avg(stars, 2) or 0}, rows, [{"name": x["category"].replace("_", " ").capitalize(), "value": x["count"]} for x in top],
                by_category=dict(cats), by_priority=dict(prio), by_district=dict(places), top_recurring=top,
                monthly_rows=[{"month": m, "count": len(v), "avg_csat": _avg((s for s in v if s), 2) or 0} for m, v in sorted(month.items())],
                technician_rows=sorted(({"technician": k, "resolved": len(v["done"]), "avg_csat": _avg(v["stars"], 2) or 0, "avg_resolution_hours": _avg(v["hours"]) or 0} for k, v in tech.items()), key=lambda r: -r["resolved"]))


async def audit(a: Ask) -> Dict[str, Any]:
    today, rows = today_ist().isoformat(), []
    async for x in a.db.audits.find({}).sort("created_at", -1):
        if a.has(x.get("created_at")):
            late = len(late_points(x, today))
            rows.append({"date": ist_day(x.get("created_at")), "title": x.get("title") or "", "auditor": x.get("auditor_name") or "", "status": "Done" if is_done(x) else "Late" if late else "Open",
                         "points": len(x.get("issues") or []), "fixed": len(x.get("issues") or []) - len(open_points(x)), "late": late})
    return _out("Audit Report", {"audits_count": len(rows), "open_count": sum(1 for r in rows if r["status"] != "Done"), "points_count": sum(r["points"] for r in rows),
                                 "late_count": sum(r["late"] for r in rows)}, rows, Counter(r["status"] for r in rows))


REPORTS: Dict[str, Callable[[Ask], Awaitable[Dict[str, Any]]]] = {f.__name__: f for f in (
    sales_revenue, profit_leakage, project_costs, odoo_match, serial_numbers, subsidy_papers, project_execution, inventory_material, customer_credit, branch_profit, team_performance, compliance_tax, customer_satisfaction, inbound, outbound, audit, marketing, excess_material, amc, assets, tools,
    expenses, operational_expense, fixed_costs, reading_analysis, employee_performance, partner_performance, ecommerce, customer_support, brand_returns)}


async def run(a: Ask, kind: str, tab: Optional[str] = None) -> Dict[str, Any]:
    """The report with the rows of one tab: {title, summary, rows, tabs, tab, chart_data, …}."""
    r = await REPORTS[kind](a)
    tables = r.pop("tables")
    tab = tab if tab in tables else next(iter(tables))
    return {**r, "rows": tables[tab], "tabs": list(tables) if len(tables) > 1 else [], "tab": tab, "period": {"start": a.start, "end": a.end}}


__all__ = ["Ask", "REPORTS", "run", "WON"]
