"""Material a project needed by its quotation against what it really took, item by item.

Took = what went to the site, less what came back to the store and what is still lying there. The material check says how much of that
was used, damaged or is missing; without one, everything sent counts as used and the row says it wasn't checked.

Panels, inverters, batteries and added items are quoted in numbers. The structure and the cables are quoted as an amount per kW, so
they are compared in rupees with the goods of that kind that went out.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional

from bson import ObjectId

import categories
from money import money
from project_items import _name, key, quoted_items
from project_numbers import FIELDS, _f, project_kw

LUMPS = {"structure": ("Structure", ("mounting_structures",)), "cabling": ("Cables and electrical", ("cables_accessories", "bos"))}
NEED = {**{k: v for k, v in FIELDS.items() if not k.startswith("custom_fields")}, "custom_fields.proposed_solution": 1, "selected_items": 1}


def _lump_cost(project: Dict[str, Any], k: str) -> Optional[float]:
    """What the quotation allowed for it, at cost; None when it isn't in there."""
    from invoicing import _line_cost
    ln = ((project.get("cost_estimation") or {}).get("system_lines") or {}).get(k)
    if not isinstance(ln, dict) or ln.get("excluded") or _f(ln.get("amount")) <= 0:
        return None
    cost = _line_cost(ln)
    return round(cost if cost is not None else _f(ln["amount"]), 2)


