"""GST month by month: what was charged on bills, what was paid on purchases, and what went to the government.

A working figure for the owner, not a return: the accountant files from the invoices themselves."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from buying import bought
from business_numbers import DEAD_SALE
from dates import add_months, ist_day, month_end, month_start, to_day, today_ist
from money import _in_branch
from project_numbers import _f


async def gst_months(db, loc: Optional[Dict[str, Any]] = None, months: int = 6) -> List[Dict[str, Any]]:
    """Newest first: {month, sales, invoices, output, purchases, input, manual_output, manual_input, net, paid, no_gst_orders}.
    `net` is what the month adds to the GST still to pay (negative: credit carried forward)."""
    loc = loc or {}
    this = month_start(today_ist())
    start, end = add_months(this, -(months - 1)).isoformat(), month_end(this).isoformat()
    rows: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
    async for s in db.sales.find({**loc, "status": {"$nin": list(DEAD_SALE)}, "sale_date": {"$gte": start, "$lte": end}}, {"sale_date": 1, "gst_total": 1}):
        rows[ist_day(s["sale_date"])[:7]]["sales"] += _f(s.get("gst_total"))
    async for i in db.project_invoices.find({"invoice_number": {"$exists": True}, "status": {"$ne": "cancelled"}, "invoice_date": {"$gte": start, "$lte": end}}, {"invoice_date": 1, "total_cgst": 1, "total_sgst": 1, "total_igst": 1, "location_id": 1}):
        if _in_branch(loc, i.get("location_id")):
            rows[ist_day(i["invoice_date"])[:7]]["invoices"] += _f(i.get("total_cgst")) + _f(i.get("total_sgst")) + _f(i.get("total_igst"))
    for b in await bought(db, loc, start, end):
        r = rows[b["day"][:7]]
        r["purchases"] += b["gst"]
        r["no_gst_orders"] += 1 if b["gst"] <= 0 else 0
    async for e in db.account_entries.find({"entry_type": {"$in": ["gst_input", "gst_paid", "gst_payment"]}, "entry_date": {"$gte": start, "$lte": end}}):
        if _in_branch(loc, e.get("location_id")):
            rows[str(e["entry_date"])[:7]][{"gst_input": "manual_input", "gst_paid": "manual_output", "gst_payment": "paid"}[e["entry_type"]]] += _f(e.get("amount"))
    out = []
    for n in range(months):
        m = add_months(this, -n)
        r = rows[m.strftime("%Y-%m")]
        output, inp = r["sales"] + r["invoices"] + r["manual_output"], r["purchases"] + r["manual_input"]
        out.append({"month": m.strftime("%Y-%m"), "label": to_day(m.isoformat()).strftime("%b %Y"), **{k: round(r[k], 2) for k in ("sales", "invoices", "purchases", "manual_output", "manual_input", "paid")},
                    "output": round(output, 2), "input": round(inp, 2), "net": round(output - inp, 2), "no_gst_orders": int(r["no_gst_orders"])})
    return out
