"""GST set-up that is missing or can't be right: items without a rate or an HSN code, rates that have ended, tax split the wrong way,
GSTINs with a wrong character, purchases whose GST can't be claimed. Shown on Data check, and counted in Accounts → GST.

The rates here are the usual ones for solar goods since 22 September 2025, when the 12% and 28% rates ended. They are a hint: the
accountant decides, and every row can be marked as right.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import categories
from buying import is_placed, line_amounts, po_day
from business_numbers import DEAD_SALE, sale_day
from dates import fy_start, ist_day, now_iso, today_ist
from gst_state import CODES, is_inter_state
from project_numbers import _f

ENDED = "2025-09-22"          # the 12% and 28% rates went that day (GST Council, 56th meeting)
OLD = (12, 28)
RATES = (0, 0.25, 1.5, 3, 5, 18, 40)
MIXED = (8.5, 9.2)            # supply and installation together: 70% at 5% and 30% at 18% is 8.9%
# HSN / SAC: (usual rates, what it is)
USUAL = {"8541": ((5,), "solar panels"), "8504": ((5, 18), "inverters"), "8507": ((18,), "batteries"), "8544": ((18,), "cables"), "7308": ((18,), "steel structures"), "7610": ((18,), "aluminium structures"),
         "8536": ((18,), "switches and connectors"), "8537": ((18,), "ACDB, DCDB and panel boards"), "8413": ((5, 18), "pumps"), "8419": ((5, 18), "water heaters"), "9405": ((5, 18), "lights"), "99": ((18,), "services")}
BY_CATEGORY = {"solar_panels": "8541", "inverters": "8504", "batteries": "8507", "mounting_structures": "7308", "pumps": "8413", "services": "9987"}
_CONNECTORS = r"\b(mc4|connector|mcb|mccb|rccb|isolator|switch|fuse|spd|lug|gland)\b"
_BOXES = r"\b(acdb|dcdb|db box|distribution|junction)\b"
_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


# ───────────── what is usual ─────────────
def suggest_hsn(item: Dict[str, Any]) -> Optional[str]:
    name, cat = str(item.get("name") or "").lower(), categories.canonical(item.get("category")) if item.get("category") else None
    if cat not in BY_CATEGORY and cat not in categories.NOT_GOODS:          # "Other", or a category of their own: the name says more
        cat = categories.guess(name) or cat
        if cat == "solar_panels" and re.search(r"\b(clean\w*|clip|kit|brush|wash\w*)\b", name):
            cat = None          # something for a panel, not a panel
    if item.get("is_service") or cat in categories.NOT_GOODS:
        return "995461" if re.search(r"install|erection|commission", name) else "9965" if re.search(r"transport|freight|deliver", name) else "9987"
    if re.search(_BOXES, name):
        return "8537"
    if re.search(_CONNECTORS, name):
        return "8536"
    if cat == "mounting_structures" and "alumin" in name:
        return "7610"
    if cat in ("cables_accessories", "bos"):
        return "8544" if re.search(r"\b(cable|wire)\b", name) else None
    return BY_CATEGORY.get(cat or "")


def usual(hsn: Any) -> Optional[Tuple[Tuple[float, ...], str]]:
    h = re.sub(r"\D", "", str(hsn or ""))
    return USUAL.get(h[:4]) or USUAL.get("99" if h.startswith("99") else "")


def rates_for(item: Dict[str, Any]) -> Tuple[Tuple[float, ...], str]:
    """((usual rates, most likely first), what it is) for an item, from its code or its kind."""
    got = usual(item.get("hsn_code")) or usual(suggest_hsn(item))
    return got if got else ((18, 5), "")


def odd_rate(pct: Any) -> Optional[str]:
    """What is wrong with a rate on its own, or None."""
    if pct in (None, ""):
        return "No rate"
    p = _f(pct)
    if any(abs(p - x) < 0.01 for x in OLD):
        return f"{p:g}% ended on 22 September 2025"
    if any(abs(p - x) < 0.01 for x in RATES) or MIXED[0] <= p <= MIXED[1]:
        return None
    return f"{p:g}% isn’t a GST rate"


def hsn_problem(hsn: Any, service: bool = False) -> Optional[str]:
    h = re.sub(r"[\s.]", "", str(hsn or ""))
    if not h:
        return "No SAC code" if service else "No HSN code"
    if not h.isdigit() or len(h) not in (4, 6, 8):
        return f"{h} isn’t a code: it has 4, 6 or 8 digits"
    return None


def gstin_problem(gstin: Any) -> Optional[str]:
    """What is wrong with a GSTIN, or None. The last character is worked out from the other 14, so a wrong letter shows."""
    g = re.sub(r"[\s-]", "", str(gstin or "")).upper()
    if not g:
        return None
    if not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]", g) or g[:2] not in CODES:
        return "it has 15 characters, like 33ABCDE1234F1Z7"
    total = 0
    for n, ch in enumerate(g[:14]):
        v = _CHARS.index(ch) * (2 if n % 2 else 1)
        total += v // 36 + v % 36
    return None if _CHARS[(36 - total % 36) % 36] == g[14] else "one of its characters is wrong"


# ───────────── the checks (rows for Data check) ─────────────
def _opt(rates) -> List[Dict[str, str]]:
    every = [*rates, *(r for r in (5, 18, 0, 40) if r not in rates)]
    return [{"id": f"{r:g}", "label": "No GST (0%)" if r == 0 else f"{r:g}%"} for r in every]


async def _items(db):
    """Items that can be on a bill: in stock, or with a price. Odoo's own till items (Discount, Tips, Deposit) have neither."""
    return await db.inventory_items.find({"active": {"$ne": False}, "odoo.removed": {"$ne": True}, "$or": [{"quantity": {"$gt": 0}}, {"unit_price": {"$gt": 0}}]},
                                         {"name": 1, "sku_code": 1, "category": 1, "gst_percentage": 1, "hsn_code": 1, "is_service": 1}).sort("name", 1).to_list(None)


