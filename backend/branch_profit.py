"""What each branch earns: its sales, less what the goods and the installations cost, less what the branch spends to run.

A project's cost is its real one (project_costs.py: what was sent and spent, with the quotation standing in for what nobody has entered),
so money spent for a site isn't taken off a second time as a running cost. A salary belongs to the branch of the person. What belongs to
no branch (loan interest, a shared advertisement) is shown on its own, and can be shared out by sales.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from bson import ObjectId

import money
import project_costs
from business_numbers import sold
from locations import all_branches, branch_at
from project_numbers import WON, _f, margin_pct

NONE = ""          # records without a branch


def _r(v: float) -> float:
    return round(float(v or 0), 2)


async def _projects(db, rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{project id: {cost, blind}}: the real cost without the days of our own team, whose salaries are counted below."""
    ids = [ObjectId(r["id"]) for r in rows if r["stream"] == "projects"]
    docs = await db.projects.find({"_id": {"$in": ids}}, project_costs.NEED).to_list(None) if ids else []
    out = {}
    for pid, p in (await project_costs.of_projects(db, docs)).items():
        own = sum(_f(x["cost"]) for x in p["lines"] if str(x["from"]).startswith("Site diary"))
        cost = p["actual_cost"] - own + p["missing_cost"]
        out[pid] = {"cost": _r(cost), "blind": p["not_known"], "known": cost > 0 and not (p["not_known"] and not p["started"]), "entered": p["actual_cost"] > own}
    return out


