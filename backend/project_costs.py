"""What a project really cost, from the records: the goods that went to its site (at the price they had that day, less what came
back), the subcontractors' jobs, and the money spent for it (transport, labour, fees …). It is set against what its quotation was
worked out with, part by part.

The profit counts what the quotation has but nobody has entered yet at its quoted cost, and says so. A job without a single
transport entry isn't a job without transport.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional

from bson import ObjectId

import categories
from dates import ist_day
from project_items import key
from project_numbers import FIELDS, _f, margin_pct, project_taxable, won_day

# what `quoted` needs of a project (two rules for one path in a query are an error, so the whole solution instead of parts of it)
NEED = {**{k: v for k, v in FIELDS.items() if not k.startswith("custom_fields")}, "custom_fields.proposed_solution": 1, "selected_items": 1, "manual_costs": 1}
PARTS = {"material": "Material", "labour": "Labour", "transport": "Transport", "other": "Other costs"}
# what money spent for a site can be: {key: (what the form says, the part it counts under)}
COST_TYPES = {"transport": ("Transport", "transport"), "labour": ("Labour", "labour"), "material": ("Material bought for the site", "material"), "food_stay": ("Food and stay", "other"),
              "hire": ("Crane or tool hire", "other"), "fees": ("DISCOM and approval fees", "other"), "other": ("Something else", "other")}
_WORDS = (("transport", r"transport|freight|lorry|truck|van\b|tempo|auto\b|porter|courier|load(ing)?\b|unload|diesel|petrol|fuel|travel|bus\b|toll"),
          ("fees", r"tneb|tangedco|tnpdcl|discom|\beb\b|net ?meter|ceig|inspection|application|registration|approval|stamp"),
          ("food_stay", r"food|tea\b|lunch|dinner|breakfast|meals?\b|room\b|stay|lodge|hotel"),
          ("hire", r"crane|jcb|hire|rent(al|ed)?\b|scaffold|ladder"),
          ("labour", r"labou?r|coolie|helper|wage|mason|welder|welding|electrician|install|worker|civil"),
          ("material", r"cement|sand\b|brick|jelly|concrete|steel|paint|hardware|bolt|nut\b|screw|pipe|structure|cable|wire|earth"))
ENTRIES = ("operational_expense", "partner_payment", "other_payment")          # the money entries that can be for a project
# the quotation's own lines, and the stock categories that show they have been sent
_SENT_AS = {"panels": ("solar_panels",), "inverter": ("inverters",), "battery": ("batteries",), "structure": ("mounting_structures",), "cabling": ("cables_accessories", "bos")}


def guess_type(words: Any) -> str:
    s = str(words or "").lower()
    return next((k for k, rx in _WORDS if re.search(rx, s)), "other")


def part_of(cost_type: Any) -> str:
    return COST_TYPES.get(str(cost_type or "other"), COST_TYPES["other"])[1]


# ───────────── what the quotation was worked out with ─────────────
def quoted(project: Dict[str, Any]) -> List[Dict[str, Any]]:
    """[{part, what, cost or None, shows: how its being sent or entered would show}]"""
    from invoicing import SYSTEM_NAMES, cost_breakdown
    ours = {label: k for k, (label, _) in SYSTEM_NAMES.items()}
    out = []
    for r in cost_breakdown(project)["breakdown_by_category"]:
        if r["kind"] == "package" or r["sell"] <= 0:
            continue
        part = r["kind"]
        if part == "other":
            part = part_of(guess_type(r["category"]))
        line = ours.get(r["category"])
        out.append({"part": part, "what": r["category"], "cost": r["base_cost"], "cats": _SENT_AS.get(line) or ((categories.guess(r["category"]),) if part == "material" and categories.guess(r["category"]) else ())})
    return out


# ───────────── what was really spent ─────────────
async def spent(db, projects: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{project id: {lines, no_cost, sent}} — a line is {part, what, qty, cost, day, from, link, cat}."""
    ps = {str(p["_id"]): p for p in projects}
    out: Dict[str, Dict[str, Any]] = {pid: {"lines": [], "no_cost": [], "sent": False} for pid in ps}
    if not ps:
        return out
    many = {"$in": list(ps)}
    sends = await db.deliveries.find({"project_id": many, "status": {"$ne": "cancelled"}}).to_list(None)
    checks = {str(d["project_id"]): d async for d in db.material_reconciliation.find({"project_id": many})}
    ids = {str(i.get("inventory_item_id")) for d in [*sends, *({"items": c.get("lines")} for c in checks.values())] for i in d.get("items") or [] if ObjectId.is_valid(str(i.get("inventory_item_id") or ""))}
    stock = {str(i["_id"]): i async for i in db.inventory_items.find({"_id": {"$in": [ObjectId(i) for i in ids]}}, {"name": 1, "unit_price": 1, "category": 1})}

    # goods that went to the site, each at what one cost on the day it left (older deliveries didn't keep it: today's cost; an item
    # typed by hand: what the quotation says)
    typed_cost = {(pid, key(None, i.get("name"))): _f(i.get("unit_price")) for pid, p in ps.items() for i in p.get("selected_items") or []}
    goods: Dict[str, Dict[str, Dict[str, Any]]] = {pid: {} for pid in ps}
    for d in sends:
        pid = str(d["project_id"])
        for i in d.get("items") or []:
            iid = str(i.get("inventory_item_id") or "")
            if iid and d.get("stock_taken") is False:          # a direct sale took these out and billed them on their own
                continue
            it, n = stock.get(iid) or {}, _f(i.get("qty"))
            row = goods[pid].setdefault(key(iid, i.get("name")), {"what": it.get("name") or i.get("name"), "qty": 0.0, "cost": 0.0, "unknown": False, "cat": it.get("category") or categories.guess(i.get("name")), "day": "", "id": iid})
            one = _f(i.get("cost_price")) or _f(it.get("unit_price")) or typed_cost.get((pid, key(None, i.get("name"))), 0.0)
            row["qty"], row["cost"], row["unknown"] = row["qty"] + n, row["cost"] + n * one, row["unknown"] or one <= 0
            row["day"] = max(row["day"], ist_day(d.get("dispatch_date") or d.get("created_at")))
    for pid, c in checks.items():
        typed = not goods[pid]
        for ln in c.get("lines") or []:
            k = key(ln.get("inventory_item_id"), ln.get("name"))
            if typed and _f(ln.get("qty_issued")) > 0:          # no delivery was recorded: what the material check says went out
                it, one = stock.get(str(ln.get("inventory_item_id") or "")) or {}, _f(ln.get("unit_cost"))
                goods[pid][k] = {"what": ln.get("name"), "qty": _f(ln["qty_issued"]), "cost": _f(ln["qty_issued"]) * one, "unknown": one <= 0, "cat": it.get("category") or ln.get("category"), "day": ist_day(c.get("reconciled_at")), "id": ln.get("inventory_item_id")}
            row = goods[pid].get(k)
            if row and row["qty"] > 0 and _f(ln.get("qty_returned")) > 0:
                back = min(_f(ln["qty_returned"]), row["qty"])
                row["cost"] -= row["cost"] / row["qty"] * back
                row["qty"] -= back
    for pid, rows in goods.items():
        out[pid]["sent"] = bool(rows)
        for r in rows.values():
            if r["qty"] <= 0:
                continue
            out[pid]["lines"].append({"part": "material", "what": r["what"], "qty": round(r["qty"], 3), "cost": None if r["unknown"] else round(r["cost"], 2), "day": r["day"], "from": "Sent to the site", "cat": r["cat"],
                                      "link": f"/dashboard/inventory?item={r['id']}" if r["unknown"] and r["id"] else None})
            if r["unknown"]:
                out[pid]["no_cost"].append(r["what"])

    # subcontractors: the whole price of the job, paid or not
    who = {str(x["_id"]): x.get("name") async for x in db.partners.find({}, {"name": 1})}
    async for a in db.partner_assignments.find({"project_id": many, "status": {"$ne": "cancelled"}}):
        if _f(a.get("gross_amount")) > 0:
            work = ", ".join(str(x.get("activity")) for x in (a.get("activities") or [])[:3] if x.get("activity"))
            out[str(a["project_id"])]["lines"].append({"part": "labour", "what": f"{who.get(str(a.get('partner_id'))) or 'Subcontractor'}" + (f": {work}" if work else ""), "qty": None, "cost": round(_f(a["gross_amount"]), 2),
                                                       "day": ist_day(a.get("assigned_date") or a.get("created_at")), "from": "Subcontractor's job", "cat": None, "link": f"/dashboard/partners/{a.get('partner_id')}"})

    # money spent for the site (a subcontractor's payment is part of the job above)
    async for e in db.account_entries.find({"project_id": many, "entry_type": {"$in": list(ENTRIES)}, "partner_id": {"$in": [None, ""]}}):
        kind = e.get("cost_type") or guess_type(e.get("description"))
        out[str(e["project_id"])]["lines"].append({"part": part_of(kind), "what": e.get("description") or COST_TYPES.get(kind, COST_TYPES["other"])[0], "qty": None, "cost": round(_f(e.get("amount")), 2), "day": e.get("entry_date"),
                                                   "from": f"{COST_TYPES.get(kind, COST_TYPES['other'])[0]}, entered by {e.get('entered_by') or 'someone'}", "cat": categories.guess(e.get("description")), "link": "/dashboard/credits?section=out", "entry": str(e["_id"])})

    # services bought for it on a purchase order (goods on the order count when they are sent)
    from buying import is_placed, line_amounts
    async for po in db.purchase_orders.find({"project_id": many, "source": {"$ne": "odoo"}, "status": {"$nin": ["pending", "rejected", "cancelled", "reversed"]}}):
        if not is_placed(po):
            continue
        for ln in po.get("items") or []:
            if ln.get("service") or not ln.get("inventory_item_id"):
                kind = guess_type(ln.get("name"))
                out[str(po["project_id"])]["lines"].append({"part": part_of(kind), "what": ln.get("name") or "Service", "qty": None, "cost": round(line_amounts(ln)["net"], 2), "day": ist_day(po.get("order_date") or po.get("created_at")),
                                                            "from": f"{po.get('po_number')}, {po.get('supplier_name')}", "cat": categories.guess(ln.get("name")), "link": f"/dashboard/purchase-inbound?tab=orders&po={po['_id']}"})

    # our own people on site, when a day has a cost (the site diary says how many were there)
    cfg = await db.pricing_config.find_one({"key": "defaults"}, {"own_day_cost": 1}) or {}
    days: Dict[str, float] = defaultdict(float)
    async for d in db.site_diaries.find({"project_id": many}, {"project_id": 1, "crew": 1}):
        days[str(d["project_id"])] += sum(max(_f(c.get("count")), 1) for c in d.get("crew") or [] if not c.get("partner_id") and (c.get("name") or c.get("role")))
    for pid, n in days.items():
        out[pid]["own_days"] = n
        if n > 0 and _f(cfg.get("own_day_cost")) > 0:
            out[pid]["lines"].append({"part": "labour", "what": f"Our own team, {n:g} day{'s' if n != 1 else ''} of work", "qty": n, "cost": round(n * _f(cfg["own_day_cost"]), 2), "day": "", "from": f"Site diary, ₹{_f(cfg['own_day_cost']):g} a day", "cat": None, "link": None})
    return out