def _item_row(i: Dict[str, Any], detail: str, **more) -> Dict[str, Any]:
    return {"id": str(i["_id"]), "title": i.get("name") or "Item", "detail": detail, "link": f"/dashboard/inventory?item={i['_id']}", **more}


def _like(i: Dict[str, Any]) -> str:
    rates, what = rates_for(i)
    return f"{what[0].upper()}{what[1:]} usually have {' or '.join(f'{r:g}%' for r in rates)}" if what else "Look at the supplier’s bill"


async def item_rate(db) -> List[Dict[str, Any]]:
    return [_item_row(i, _like(i), options=_opt(rates_for(i)[0])) for i in await _items(db) if i.get("gst_percentage") is None]


async def item_rate_old(db) -> List[Dict[str, Any]]:
    out = []
    for i in await _items(db):
        why = odd_rate(i.get("gst_percentage")) if i.get("gst_percentage") is not None else None
        if why:
            out.append(_item_row(i, f"{why}. {_like(i)}", options=_opt(rates_for(i)[0])))
    return out


async def item_rate_code(db) -> List[Dict[str, Any]]:
    out = []
    for i in await _items(db):
        got = usual(i.get("hsn_code"))
        if got and i.get("gst_percentage") is not None and not odd_rate(i["gst_percentage"]) and not any(abs(_f(i["gst_percentage"]) - r) < 0.01 for r in got[0]):
            out.append(_item_row(i, f"{_f(i['gst_percentage']):g}% with HSN {i['hsn_code']}: {got[1]} usually have {' or '.join(f'{r:g}%' for r in got[0])}", options=_opt(got[0])))
    return out


async def item_hsn(db) -> List[Dict[str, Any]]:
    out = []
    for i in await _items(db):
        why = hsn_problem(i.get("hsn_code"), bool(i.get("is_service")))
        if why:
            s = suggest_hsn(i)
            what = (usual(s) or ((), ""))[1] if s else ""
            out.insert(sum(1 for r in out if not r.get("open_only")) if s else len(out), _item_row(i, why, **({"options": [{"id": s, "label": f"{s}, {what}" if what else s}]} if s else {"open_only": True})))
    return out


async def fix_rate(db, user, ids, body) -> int:
    n, want = 0, body.get("value")
    async for i in db.inventory_items.find({"_id": {"$in": ids}}):
        v = _f(want) if want not in (None, "") else rates_for(i)[0][0]
        n += (await db.inventory_items.update_one({"_id": i["_id"]}, {"$set": {"gst_percentage": v, "updated_at": now_iso()}})).modified_count
    return n


