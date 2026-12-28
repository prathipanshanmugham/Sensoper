"""Brand Returns report (Iteration 49 §1) — goods sent back to suppliers: by supplier, item, reason and month, their value, how long
the brand took, and a supplier ranking by return rate (returned quantity ÷ quantity bought from them). GET /api/reports/brand_returns."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Dict

from buying import is_placed, pair_duplicates
from dates import ist_day
from project_numbers import _f


def _hours(a: Any, b: Any):
    try:
        return round((datetime.fromisoformat(str(b).replace("Z", "+00:00")) - datetime.fromisoformat(str(a).replace("Z", "+00:00"))).total_seconds() / 3600, 1)
    except (TypeError, ValueError):
        return None


async def brand_returns_report(a) -> Dict[str, Any]:
    key = lambda v: " ".join(str(v or "").lower().split())  # noqa: E731
    items = await a.db.inventory_items.find({}, {"name": 1, "unit_price": 1, "category": 1}).to_list(None)
    by_id, by_name = {str(i["_id"]): i for i in items}, {key(i.get("name")): i for i in items}
    of = lambda r: by_id.get(str(r.get("inventory_item_id"))) or by_name.get(key(r.get("item_name"))) or {}  # noqa: E731
    who = lambda r: str(r.get("supplier_name") or r.get("brand") or r.get("supplier") or "Unknown").strip()  # noqa: E731
    want = key(a.category).replace(" ", "_")
    returns = [r for r in await a.db.brand_returns.find(a.loc).to_list(None) if a.has(r.get("created_at")) and r.get("status") != "cancelled" and (not a.supplier or key(a.supplier) in key(who(r)))
               and (not want or key(of(r).get("category")).replace(" ", "_") == want)]

    # what was bought from each supplier: real orders, each once (not price enquiries, not the Odoo copy as well)
    pos = await a.db.purchase_orders.find({}, None).to_list(None)
    twins = pair_duplicates(pos)
    bought_qty: Dict[str, float] = defaultdict(float)
    orders: Dict[str, int] = defaultdict(int)
    for po in pos:
        if is_placed(po) and str(po["_id"]) not in twins:
            orders[key(po.get("supplier_name"))] += 1
            bought_qty[key(po.get("supplier_name"))] += sum(_f(i.get("qty") or i.get("quantity")) for i in po.get("items") or [])

    blank = lambda: {"count": 0, "qty": 0.0, "value": 0.0}  # noqa: E731
    sup = defaultdict(lambda: {**blank(), "open": 0, "resolved": 0, "hours": []})
    per_item, reasons, monthly = defaultdict(blank), defaultdict(blank), defaultdict(blank)
    rows = []
    for r in returns:
        item, qty = of(r), _f(r.get("quantity"))
        value, done = qty * (_f(r.get("unit_cost")) or _f(item.get("unit_price"))), r.get("status") == "completed"
        hrs = _hours(r.get("created_at"), r.get("completed_at")) if done else None
        rows.append({"id": str(r["_id"]), "date": ist_day(r.get("created_at")), "supplier": who(r), "item": r.get("item_name"), "category": str(item.get("category") or "—").replace("_", " "), "quantity": qty, "value": round(value),
                     "reason": r.get("reason") or "—", "status": "resolved" if done else "open", "outcome": str(r.get("outcome") or "").replace("_", " "), "resolution_hours": hrs, "raised_by": r.get("created_by_name")})
        s = sup[who(r)]
        s["resolved" if done else "open"] += 1
        if hrs is not None:
            s["hours"].append(hrs)
        for b in (s, per_item[r.get("item_name") or "—"], reasons[r.get("reason") or "—"], monthly[ist_day(r.get("created_at"))[:7] or "—"]):
            b["count"], b["qty"], b["value"] = b["count"] + 1, b["qty"] + qty, b["value"] + value
    rows.sort(key=lambda r: r["date"], reverse=True)

    avg = lambda v: round(sum(v) / len(v), 1) if v else None  # noqa: E731
    ranking = [{"supplier": n, "returns": s["count"], "qty_returned": s["qty"], "qty_purchased": bought_qty[key(n)], "purchase_orders": orders[key(n)], "return_rate_pct": round(s["qty"] / bought_qty[key(n)] * 100, 1) if bought_qty[key(n)] else None,
                "value": round(s["value"]), "open": s["open"], "resolved": s["resolved"], "avg_resolution_hours": avg(s["hours"])} for n, s in sup.items()]
    ranking.sort(key=lambda r: (r["return_rate_pct"] if r["return_rate_pct"] is not None else -1, r["returns"]), reverse=True)
    for n, r in enumerate(ranking, 1):
        r["rank"] = n
    fmt = lambda d: [{"name": k, "count": v["count"], "qty": v["qty"], "value": round(v["value"])} for k, v in sorted(d.items(), key=lambda x: -x[1]["count"])]  # noqa: E731
    took = avg([r["resolution_hours"] for r in rows if r["resolution_hours"] is not None])
    return {
        "summary": {"returns_count": len(rows), "open_count": sum(1 for r in rows if r["status"] == "open"), "resolved_count": sum(1 for r in rows if r["status"] == "resolved"), "returned_value": sum(r["value"] for r in rows),
                    "average_days_count": round(took / 24, 1) if took is not None else 0, "suppliers_count": len(ranking), "highest_return_supplier": next((r["supplier"] for r in ranking if r["return_rate_pct"]), "—")},
        "rows": rows, "supplier_rows": ranking, "item_rows": fmt(per_item), "reason_rows": fmt(reasons), "monthly_rows": sorted(fmt(monthly), key=lambda r: r["name"]),
        "chart_data": [{"name": r["supplier"][:15], "value": r["returns"]} for r in ranking[:8]],
    }