def picture(project: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    """Quoted against actual, and the profit. `missing` is what the quotation has and nothing was sent or entered for."""
    price, done = round(project_taxable(project), 2), project.get("status") == "completed"
    plan, lines = quoted(project), sorted(got["lines"], key=lambda x: (list(PARTS).index(x["part"]), str(x["day"] or "")))
    actual = {k: round(sum(_f(x["cost"]) for x in lines if x["part"] == k), 2) for k in PARTS}
    want = {k: round(sum(_f(q["cost"]) for q in plan if q["part"] == k), 2) for k in PARTS}
    sent_cats = {x["cat"] for x in lines if x["part"] == "material"}
    missing = []
    for q in plan:
        if q["part"] == "material":
            there = bool(sent_cats & set(q["cats"])) if q["cats"] else got["sent"]
        else:
            there = any(x["part"] == q["part"] for x in lines)
        if not there:
            missing.append({"part": q["part"], "what": q["what"], "cost": q["cost"]})
    still, unknown = round(sum(_f(m["cost"]) for m in missing), 2), [q["what"] for q in plan if q["cost"] is None]
    total, plan_total = round(sum(actual.values()), 2), round(sum(want.values()), 2)
    blind = [m["what"] for m in missing if m["cost"] is None] + got["no_cost"]          # nobody knows what these cost
    profit = round(price - total - still, 2)
    return {
        "price": price, "finished": done, "parts": [{"key": k, "label": v, "quoted": want[k], "quoted_known": not any(q["cost"] is None for q in plan if q["part"] == k), "actual": actual[k],
                                                     "missing": round(sum(_f(m["cost"]) for m in missing if m["part"] == k), 2)} for k, v in PARTS.items()],
        "quoted_cost": plan_total, "quoted_known": not unknown, "quoted_profit": round(price - plan_total, 2) if not unknown and price > 0 else None,
        "actual_cost": total, "missing": missing, "missing_cost": still, "not_known": blind, "profit": profit, "margin_pct": margin_pct(profit, price), "complete": not missing and not blind,
        "started": bool(lines), "own_days": got.get("own_days") or 0, "lines": lines}


async def of_projects(db, projects: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    got = await spent(db, projects)
    return {str(p["_id"]): picture(p, got[str(p["_id"])]) for p in projects}


async def unlinked(db, limit: int = 300) -> List[Dict[str, Any]]:
    """Running costs whose words name a customer with a project, but which aren't entered for it: Data check offers the link."""
    skip = {"solar", "site", "transport", "labour", "labor", "charge", "charges", "for", "the", "and", "from", "paid", "cash", "advance", "sri", "shri", "mr", "mrs", "project", "house", "home", "work", "farm", "stores", "traders", "store"}
    names = lambda v: {x for x in re.findall(r"[a-z]{4,}", str(v or "").lower())} - skip  # noqa: E731
    ps = await db.projects.find({"status": {"$in": ["approved", "completed"]}, "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
    known = [(p, names((p.get("customer") or {}).get("name"))) for p in ps]
    out = []
    async for e in db.account_entries.find({"entry_type": {"$in": ["operational_expense", "partner_payment"]}, "partner_id": {"$in": [None, ""]}, "project_id": {"$in": [None, ""]}}).sort("entry_date", -1):
        said = names(e.get("description"))
        near = sorted(((len(said & n), p) for p, n in known if said & n), key=lambda x: (-x[0], -(1 if won_day(x[1]) <= str(e.get("entry_date")) else 0)))
        if near:
            out.append({"entry": e, "projects": [p for _, p in near[:4]]})
        if len(out) >= limit:
            break
    return out


def label(p: Dict[str, Any]) -> str:
    return ", ".join(str(x) for x in ((p.get("customer") or {}).get("name"), p.get("reference_number")) if x)


def clean_type(v: Any, words: Optional[str] = None) -> str:
    return v if v in COST_TYPES else guess_type(words)