async def fix_hsn(db, user, ids, body) -> int:
    n, want = 0, re.sub(r"\D", "", str(body.get("value") or ""))
    async for i in db.inventory_items.find({"_id": {"$in": ids}}):
        v = want or suggest_hsn(i)
        if v and not hsn_problem(v):
            n += (await db.inventory_items.update_one({"_id": i["_id"]}, {"$set": {"hsn_code": v, "updated_at": now_iso()}})).modified_count
    return n


def _start() -> str:
    return fy_start(today_ist()).isoformat()


async def purchases(db) -> List[Dict[str, Any]]:
    """Orders entered here since 1 April with goods that have no rate: their GST isn't claimed anywhere."""
    out = []
    async for p in db.purchase_orders.find({"source": {"$ne": "odoo"}}):
        if not is_placed(p) or po_day(p) < _start():
            continue
        bare = [ln for ln in p.get("items") or [] if ln.get("gst_pct") is None and _f(ln.get("unit_price")) > 0]
        old = [ln for ln in p.get("items") or [] if ln.get("gst_pct") is not None and odd_rate(ln["gst_pct"]) and po_day(p) >= ENDED]
        if bare or old:
            value = sum(line_amounts(ln)["net"] for ln in bare or old)
            out.append({"id": str(p["_id"]), "title": f"{p.get('po_number')}, {p.get('supplier_name')}", "detail": (f"No GST rate on {bare[0].get('name')}" + (f" and {len(bare) - 1} more" if len(bare) > 1 else "") if bare else f"{old[0].get('name')}: {odd_rate(old[0]['gst_pct'])}") + f", {_inr(value)}", "link": f"/dashboard/purchase-inbound?tab=orders&po={p['_id']}"})
    return out


def _inr(v: float) -> str:
    from money import money
    return money(round(v))


async def bills(db) -> List[Dict[str, Any]]:
    """Bills since 1 April: a line without GST, a rate that has ended, or CGST and SGST where IGST belongs (and the other way round)."""
    home = await db.company_profiles.find_one({"is_active": True}) or await db.company_profiles.find_one({}) or {}
    out = []

    def judge(day, lines, igst, tax, customer, say, id_, link, ref):
        why = []
        bare = [ln for ln in lines if _f(ln[1]) <= 0 and _f(ln[2]) > 0]
        old = [ln for ln in lines if day >= ENDED and ln[1] is not None and _f(ln[1]) > 0 and odd_rate(ln[1])]
        if bare:
            why.append(f"no GST on {bare[0][0]}" + (f" and {len(bare) - 1} more" if len(bare) > 1 else ""))
        if old:
            why.append(f"{old[0][0]}: {odd_rate(old[0][1])}")
        if tax > 0 and (customer.get("state") or customer.get("gstin")):
            other = is_inter_state(home.get("state") or "Tamil Nadu", home.get("gst_number"), customer.get("state"), customer.get("gstin"))
            if other != (igst > 0):
                why.append("the customer is in another state, so it should be IGST" if other else "the customer is in our state, so it should be CGST and SGST, not IGST")
        bad = gstin_problem(customer.get("gstin"))
        if bad:
            why.append(f"the customer’s GSTIN isn’t right: {bad}")
        if why:
            out.append({"id": id_, "title": f"{ref}, {customer.get('name') or 'Customer'}", "detail": (why[0][0].upper() + why[0][1:]) + "".join(f"; {x}" for x in why[1:]), "link": link})
    async for s in db.sales.find({"source": {"$ne": "odoo"}, "status": {"$nin": list(DEAD_SALE)}}):
        if sale_day(s) >= _start():
            judge(sale_day(s), [(ln.get("name"), ln.get("gst_percentage"), ln.get("line_total") or ln.get("unit_price")) for ln in s.get("lines") or []], _f(s.get("igst")), _f(s.get("gst_total")), s.get("customer") or {}, "sale", str(s["_id"]), f"/dashboard/sales?sale={s['_id']}", s.get("invoice_number") or "Sale")
    async for i in db.project_invoices.find({"invoice_number": {"$exists": True}, "status": {"$ne": "cancelled"}, "invoice_date": {"$gte": _start()}}):
        b = i.get("buyer") or i.get("customer") or {}
        judge(ist_day(i.get("invoice_date")), [(ln.get("description") or ln.get("name"), ln.get("gst_pct"), ln.get("taxable_value")) for ln in i.get("line_items") or []], _f(i.get("total_igst")), _f(i.get("total_igst")) + _f(i.get("total_cgst")) + _f(i.get("total_sgst")),
              {"name": b.get("name") or i.get("customer_name"), "state": b.get("state"), "gstin": b.get("gstin")}, "invoice", str(i["_id"]), f"/dashboard/projects/{i.get('project_id')}", i.get("invoice_number"))
    return out


