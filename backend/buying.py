"""Purchases: what a purchase order comes to with GST, which orders count as bought, and spotting the ones that were entered
twice — once in Odoo and once here."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from dates import between, days_between, ist_day
from project_numbers import _f

# an order counts as bought once someone has approved it; an Odoo RFQ (a price enquiry) or a cancelled one never does
PLACED = ("approved", "arrived", "qc_done", "part_received", "completed")
OPEN = ("approved", "arrived", "qc_done", "part_received")          # placed, goods not all in yet
SAME_WITHIN_DAYS = 45


# ───────────── amounts ─────────────
def line_amounts(it: Dict[str, Any]) -> Dict[str, float]:
    """One line: before GST, GST and with GST. `price_includes_gst` says how the price was typed. A line without a GST rate
    is taken as typed (older orders have no rate)."""
    if it.get("line_total") is not None and it.get("subtotal") is not None:       # from Odoo: its own figures
        net, total = _f(it["subtotal"]), _f(it["line_total"])
        return {"net": round(net, 2), "gst": round(total - net, 2), "total": round(total, 2)}
    amount = _f(it.get("qty") if it.get("qty") is not None else it.get("quantity")) * _f(it.get("unit_price")) * (1 - _f(it.get("discount_pct")) / 100)
    pct = _f(it.get("gst_pct"))
    if it.get("price_includes_gst"):
        net = amount / (1 + pct / 100)
        return {"net": round(net, 2), "gst": round(amount - net, 2), "total": round(amount, 2)}
    gst = amount * pct / 100
    return {"net": round(amount, 2), "gst": round(gst, 2), "total": round(amount + gst, 2)}


def unit_cost(it: Dict[str, Any]) -> float:
    """What one piece cost before GST — the number that belongs on the stock item (GST is claimed back, and is added again
    when the item is sold)."""
    price = _f(it.get("unit_price")) * (1 - _f(it.get("discount_pct")) / 100)
    return round(price / (1 + _f(it.get("gst_pct")) / 100), 2) if it.get("price_includes_gst") else round(price, 2)


def order_amounts(items: List[Dict[str, Any]]) -> Dict[str, float]:
    rows = [line_amounts(i) for i in items or []]
    return {k: round(sum(r[k] for r in rows), 2) for k in ("net", "gst", "total")}


def po_total(po: Dict[str, Any]) -> float:
    """What the order costs, with GST."""
    if po.get("grand_total") is not None:
        return _f(po["grand_total"])
    items = po.get("items") or []
    return order_amounts(items)["total"] if items else _f(po.get("total_amount"))


def po_net(po: Dict[str, Any]) -> float:
    if po.get("source") == "odoo" and po.get("total_amount") is not None:
        return _f(po["total_amount"])
    items = po.get("items") or []
    return order_amounts(items)["net"] if items else _f(po.get("total_amount"))


def po_day(po: Dict[str, Any]) -> str:
    return ist_day(po.get("order_date")) or ist_day(po.get("created_at"))


def is_rfq(po: Dict[str, Any]) -> bool:
    """A price enquiry in Odoo: nobody here can approve it, and nothing has been bought."""
    return po.get("source") == "odoo" and (po.get("odoo") or {}).get("state") in ("draft", "sent", "to approve")


def is_placed(po: Dict[str, Any]) -> bool:
    return po.get("status") in PLACED and not is_rfq(po)


def waits_for_approval(po: Dict[str, Any]) -> bool:
    return po.get("status") == "pending" and not po.get("read_only") and po.get("source") != "odoo"


# ───────────── the same purchase in Odoo and here ─────────────
def _name(v: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def _same_vendor(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    if a.get("vendor_id") and a.get("vendor_id") == b.get("vendor_id"):
        return True
    x, y = _name(a.get("supplier_name")), _name(b.get("supplier_name"))
    return bool(x and y) and (x == y or (min(len(x), len(y)) >= 5 and (x.startswith(y) or y.startswith(x))))


def _same_amount(mine: Dict[str, Any], theirs: Dict[str, Any], same_vendor: bool) -> bool:
    """People type prices with or without GST, so either of Odoo's totals may match. With the same vendor a small rounding
    difference is fine (₹84,000 typed for ₹84,005.60)."""
    typed = {round(po_total(mine), 2), round(po_net(mine), 2), round(_f(mine.get("total_amount")), 2)} - {0.0}
    odoo = {round(po_total(theirs), 2), round(po_net(theirs), 2)} - {0.0}
    return any(abs(a - b) <= (min(max(2.0, b * 0.001), 100.0) if same_vendor else 2.0) for a in typed for b in odoo)


def pair_duplicates(pos: List[Dict[str, Any]]) -> Dict[str, str]:
    """{Odoo order id: the Sensoper order id that is the same purchase}. One someone linked by hand always wins, one they
    said is different is never paired. Otherwise: the same amount (₹1,000 or more) within 45 days from the same vendor — or
    within 10 days and to the rupee when the vendor's name was typed differently."""
    mine = [p for p in pos if p.get("source") != "odoo"]
    odoo = {str(p["_id"]): p for p in pos if p.get("source") == "odoo"}
    out: Dict[str, str] = {}
    used = set()
    for p in mine:
        link = p.get("same_as_po_id")
        if link and str(link) in odoo:
            out[str(link)] = str(p["_id"])
            used.add(str(p["_id"]))
    found = []
    for p in mine:
        if str(p["_id"]) in used or p.get("status") in ("rejected", "cancelled", "reversed"):
            continue
        for oid, o in odoo.items():
            if oid in out or oid in (p.get("not_same_as") or []) or not is_placed(o) or po_total(o) < 1000:
                continue
            gap, vendor = abs(days_between(po_day(p), po_day(o))), _same_vendor(p, o)
            if gap <= (SAME_WITHIN_DAYS if vendor else 10) and _same_amount(p, o, vendor):
                found.append((0 if vendor else 1, gap, str(p["_id"]), oid))
    for _, _, pid, oid in sorted(found):
        if pid not in used and oid not in out:
            out[oid] = pid
            used.add(pid)
    return out


