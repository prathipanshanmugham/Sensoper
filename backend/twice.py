"""The same purchase, payment or bill entered twice.

Before saving, each of these looks for one that is the same and refuses with what it found (code `looks_repeated`). The screens show
it and ask; when it really is another one they send the request again with `anyway`. A supplier's bill is the exception: one bill
number of one supplier is never entered twice.

`among` finds the ones that are in already, for Reports → Data check. A record saved with `anyway` carries `repeat_ok` and isn't
listed again.
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

import money
from buying import PO_FIELDS, SAME_WITHIN_DAYS, _same_amount, _same_vendor, is_placed, pair_duplicates, po_day, po_total
from dates import days_between, to_day, today_ist
from project_numbers import _f

NEAR = 3                # days between two equal payments that can still be one payment typed twice
SUPPLIER_NEAR = 30
LOOK_BACK = 400
DEAD_PO = ("rejected", "cancelled", "reversed")
_FILLER = {"the", "and", "for", "from", "paid", "payment", "amount", "charge", "charges", "balance", "advance", "received", "cash", "bank", "upi", "gpay", "bill", "purchase", "expense", "expenses", "site"}


class Repeated(HTTPException):
    def __init__(self, title: str, same: List[Dict[str, Any]], save: str = "It is another one, save", send: Optional[Dict[str, Any]] = None):
        self.body = {"title": title, "same": same[:5], "save": save, "send": send or {"anyway": True}}
        found = "; ".join(f"{s['title']}, {s['day']}" + (f", by {s['by']}" if s.get("by") else "") for s in same[:3])
        super().__init__(status_code=409, detail=f"{title} {found}. If this is really another one, send it again with {', '.join(f'{k}={str(v).lower()}' for k, v in self.body['send'].items())}.")


async def answer(request: Request, exc: Repeated) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": exc.detail, "code": "looks_repeated", **exc.body})


# ───────────── what makes two of them the same ─────────────
def ref_key(v: Any) -> str:
    """A UTR, UPI or cheque number as letters and digits, without the words around it ("UPI ref no. 4123 4567 8901"); "" for words
    like "paid by gpay", which aren't one."""
    s = re.sub(r"\b(utr|upi|ref|reference|no|number|txn|transaction|id|neft|rtgs|imps|cheque|check|chq|gpay|google|phonepe|paytm|pay|paid|by|bank|transfer)\b", " ", str(v or "").lower())
    s = re.sub(r"[^a-z0-9]", "", s)
    return s if sum(c.isdigit() for c in s) >= 5 else ""


def bill_key(v: Any) -> str:
    """A bill number however it was typed: INV-26-27/0034, INV 26-27/34 and inv26-27/034 are one."""
    parts = re.findall(r"[a-z]+|\d+", str(v or "").lower())
    return "-".join(p.lstrip("0") or "0" if p.isdigit() else p for p in parts)


def words(v: Any) -> set:
    return {x for x in re.findall(r"[a-z]{3,}", str(v or "").lower())} - _FILLER


def same_name(a: Any, b: Any) -> bool:
    x, y = money.customer_key(a), money.customer_key(b)
    if "customer" in (x, y):
        return False
    return x == y or (min(len(x), len(y)) >= 5 and (x.startswith(y) or y.startswith(x)))


def _equal(a: Any, b: Any) -> bool:
    return abs(_f(a) - _f(b)) < 0.5


def _same_reference(a: Any, b: Any, amounts_equal: bool) -> bool:
    x, y = ref_key(a), ref_key(b)
    return bool(x) and x == y and (len(x) >= 10 or amounts_equal)          # a cheque number alone isn't unique, a UTR is