async def gstins(db) -> List[Dict[str, Any]]:
    """GSTINs with a wrong character (company, customers, vendors), and suppliers we claim GST from without one."""
    out = []
    async for c in db.company_profiles.find({}, {"company_name": 1, "gst_number": 1}):
        why = gstin_problem(c.get("gst_number"))
        if why:
            out.append({"id": f"company:{c['_id']}", "title": c.get("company_name") or "Our company", "detail": f"Our own GSTIN isn’t right: {why}. It is on every invoice", "link": "/dashboard/company-profile"})
    async for c in db.customers.find({"gstin": {"$nin": [None, ""]}}, {"name": 1, "gstin": 1}):
        why = gstin_problem(c["gstin"])
        if why:
            out.append({"id": f"customer:{c['_id']}", "title": c.get("name") or "Customer", "detail": f"{c['gstin']}: {why}. They can’t claim the GST on our bills. Correct it on their next sale", "link": None})
    claimed: Dict[str, float] = {}
    async for p in db.purchase_orders.find({"source": {"$ne": "odoo"}, "gst_total": {"$gt": 0}}):
        if is_placed(p) and po_day(p) >= _start():
            k = str(p.get("vendor_id") or p.get("supplier_name") or "").lower()
            claimed[k] = claimed.get(k, 0.0) + _f(p.get("gst_total"))
    async for v in db.vendors.find({}, {"name": 1, "gstin": 1, "status": 1}):
        why = gstin_problem(v.get("gstin"))
        tax = claimed.get(str(v["_id"])) or claimed.get(str(v.get("name") or "").lower())
        if why:
            out.append({"id": f"vendor:{v['_id']}", "title": v.get("name") or "Supplier", "detail": f"{v['gstin']}: {why}", "link": f"/dashboard/vendors?vendor={v['_id']}"})
        elif not v.get("gstin") and tax:
            out.append({"id": f"vendor:{v['_id']}", "title": v.get("name") or "Supplier", "detail": f"No GSTIN, but {_inr(tax)} of GST on their bills is claimed this year", "link": f"/dashboard/vendors?vendor={v['_id']}"})
    return out


async def in_odoo(db) -> List[Dict[str, Any]]:
    """Bills in Odoo since 1 April with goods that carry no tax, although the other side has a GSTIN; and rates that have ended."""
    out = []
    async for b in db.odoo_bills.find({"state": "posted", "day": {"$gte": _start()}, "kind": {"$in": ["invoice", "bill"]}}):
        bare = [ln for ln in b.get("lines") or [] if _f(ln.get("gst_pct")) <= 0 and _f(ln.get("net")) > 0]
        old = [ln for ln in b.get("lines") or [] if _f(ln.get("gst_pct")) > 0 and odd_rate(ln["gst_pct"])]
        free = b.get("gst_treatment") in ("unregistered", "composition", "overseas", "special_economic_zone", "consumer") and b["kind"] == "bill"
        if old or bare and not free and (b["kind"] == "invoice" or b.get("gstin")):
            ln = (old or bare)[0]
            out.append({"id": f"odoo:{b['odoo']['id']}", "title": f"{b.get('number') or 'Bill'}, {b.get('partner')}", "detail": (f"{ln['name'][:60]}: {odd_rate(ln['gst_pct'])}" if old else f"No GST on {ln['name'][:60]}") + ". Correct it in Odoo", "link": f"/dashboard/odoo-match?tab={'sales' if b['kind'] == 'invoice' else 'purchases'}"})
    return out


async def count(db) -> int:
    """How many rows the GST checks list that nobody has marked as right."""
    import data_check
    seen, n = await data_check.hidden(db), 0
    for c in data_check.CHECKS:
        if c.group == "gst":
            n += sum(1 for r in await c.find(db) if str(r["id"]) not in seen[c.key])
    return n