async def _for_a_site(db) -> Any:
    """Is this payment already in a project's cost? Costs entered for a won project, and what subcontractors got for a job on one."""
    won = {str(p["_id"]) async for p in db.projects.find({"status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, {"_id": 1})}
    jobs = {str(a["_id"]): str(a.get("project_id") or "") async for a in db.partner_assignments.find({"status": {"$ne": "cancelled"}}, {"project_id": 1})}
    paid = {str(p["_id"]): jobs.get(str(p.get("assignment_id"))) async for p in db.partner_payments.find({}, {"assignment_id": 1})}
    entry = {str(e["_id"]): paid.get(str(e.get("reference_id"))) async for e in db.account_entries.find({"entry_type": "partner_payment", "partner_id": {"$nin": [None, ""]}}, {"reference_id": 1})}
    return lambda r: str(r.get("project_id") or "") in won or (entry.get(r["id"]) or "") in won


async def _where(db) -> Dict[str, str]:
    """{person: their branch}."""
    out = {}
    async for u in db.users.find({}, {"default_location_id": 1, "location_ids": 1}):
        ids = u.get("location_ids") or []
        out[str(u["_id"])] = str(u.get("default_location_id") or (ids[0] if len(ids) == 1 else NONE))
    return out


async def work_out(db, start: Optional[str], end: Optional[str], only: Optional[List[str]] = None) -> Dict[str, Any]:
    """{branches, none, common, total} for a period. `only`: the branches this person may see."""
    names = await all_branches(db)
    known_ids = {b["id"] for b in names}
    sales = await sold(db, {}, start, end)
    site, where, spent_for_site = await _projects(db, sales), await _where(db), await _for_a_site(db)
    blank = lambda: {"sales": 0.0, "net": 0.0, "gross": 0.0, "known": 0.0, "unknown": 0.0, "count": 0, "kw": 0.0, "projects": 0, "costs": 0.0, "kinds": defaultdict(float), "collected": 0.0, "owed": 0.0, "late": 0.0, "streams": defaultdict(float), "lines": [], "spent": []}  # noqa: E731
    at: Dict[str, Dict[str, Any]] = defaultdict(blank)
    of = lambda x: str(x or "") if str(x or "") in known_ids else NONE  # noqa: E731

    for r in sales:
        b, p = at[of(r["location_id"])], site.get(r["id"]) if r["stream"] == "projects" else None
        profit, known = (r["net"] - p["cost"], r["net"]) if p and p["known"] else (0.0, 0.0) if p else (r["profit"], r["known"])
        b["sales"], b["net"], b["gross"], b["known"], b["unknown"] = b["sales"] + r["value"], b["net"] + r["net"], b["gross"] + profit, b["known"] + known, b["unknown"] + (r["net"] - known if p else r["unknown"] or (0 if known else r["net"]))
        b["count"], b["kw"], b["projects"] = b["count"] + 1, b["kw"] + r["kw"], b["projects"] + (r["stream"] == "projects")
        b["streams"][r["stream"]] += r["value"]
        b["lines"].append({"day": r["day"], "stream": r["stream"], "ref": r["ref"], "customer": r.get("customer") or "Customer", "net": _r(r["net"]), "profit": _r(profit) if known else None,
                           "link": f"/dashboard/projects/{r['id']}" if r["stream"] == "projects" else f"/dashboard/sales?sale={r['id']}" if r["stream"] == "sales" else f"/dashboard/amc?contract={r['id']}" if r["stream"] == "amc" else "/dashboard/ecommerce"})

    def cost(branch: str, r: Dict[str, Any], amount: float) -> None:
        if amount:
            at[branch]["costs"] += amount
            at[branch]["kinds"][r["kind"]] += amount
            at[branch]["spent"].append({"day": r["day"], "kind": money.KIND_LABEL.get(r["kind"], r["kind"]), "what": r["what"], "amount": _r(amount)})
    for r in await money.outflows(db, {}, start, end):
        if not r["cost"] or spent_for_site(r):
            continue
        people = r.get("people") or {}
        whole = sum(people.values())
        if whole > 0:
            for uid, v in people.items():
                cost(of(where.get(uid)), r, r["amount"] * v / whole)
        else:
            cost(of(r["location_id"]), r, r["amount"])
    for r in await money.receipts(db, {}, start, end):
        if r["income"]:
            at[of(r["location_id"])]["collected"] += r["amount"]
    for d in await money.dues(db):
        if not d["running"]:
            at[of(d["location_id"])]["owed"] += d["balance"]
            at[of(d["location_id"])]["late"] += d["balance"] if d["overdue_days"] > 0 else 0

    def out(b: Dict[str, Any], **who) -> Dict[str, Any]:
        lines, spent = sorted(b["lines"], key=lambda x: x["day"], reverse=True), sorted(b["spent"], key=lambda x: -x["amount"])
        return {**who, **{k: _r(b[k]) for k in ("sales", "net", "gross", "unknown", "kw", "costs", "collected", "owed", "late")}, "count": b["count"], "projects": b["projects"], "margin_pct": margin_pct(b["gross"], b["known"]), "result": _r(b["gross"] - b["costs"]),
                "result_pct": margin_pct(b["gross"] - b["costs"], b["net"]), "kinds": [{"key": k, "label": money.KIND_LABEL.get(k, k), "value": _r(v)} for k, v in sorted(b["kinds"].items(), key=lambda x: -x[1])],
                "streams": [{"key": k, "value": _r(v)} for k, v in sorted(b["streams"].items(), key=lambda x: -x[1])], "lines": lines[:40], "spent": spent[:40]}
    rows = [out(at[b["id"]], id=b["id"], name=b["short"], type=b["type"]) for b in names if (b["type"] != "warehouse" or at[b["id"]]["count"] or at[b["id"]]["costs"]) and (only is None or b["id"] in only)]
    none = out(at[NONE], id=NONE, name="No branch", type="none") if only is None else None
    if none and not (none["count"] or none["costs"] or none["collected"] or none["owed"]):
        none = None
    sales_net = sum(r["net"] for r in rows)
    for r in rows:          # the costs that belong to no branch, by each one's part of the sales
        r["share"] = _r(none["costs"] * r["net"] / sales_net) if none and sales_net > 0 else 0.0
        r["after_share"] = _r(r["result"] - r["share"])
    rows.sort(key=lambda r: (-r["result"], -r["sales"], r["name"]))
    every = [*rows, *([none] if none else [])]
    total = {k: _r(sum(r[k] for r in every)) for k in ("sales", "net", "gross", "unknown", "costs", "result", "collected", "owed", "late", "kw")}
    return {"branches": rows, "none": none, "total": {**total, "count": sum(r["count"] for r in every), "margin_pct": margin_pct(total["gross"], sum(at[r["id"]]["known"] for r in every)), "result_pct": margin_pct(total["result"], total["net"])}}


# ───────────── records without a branch (Data check) ─────────────
KINDS = {"sales": "Sale", "projects": "Project", "amc_contracts": "Maintenance contract", "account_entries": "Expense"}


async def without_branch(db) -> List[Dict[str, Any]]:
    """Sales, won projects, contracts and expenses since 1 April that belong to no branch, each with the likeliest one first: the
    branch in the customer's own town, else the one of whoever entered it, else the head office."""
    from dates import fy_start, ist_day, today_ist
    from project_numbers import FIELDS, project_price, won_day
    since, bs = fy_start(today_ist()).isoformat(), [b for b in await all_branches(db) if b["type"] != "warehouse"]
    if len(bs) < 2:
        return []
    head, where, out = next((b["id"] for b in bs if b["type"] == "head_office"), bs[0]["id"]), await _where(db), []
    none = {"location_id": {"$in": [None, ""]}}

    def add(kind: str, d: Dict[str, Any], day: str, amount: float, who: Any, by: Any, *places: Any) -> None:
        first = branch_at(bs, *places) or where.get(str(by or "")) or head
        order = [*(b for b in bs if b["id"] == first), *(b for b in bs if b["id"] != first)]
        out.append({"id": f"{kind}:{d['_id']}", "title": f"{money.money(round(amount))}: {who or 'No name'}", "detail": f"{KINDS[kind]}, {day}", "day": day, "options": [{"id": b["id"], "label": b["short"]} for b in order]})
    async for s in db.sales.find({**none, "status": {"$nin": ["cancelled", "returned"]}, "sale_date": {"$gte": since}}, {"customer": 1, "grand_total": 1, "sale_date": 1, "sold_by": 1, "invoice_number": 1}):
        c = s.get("customer") or {}
        add("sales", s, ist_day(s.get("sale_date")), _f(s.get("grand_total")), c.get("name"), s.get("sold_by"), c.get("city"), c.get("district"), c.get("address"))
    async for p in db.projects.find({**none, "status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, FIELDS):
        if won_day(p) >= since:
            place = p.get("location") or {}
            add("projects", p, won_day(p), project_price(p), (p.get("customer") or {}).get("name"), p.get("created_by"), place.get("district"), place.get("address"))
    async for c in db.amc_contracts.find({**none, "status": {"$ne": "cancelled"}, "start_date": {"$gte": since}}, {"customer_name": 1, "annual_value": 1, "start_date": 1, "district": 1, "site_address": 1}):
        add("amc_contracts", c, str(c.get("start_date"))[:10], _f(c.get("annual_value")), c.get("customer_name"), None, c.get("district"), c.get("site_address"))
    async for e in db.account_entries.find({**none, "shared": {"$ne": True}, "entry_type": {"$in": list(money.EXPENSES)}, "entry_date": {"$gte": since}}, {"description": 1, "amount": 1, "entry_date": 1, "entered_by_id": 1, "target_district": 1}):
        add("account_entries", e, str(e.get("entry_date"))[:10], _f(e.get("amount")), e.get("description") or "Expense", e.get("entered_by_id"), e.get("target_district"), e.get("description"))
    out.sort(key=lambda r: r["day"], reverse=True)
    return out


async def give_branch(db, user, ids: List[str], body: Dict[str, Any]) -> int:
    """`value`: the branch for all of them; without it each gets the one suggested."""
    known, n = {r["id"]: r for r in await without_branch(db)}, 0
    for i in ids:
        row = known.get(i)
        want = str(body.get("value") or "") or (row["options"][0]["id"] if row else "")
        if not row or want not in {o["id"] for o in row["options"]}:
            continue
        kind, id_ = i.split(":", 1)
        n += (await db[kind].update_one({"_id": ObjectId(id_)}, {"$set": {"location_id": want}})).modified_count
        if kind == "sales":
            await db.customer_credits.update_many({"reference_type": "sale", "reference_id": id_}, {"$set": {"location_id": want}})
        if kind == "projects":
            await db.account_entries.update_many({"project_id": id_, "location_id": {"$in": [None, ""]}}, {"$set": {"location_id": want}})
    return n