PO_FIELDS = {"po_number": 1, "supplier_name": 1, "vendor_id": 1, "items": 1, "total_amount": 1, "grand_total": 1, "gst_total": 1, "status": 1, "source": 1, "odoo": 1,
             "order_date": 1, "created_at": 1, "location_id": 1, "same_as_po_id": 1, "not_same_as": 1, "read_only": 1, "expected_delivery": 1, "created_by_name": 1}


async def orders(db, query: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Real orders, each once and oldest first: no price enquiries, nothing rejected or cancelled, and one that is in both Odoo and
    here keeps this side's record. `query` narrows the result after the pairs are found."""
    pos = await db.purchase_orders.find({}).to_list(None)
    twins = pair_duplicates(pos)
    keep = {str(p["_id"]) async for p in db.purchase_orders.find(query, {"_id": 1})} if query else None
    return sorted((p for p in pos if is_placed(p) and str(p["_id"]) not in twins and (keep is None or str(p["_id"]) in keep)), key=po_day)


async def bought(db, loc: Optional[Dict[str, Any]] = None, start: Optional[str] = None, end: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every purchase placed in the period, once: {day, total, net, gst, vendor, ref, status, open, id, location_id, also}.
    `also` is the Odoo number when the purchase is in both systems (Odoo's amount is used; it carries the right GST)."""
    pos = await db.purchase_orders.find(loc or {}, PO_FIELDS).to_list(None)
    pairs = pair_duplicates(pos)
    by_id = {str(p["_id"]): p for p in pos}
    mirror = {mine: by_id[odoo] for odoo, mine in pairs.items()}
    rows = []
    for p in pos:
        pid = str(p["_id"])
        if pid in pairs or not is_placed(p):
            continue
        o = mirror.get(pid)
        day = po_day(o or p)
        if not between(day, start, end):
            continue
        src = o or p
        total, net = po_total(src), po_net(src)
        rows.append({"day": day, "total": round(total, 2), "net": round(net, 2), "gst": round(total - net, 2), "vendor": p.get("supplier_name") or "Vendor",
                     "ref": p.get("po_number"), "status": p.get("status"), "open": p.get("status") in OPEN, "id": pid, "location_id": str(p.get("location_id") or ""),
                     "also": o.get("po_number") if o else None, "odoo": p.get("source") == "odoo"})
    return rows