def _same_receipt(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    eq = _equal(a["amount"], b["amount"])
    return _same_reference(a.get("reference"), b.get("reference"), eq) or (eq and abs(days_between(a["day"], b["day"])) <= NEAR and same_name(a["what"], b["what"]))


def _same_spending(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    if a["kind"] != b["kind"] or not _equal(a["amount"], b["amount"]) or a.get("fixed") and b.get("fixed") and a["fixed"] != b["fixed"]:          # two months of one rent
        return False
    gap = abs(days_between(a["day"], b["day"]))
    if a["kind"] == "vendor_payment":
        return gap <= SUPPLIER_NEAR and (same_name(a.get("ref") or a["what"], b.get("ref") or b["what"]))
    mine, theirs = words(a["what"]), words(b["what"])
    return gap <= NEAR and (bool(mine & theirs) or (gap == 0 and not (mine and theirs)))


def _money_row(r: Dict[str, Any], verb: str) -> Dict[str, Any]:
    return {"title": f"{money.money(r['amount'])} {verb} {r['what']}" + (f" ({r['ref']})" if r.get("ref") else "") + f", {money.MODE_LABEL.get(r['mode'], '').lower()}", "day": r["day"], "by": r.get("by") or "", "link": r.get("link")}


# ───────────── before saving ─────────────
async def receipt(db, amount: Any, day: Any, who: Any, reference: Any = "", anyway: bool = False) -> None:
    """Money received: the same bank reference, or the same customer and amount within three days."""
    if anyway or _f(amount) <= 0:
        return
    new = {"amount": _f(amount), "day": str(day or today_ist().isoformat())[:10], "what": who, "reference": reference}
    if not to_day(new["day"]):
        return
    same = [r for r in await money.receipts(db, {}, (today_ist() - timedelta(days=LOOK_BACK)).isoformat(), None) if r["kind"] not in ("online", "loan", "capital") and _same_receipt(new, r)]
    if same:
        raise Repeated("This payment looks like one that is entered already.", [_money_row(r, "from") for r in reversed(same)])


async def spending(db, entry: Dict[str, Any], anyway: bool = False, skip: Optional[str] = None) -> None:
    """Money paid out: the same supplier and amount within a month, or the same kind of cost, amount and words within three days."""
    kind = entry.get("entry_type")
    if anyway or kind not in money.OUT_ENTRIES or _f(entry.get("amount")) <= 0 or not to_day(entry.get("entry_date")):
        return
    d = to_day(entry["entry_date"])
    new = {"kind": kind, "amount": _f(entry["amount"]), "day": d.isoformat(), "what": entry.get("description") or money.OUT_ENTRIES[kind], "ref": entry.get("vendor_name"), "fixed": f"{entry['fixed_cost_id']} {entry.get('fixed_for')}" if entry.get("fixed_cost_id") else None}
    rows = await money.outflows(db, {}, (d - timedelta(days=SUPPLIER_NEAR)).isoformat(), (d + timedelta(days=SUPPLIER_NEAR)).isoformat())
    same = [r for r in rows if r["id"] != skip and _same_spending(new, r)]
    if same:
        raise Repeated("This looks like a payment that is entered already.", [_money_row(r, "for") for r in reversed(same)])


async def subcontractor(db, partner_id: str, amount: Any, day: Any, reference: Any = "", anyway: bool = False) -> None:
    """A subcontractor's payment: the same bank reference, or the same amount within three days."""
    if anyway or _f(amount) <= 0:
        return
    day = str(day or today_ist().isoformat())[:10]
    same = [p for p in await db.partner_payments.find({"partner_id": partner_id, "voided": {"$ne": True}}).to_list(None)
            if _same_reference(reference, p.get("reference"), _equal(amount, p.get("amount"))) or (_equal(amount, p.get("amount")) and to_day(day) and abs(days_between(day, p.get("date"))) <= NEAR)]
    if same:
        raise Repeated("This looks like a payment that is entered already.", [{"title": f"{money.money(_f(p.get('amount')))} by {money.MODE_LABEL.get(money.mode_of(p.get('mode')), 'bank').lower()}", "day": str(p.get("date"))[:10],
                                                                              "by": p.get("recorded_by") or "", "link": None} for p in same])


async def purchase(db, order: Dict[str, Any], anyway: bool = False, same_as: Optional[str] = None, skip: Optional[str] = None) -> None:
    """A purchase order: the same supplier and amount within 45 days, here or in Odoo; or a supplier's bill that is on another order."""
    pos = [p for p in await db.purchase_orders.find({}, {**PO_FIELDS, "bill_number": 1}).to_list(None) if str(p["_id"]) != (skip or "") and p.get("status") not in DEAD_PO]
    await supplier_bill(db, order, pos=pos)
    if anyway or same_as:
        return
    total, day = po_total(order), po_day(order) or today_ist().isoformat()
    if total <= 0:
        return
    paired = pair_duplicates(pos)          # {Odoo order: ours}, so an Odoo order that already has its twin isn't offered again
    same, odoo = [], None
    for p in pos:
        from_odoo = p.get("source") == "odoo"
        if from_odoo and (str(p["_id"]) in paired or not is_placed(p)) or abs(days_between(day, po_day(p))) > SAME_WITHIN_DAYS or not _same_vendor(order, p) or not _same_amount(order, p, True):
            continue
        odoo = odoo or (p if from_odoo else None)
        same.append({"title": f"{p.get('po_number')} from {p.get('supplier_name')}, {money.money(po_total(p))}" + (" in Odoo" if from_odoo else ""), "day": po_day(p), "by": p.get("created_by_name") or "", "link": f"/dashboard/purchase-inbound?tab=orders&po={p['_id']}"})
    if odoo and len(same) == 1:
        raise Repeated("Odoo has this purchase already.", same, "Save it here too, count it once", {"same_as": str(odoo["_id"])})
    if same:
        raise Repeated("This looks like a purchase that is entered already.", same)


async def supplier_bill(db, order: Dict[str, Any], skip: Optional[str] = None, pos: Optional[List[Dict[str, Any]]] = None) -> None:
    """One supplier's bill number on two orders: never."""
    key = bill_key(order.get("bill_number"))
    if not key:
        return
    if pos is None:
        pos = await db.purchase_orders.find({"bill_number": {"$nin": [None, ""]}, "status": {"$nin": list(DEAD_PO)}}, {**PO_FIELDS, "bill_number": 1}).to_list(None)
    for p in pos:
        if str(p["_id"]) != (skip or "") and p.get("source") != "odoo" and bill_key(p.get("bill_number")) == key and _same_vendor(order, p):
            raise HTTPException(status_code=409, detail=f"Bill {order['bill_number']} from {p.get('supplier_name')} is already on {p.get('po_number')} ({po_day(p)}). One bill is entered once")


def _nobody(c: Dict[str, Any]) -> bool:
    """A counter customer without a name: two of them can buy the same thing on the same day."""
    return not money.phone_key(c.get("phone")) and money.customer_key(c.get("name")) in ("customer", "cash", "cashcustomer", "walkin", "walkincustomer", "counter", "retail")


def _same_customer(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    x, y = money.phone_key(a.get("phone")), money.phone_key(b.get("phone"))
    g, h = str(a.get("gstin") or "").upper(), str(b.get("gstin") or "").upper()
    return bool(x and x == y) or bool(g and g == h) or (not (x and y) and same_name(a.get("name"), b.get("name")))          # two people can have one name, not one phone


async def sale(db, customer: Dict[str, Any], total: Any, anyway: bool = False) -> None:
    """A direct sale: the same customer and bill total within three days here, or confirmed in Odoo within 45 days."""
    if anyway or _f(total) <= 0 or _nobody(customer):
        return
    today, same = today_ist(), []
    async for s in db.sales.find({"status": {"$nin": ["cancelled", "returned"]}, "sale_date": {"$gte": (today - timedelta(days=SAME_WITHIN_DAYS)).isoformat()}}, {"customer": 1, "grand_total": 1, "sale_date": 1, "source": 1, "invoice_number": 1, "sold_by_name": 1}):
        odoo = s.get("source") == "odoo"
        if abs(_f(s.get("grand_total")) - _f(total)) <= (2 if odoo else 0.5) and days_between(s.get("sale_date"), today) <= (SAME_WITHIN_DAYS if odoo else NEAR) and _same_customer(customer, s.get("customer") or {}):
            same.append({"title": f"{s.get('invoice_number')}, {(s.get('customer') or {}).get('name')}, {money.money(_f(s.get('grand_total')))}" + (" in Odoo" if odoo else ""), "day": str(s.get("sale_date"))[:10], "by": "" if odoo else s.get("sold_by_name") or "", "link": f"/dashboard/sales?sale={s['_id']}"})
    if same:
        raise Repeated("This customer was billed the same amount already.", same)


async def due(db, name: Any, phone: Any, total: Any, bill: Any = "", anyway: bool = False) -> None:
    """A due typed by hand: the same bill number, or the same customer owing the same amount."""
    if anyway:
        return
    who, key = {"name": name, "phone": phone}, bill_key(bill)
    same = [{"title": f"{d['customer']} owes {money.money(d['balance'])}" + (f" of {money.money(d['total'])}" if d["paid"] else "") + (f" on {d['ref']}" if d.get("ref") else ""), "day": d["billed_on"], "by": "", "link": d["link"]}
            for d in await money.dues(db, {}) if d.get("payer") != "subsidy" and _same_customer(who, {"name": d["customer"], "phone": d["phone"]}) and (_equal(d["total"], total) or _equal(d["balance"], total) or key and key == bill_key(d.get("ref")))]
    if same:
        raise Repeated("This is owed already.", same)


async def emi(db, loan_id: str, day: str, anyway: bool = False) -> None:
    """Two EMIs in one month."""
    if anyway:
        return
    same = [p async for p in db.loan_payments.find({"loan_id": loan_id, "kind": "emi", "date": {"$regex": f"^{str(day)[:7]}"}})]
    if same:
        raise Repeated("This month's EMI is entered already.", [{"title": f"EMI of {money.money(_f(p.get('amount')))}", "day": str(p.get("date"))[:10], "by": p.get("by") or "", "link": f"/dashboard/loans?loan={loan_id}"} for p in same])


# ───────────── the ones that are in already ─────────────
def _earlier(rows: List[Dict[str, Any]], alike) -> List[tuple]:
    """(first, second) for every row that repeats an earlier one; a row is used once."""
    out, used = [], set()
    for i, b in enumerate(rows):
        if b.get("repeat_ok"):
            continue
        for j in range(i - 1, -1, -1):
            if j not in used and alike(rows[j], b):
                out.append((rows[j], b))
                used.add(i)
                break
    return out


async def bills_among(db) -> List[Dict[str, Any]]:
    """Sales and purchase orders made here that look like one entered twice: the same customer or supplier and amount within three
    days, or one supplier's bill number on two orders."""
    sales = await db.sales.find({"source": {"$ne": "odoo"}, "status": {"$nin": ["cancelled", "returned"]}}, {"customer": 1, "grand_total": 1, "sale_date": 1, "invoice_number": 1, "created_at": 1, "repeat_ok": 1}).sort("created_at", 1).to_list(None)
    pos = await db.purchase_orders.find({"source": {"$ne": "odoo"}, "status": {"$nin": list(DEAD_PO)}}, {**PO_FIELDS, "bill_number": 1, "repeat_ok": 1}).sort("created_at", 1).to_list(None)
    same_sale = lambda a, b: _equal(a.get("grand_total"), b.get("grand_total")) and _f(b.get("grand_total")) > 0 and not _nobody(b.get("customer") or {}) and _same_customer(a.get("customer") or {}, b.get("customer") or {}) \
        and abs(days_between(a.get("sale_date"), b.get("sale_date"))) <= NEAR
    same_po = lambda a, b: _same_vendor(a, b) and ((bill_key(a.get("bill_number")) and bill_key(a.get("bill_number")) == bill_key(b.get("bill_number")))
                                                   or (po_total(b) > 0 and _same_amount(a, b, True) and abs(days_between(po_day(a), po_day(b))) <= NEAR))
    return [{"kind": "sale", "first": a, "second": b} for a, b in _earlier(sales, same_sale)] + [{"kind": "purchase", "first": a, "second": b} for a, b in _earlier(pos, same_po)]


async def among(db) -> List[Dict[str, Any]]:
    """Payments that look like one entered twice: [{kind, first, second}], the later one second."""
    since = (today_ist() - timedelta(days=LOOK_BACK)).isoformat()
    out = []
    for rows, alike, group in ((await money.receipts(db, {}, since, None), _same_receipt, "in"), (await money.outflows(db, {}, since, None), _same_spending, "out")):
        rows = [r for r in rows if r["kind"] in (("sale", "project", "credit", "amc", "other_in") if group == "in" else money.OUT_ENTRIES)]
        rows.sort(key=lambda r: (r["at"] or r["day"], r["id"]))
        out += [{"kind": group, "first": a, "second": b} for a, b in _earlier(rows, alike)]
    return out