async def of_projects(db, projects: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{project id: {state: checked | sent | none, rows, estimated, actual, over, damaged, missing, at_site}} (rupees)."""
    ps = {str(p["_id"]): p for p in projects}
    if not ps:
        return {}
    many = {"$in": list(ps)}
    sent: Dict[str, Dict[str, Dict[str, Any]]] = {pid: {} for pid in ps}
    async for d in db.deliveries.find({"project_id": many, "status": {"$ne": "cancelled"}}):
        for i in d.get("items") or []:
            row = sent[str(d["project_id"])].setdefault(key(i.get("inventory_item_id"), i.get("name")), {"item_id": i.get("inventory_item_id") or None, "name": i.get("name"), "sent": 0.0, "cost": 0.0})
            row["sent"] += _f(i.get("qty"))
            row["cost"] += _f(i.get("qty")) * _f(i.get("cost_price"))
    checks = {str(c["project_id"]): c async for c in db.material_reconciliation.find({"project_id": many})}
    logs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)          # how it was noted before there were deliveries and checks
    async for u in db.material_usage_logs.find({"project_id": many}):
        logs[str(u["project_id"])].append(u)
    ids = {str(r["item_id"]) for rows in sent.values() for r in rows.values() if r["item_id"]} | {str(ln.get("inventory_item_id")) for c in checks.values() for ln in c.get("lines") or [] if ln.get("inventory_item_id")}
    stock = {str(i["_id"]): i async for i in db.inventory_items.find({"_id": {"$in": [ObjectId(i) for i in ids if ObjectId.is_valid(i)]}}, {"name": 1, "unit_price": 1, "category": 1})}
    return {pid: _one(p, await quoted_items(db, p), sent[pid], checks.get(pid), logs.get(pid, []), stock) for pid, p in ps.items()}


def _one(project: Dict[str, Any], quoted: List[Dict[str, Any]], sent: Dict[str, Dict[str, Any]], check: Optional[Dict[str, Any]], logs: List[Dict[str, Any]], stock: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    rows: Dict[str, Dict[str, Any]] = {}

    def row(k, name, item_id=None):
        it = stock.get(str(item_id or "")) or {}
        return rows.setdefault(k, {"key": k, "name": it.get("name") or name or "Item", "item_id": item_id, "category": categories.canonical(it["category"]) if it.get("category") else categories.guess(name), "quoted": 0.0, "sent": 0.0, "back": 0.0, "at_site": 0.0, "used": None, "damaged": 0.0, "missing": 0.0, "actual": 0.0, "unit_cost": _f(it.get("unit_price"))})
    by_name = {_name(q["name"]): key(q["inventory_item_id"], q["name"]) for q in quoted}
    for q in quoted:
        r = row(key(q["inventory_item_id"], q["name"]), q["name"], q["inventory_item_id"])
        r.update({"quoted": q["qty"], "unit_cost": _f(q["unit_cost"]) or r["unit_cost"], "category": r["category"] or (categories.canonical(q["category"]) if q.get("category") else None)})
    same = lambda k, name: k if k in rows else by_name.get(_name(name), k)  # noqa: E731  (typed by name in one place, picked in the other)
    for k, s in sent.items():
        r = row(same(k, s["name"]), s["name"], s["item_id"])
        r["sent"] += s["sent"]
        if s["cost"] > 0 and s["sent"] > 0:
            r["unit_cost"] = round(s["cost"] / s["sent"], 4)
    state = "sent" if sent else "none"
    if check:
        state = "checked"
        for ln in check.get("lines") or []:
            r = row(same(key(ln.get("inventory_item_id"), ln.get("name")), ln.get("name")), ln.get("name"), ln.get("inventory_item_id"))
            r["sent"] = max(r["sent"], _f(ln.get("qty_issued")))
            r.update({"back": _f(ln.get("qty_returned")), "at_site": _f(ln.get("qty_at_site")), "used": _f(ln.get("qty_consumed")), "damaged": _f(ln.get("qty_damaged"))})
            r["unit_cost"] = r["unit_cost"] or _f(ln.get("unit_cost"))
    elif not sent and logs:
        state = "checked"
        for u in logs:
            r = row(key(None, u.get("item_name")) if _name(u.get("item_name")) not in by_name else by_name[_name(u.get("item_name"))], u.get("item_name"))
            r.update({"quoted": r["quoted"] or _f(u.get("estimated_qty")), "sent": r["sent"] + _f(u.get("actual_qty")), "damaged": r["damaged"] + _f(u.get("wastage")), "used": (r["used"] or 0) + max(_f(u.get("actual_qty")) - _f(u.get("wastage")), 0)})
    for r in rows.values():
        r["actual"] = round(max(r["sent"] - r["back"] - r["at_site"], 0), 3)
        r["missing"] = round(max(r["actual"] - r["used"] - r["damaged"], 0), 3) if r["used"] is not None else 0.0
        r["used"] = round(r["used"] if r["used"] is not None else r["actual"], 3)

    # the structure and the cables: rupees allowed against the goods of that kind
    lumps = []
    for k, (label, cats) in LUMPS.items():
        allowed = _lump_cost(project, k)
        its = [r for r in rows.values() if r["quoted"] <= 0 and r["category"] in cats] if allowed is not None else []
        if allowed is None or (not its and state == "none"):
            continue
        for r in its:
            rows.pop(r["key"])
        lumps.append({"key": f"lump:{k}", "name": label, "lump": True, "quoted_value": allowed, "actual_value": round(sum(r["actual"] * r["unit_cost"] for r in its), 2), "items": its, "started": bool(its), "no_cost": any(r["unit_cost"] <= 0 for r in its)})
    out = []
    for r in rows.values():
        started = state == "checked" or r["sent"] > 0
        out.append({**r, "lump": False, "started": started, "diff": round(r["actual"] - r["quoted"], 3), "quoted_value": round(r["quoted"] * r["unit_cost"], 2), "actual_value": round(r["actual"] * r["unit_cost"], 2), "no_cost": r["unit_cost"] <= 0 and (r["actual"] > 0 or r["quoted"] > 0)})
    out = [*sorted(out, key=lambda r: (r["quoted"] <= 0, -(r["quoted_value"] or r["actual_value"]))), *lumps]
    done = [r for r in out if r["started"]]
    every = [x for r in out for x in (r["items"] if r["lump"] else [r])]
    for r in out:
        r["over_value"] = round(r["actual_value"] - r["quoted_value"], 2) if r["started"] and not r["no_cost"] else 0.0
        r["over_pct"] = round((r["actual_value"] - r["quoted_value"]) / r["quoted_value"] * 100, 1) if r["started"] and r["quoted_value"] > 0 else None
    # while goods are still going out, an item that has less than quoted isn't a saving
    finished = project.get("status") == "completed"
    over = [r["over_value"] for r in done if finished or r["over_value"] > 0]
    return {"state": state, "finished": finished, "rows": out, "kw": project_kw(project) or None, "estimated": round(sum(r["quoted_value"] for r in out), 2), "actual": round(sum(r["actual_value"] for r in done), 2), "over": round(sum(over), 2),
            "damaged": round(sum(x["damaged"] * x["unit_cost"] for x in every), 2), "missing": round(sum(x["missing"] * x["unit_cost"] for x in every), 2), "at_site": round(sum(x["at_site"] * x["unit_cost"] for x in every), 2), "no_cost": [r["name"] for r in out if r["no_cost"]]}


def beyond(got: Dict[str, Any], pct: float) -> List[Dict[str, Any]]:
    """The items that took more than their estimate by over `pct` %: [{name, text, value, pct}]."""
    out = []
    for r in got["rows"]:
        a, q = (r["actual_value"], r["quoted_value"]) if r["lump"] else (r["actual"], r["quoted"])
        if not r["started"] or q <= 0 or (a - q) / q * 100 <= pct:
            continue
        out.append({"name": r["name"], "value": max(round(r["over_value"]), 0), "pct": round((a - q) / q * 100, 1), "text": f"{money(a)} against {money(q)} allowed" if r["lump"] else f"{a:g} against {q:g} quoted"})
    return out


def by_item(pictures: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The same item over many projects: quoted, taken, difference and what it cost. Only projects whose goods went out."""
    out: Dict[str, Dict[str, Any]] = {}
    for g in pictures:
        for r in g["rows"]:
            if r["lump"] or not r["started"]:
                continue
            x = out.setdefault(_name(r["name"]), {"item": r["name"], "projects": 0, "quoted": 0.0, "actual": 0.0, "damaged": 0.0, "missing": 0.0, "value": 0.0})
            x["projects"] += 1
            for k in ("quoted", "actual", "damaged", "missing"):
                x[k] = round(x[k] + r[k], 3)
            x["value"] = round(x["value"] + r["over_value"], 2)
    return sorted(out.values(), key=lambda x: (-abs(x["value"]), x["item"]))


def per_kw(pictures: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Structure and cables of finished jobs: what the quotations allow for a kW, and what a kW really took."""
    t: Dict[str, Dict[str, float]] = {}
    for g in pictures:
        for r in g["rows"]:
            if r["lump"] and r["started"] and g["finished"] and g["kw"] and not r["no_cost"]:
                x = t.setdefault(r["name"], {"projects": 0, "kw": 0.0, "quoted": 0.0, "actual": 0.0})
                x["projects"], x["kw"], x["quoted"], x["actual"] = x["projects"] + 1, x["kw"] + g["kw"], x["quoted"] + r["quoted_value"], x["actual"] + r["actual_value"]
    return [{"name": k, "projects": v["projects"], "allowed_per_kw": round(v["quoted"] / v["kw"]), "took_per_kw": round(v["actual"] / v["kw"])} for k, v in t.items() if v["kw"]]
