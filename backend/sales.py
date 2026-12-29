"""Direct Sales module — counter/B2B/online sales of individual inventory items.

Ships with:
  - Sale + line-item Pydantic models
  - Atomic stock decrement using `$inc` (rejects negative stock unless override)
  - Inventory movement writer (`inventory_movements` collection, shared with
    PurchaseInbound / DeliveryOutbound)
  - Cost-snapshot per line so historical margin never shifts
  - Sales-return that restores stock and reverses movements
  - Payment recording (multi-installment)
  - Slab-aware GST split (CGST/SGST vs IGST) based on customer_state vs company_state
"""
from __future__ import annotations
import math
import re
import secrets
from typing import List, Optional, Dict, Any
from datetime import date, datetime, timezone, timedelta
from pydantic import BaseModel
from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from locations import location_scope_filter, location_allowed
from gst_state import clean_gstin, is_inter_state
import serials
import stock
import twice
from dates import add_months, today_ist
from guard import not_twice

MAX_QTY = 1_000_000          # per line — more than this is a typing slip, not a sale
MAX_PRICE = 1_000_000_000    # ₹100 crore a unit


def _ist_now() -> datetime:
    """India time (sale dates, invoice financial year): a sale at 00:30 IST belongs to that day, not the UTC day before."""
    return datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)


# ═══════════ Models ═══════════

class SaleLine(BaseModel):
    inventory_item_id: Optional[str] = None
    name: str
    sku_code: Optional[str] = None
    category: Optional[str] = None
    hsn_code: Optional[str] = None
    quantity: float
    unit: Optional[str] = "no"
    unit_price: float
    cost_price: Optional[float] = 0     # snapshot at sale time
    discount_pct: Optional[float] = 0
    discount_amount: Optional[float] = 0
    gst_percentage: Optional[float] = 18
    gst_amount: Optional[float] = 0
    line_total: Optional[float] = 0
    margin_amount: Optional[float] = 0
    margin_pct: Optional[float] = 0
    serial_numbers: Optional[List[str]] = []


class SaleCustomer(BaseModel):
    name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    state: Optional[str] = None
    gstin: Optional[str] = None
    is_registered: Optional[bool] = False
    existing_customer_id: Optional[str] = None


class SalePayment(BaseModel):
    date: Optional[str] = None
    mode: str  # cash|upi|card|bank|cheque
    amount: float
    reference: Optional[str] = None
    paid_on: Optional[str] = None   # the day it was paid; today when left out


class SaleCreate(BaseModel):
    sale_type: str = "counter"   # counter|b2b|online|service|amc
    customer: SaleCustomer
    linked_project_id: Optional[str] = None
    lead_source: Optional[str] = None   # matches marketing channel enum for CAC
    lines: List[SaleLine]
    discount_amount: Optional[float] = 0
    round_off: Optional[float] = 0
    payments: Optional[List[SalePayment]] = []
    delivery_mode: Optional[str] = "carried"   # carried|delivered
    warranty_months: Optional[int] = 0
    notes: Optional[str] = None
    override_negative_stock: Optional[bool] = False
    lead_source_campaign: Optional[str] = None
    location_id: Optional[str] = None
    material_quote_id: Optional[str] = None   # the sale is made from this material quotation (it becomes Sold)
    anyway: bool = False                      # the same customer was billed the same amount, and this is another sale (twice.py)


class SaleUpdate(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None
    delivery_mode: Optional[str] = None
    warranty_months: Optional[int] = None
    linked_project_id: Optional[str] = None


class SaleFullEdit(BaseModel):
    """Full line-item edit — only the quantity/price DELTA vs the stored lines is applied to stock."""
    lines: List[SaleLine] = None
    customer: Optional[SaleCustomer] = None
    discount_amount: Optional[float] = None
    round_off: Optional[float] = None
    override_negative_stock: Optional[bool] = False
    admin_reason: Optional[str] = None


class SalePaymentAdd(BaseModel):
    mode: str
    amount: float                   # checked by _check_payment (above 0, not more than due)
    reference: Optional[str] = None
    notes: str = ""
    paid_on: Optional[str] = None
    anyway: bool = False


class SaleReturn(BaseModel):
    reason: str
    lines: Optional[List[Dict[str, Any]]] = None  # some of the goods: [{line_index, quantity}]; left out = everything
    refund_amount: Optional[float] = None         # money given back; left out = whatever was paid beyond the new total
    refund_mode: Optional[str] = "cash"


# ═══════════ Utilities ═══════════

def _round(v):
    try: return round(float(v or 0), 2)
    except Exception: return 0


async def _with_costs(db, lines: List[dict]) -> List[dict]:
    """Copy the stock item's cost onto lines that don't carry one, before margins are worked out
    (otherwise a missing cost reads as a 100% margin)."""
    for ln in lines:
        if not float(ln.get("cost_price") or 0) and ln.get("inventory_item_id") and ObjectId.is_valid(str(ln.get("inventory_item_id"))):
            it = await db.inventory_items.find_one({"_id": ObjectId(str(ln["inventory_item_id"]))}, {"unit_price": 1})
            if it and float(it.get("unit_price") or 0) > 0:
                ln["cost_price"] = float(it["unit_price"])
    return lines


async def backfill_missing_costs(db) -> int:
    """One-time repair: sales saved before costs were copied in show a 100% margin. Fill the cost from the
    linked stock item (its current cost) and work the margin out again. Only lines with no cost are touched."""
    fixed = 0
    async for sale in db.sales.find({"lines": {"$elemMatch": {"inventory_item_id": {"$nin": [None, ""]}, "$or": [{"cost_price": 0}, {"cost_price": None}, {"cost_price": {"$exists": False}}]}}}):
        lines = [dict(l) for l in sale.get("lines") or []]
        before = [float(l.get("cost_price") or 0) for l in lines]
        await _with_costs(db, lines)
        if [float(l.get("cost_price") or 0) for l in lines] == before:
            continue
        lines = [_compute_line({**l, "cost_filled_later": True} if float(l.get("cost_price") or 0) != b else l) for l, b in zip(lines, before)]
        await db.sales.update_one({"_id": sale["_id"]}, {"$set": {"lines": lines}})
        fixed += 1
    return fixed


def _gst_pct(line: dict) -> float:
    """The line's GST %. 0 is a real rate (exempt / nil-rated goods) — only a missing rate means the usual 18%."""
    v = line.get("gst_percentage")
    return 18.0 if v in (None, "") else float(v)


def _compute_line(line: dict) -> dict:
    qty = float(line.get("quantity") or 0)
    price = float(line.get("unit_price") or 0)
    disc_pct = float(line.get("discount_pct") or 0)
    disc_amt = float(line.get("discount_amount") or 0)
    bill_disc = float(line.get("bill_discount") or 0)   # this line's share of a discount on the whole bill
    gross = qty * price
    disc = disc_amt if disc_amt > 0 else gross * disc_pct / 100
    taxable = gross - disc - bill_disc
    gst_pct = _gst_pct(line)
    gst_amt = taxable * gst_pct / 100
    line_total = taxable + gst_amt
    cost = float(line.get("cost_price") or 0) * qty
    margin_amt = taxable - cost if cost > 0 else 0      # no cost on record → no profit claimed (it used to read as 100%)
    margin_pct = (margin_amt / taxable * 100) if taxable > 0 else 0
    line.update({
        "cost_known": cost > 0,
        "discount_amount": _round(disc),
        "gst_amount": _round(gst_amt),
        "line_total": _round(line_total),
        "margin_amount": _round(margin_amt),
        "margin_pct": _round(margin_pct),
    })
    if bill_disc or "bill_discount" in line:
        line["bill_discount"] = _round(bill_disc)
    return line


def _finite(v) -> bool:
    try:
        return math.isfinite(float(v or 0))
    except (TypeError, ValueError):
        return False


def _check_lines(lines: List[dict]) -> None:
    """Refuse lines that would put stock or the bill wrong: no items, zero/negative quantities, negative prices,
    discounts beyond the line's value, GST outside 0–100 %, or numbers too large to be real."""
    if not lines:
        raise HTTPException(400, "Add at least one item to the sale")
    for ln in lines:
        name = ln.get("name") or "an item"
        if not all(_finite(ln.get(k)) for k in ("quantity", "unit_price", "discount_pct", "discount_amount", "gst_percentage", "cost_price")):
            raise HTTPException(400, f"{name}: enter the quantity, price, discount and GST as plain numbers")
        qty, price = float(ln.get("quantity") or 0), float(ln.get("unit_price") or 0)
        if qty <= 0:
            raise HTTPException(400, f"{name}: the quantity must be more than 0")
        if qty > MAX_QTY or price > MAX_PRICE:
            raise HTTPException(400, f"{name}: that quantity or price is too large. Check for a typing slip")
        if price < 0 or float(ln.get("cost_price") or 0) < 0:
            raise HTTPException(400, f"{name}: the price can't be negative")
        pct = float(ln.get("discount_pct") or 0)
        if not 0 <= pct <= 100:
            raise HTTPException(400, f"{name}: the discount must be between 0 and 100%")
        d_amt = float(ln.get("discount_amount") or 0)
        if d_amt < 0 or d_amt > qty * price + 0.005:
            raise HTTPException(400, f"{name}: the discount can't be more than the line's value")
        if not 0 <= _gst_pct(ln) <= 100:
            raise HTTPException(400, f"{name}: GST must be between 0 and 100%")


def _price_lines(lines: List[dict], header_discount: float = 0.0) -> List[dict]:
    """Work every line out, spreading a discount on the whole bill over the lines by value, so GST is charged on
    the discounted price (a bill discount lowers the taxable value — GST on the undiscounted price over-charges)."""
    hd = float(header_discount or 0)
    if not _finite(hd) or hd < 0:
        raise HTTPException(400, "The bill discount can't be negative")
    base = []
    for ln in lines:
        ln.pop("bill_discount", None)
        _compute_line(ln)
        base.append(max(float(ln["quantity"]) * float(ln["unit_price"]) - float(ln.get("discount_amount") or 0), 0.0))
    total = sum(base)
    if hd > total + 0.005:
        raise HTTPException(400, f"The bill discount (₹{hd:,.2f}) is more than the items' value (₹{total:,.2f})")
    if hd > 0 and total > 0:
        shares = [round(hd * b / total, 2) for b in base]
        big = max(range(len(base)), key=lambda i: base[i])
        shares[big] = round(shares[big] + round(hd - sum(shares), 2), 2)   # paise left over go on the biggest line
        for ln, s in zip(lines, shares):
            ln["bill_discount"] = s
            _compute_line(ln)
    return lines


def _sale_totals(lines: List[dict], round_off: float, customer_state: Optional[str], company_state: Optional[str],
                customer_gstin: Optional[str] = None, company_gstin: Optional[str] = None) -> Dict[str, float]:
    if not _finite(round_off):
        raise HTTPException(400, "The round-off must be a plain number")
    subtotal = sum(float(l["quantity"]) * float(l["unit_price"]) for l in lines)
    line_disc = sum(float(l.get("discount_amount") or 0) for l in lines)
    bill_disc = sum(float(l.get("bill_discount") or 0) for l in lines)
    taxable = subtotal - line_disc - bill_disc
    cgst, sgst, igst = _split_gst(lines, customer_state, company_state, customer_gstin, company_gstin)
    gst_total = _round(cgst + sgst + igst)
    grand = _round(_round(taxable) + gst_total + float(round_off or 0))
    if grand < 0:
        raise HTTPException(400, "The bill total can't be below zero. Check the discount and round-off")
    return {"subtotal": _round(subtotal), "line_discount": _round(line_disc), "header_discount": _round(bill_disc),
            "total_discount": _round(line_disc + bill_disc), "taxable_value": _round(taxable),
            "cgst": cgst, "sgst": sgst, "igst": igst, "gst_total": gst_total, "grand_total": grand}


async def _generate_invoice_number(db, location_id: Optional[str] = None) -> str:
    """Location-scoped invoice numbering (Iter 43 Change 3a) — SOC-{branchCode}/FY/NNNN when the
    sale is tied to a location with a code, else the original global SOC/FY/NNNN series."""
    now = _ist_now()   # the financial year turns at midnight IST on 1 April
    start = now.year if now.month >= 4 else now.year - 1
    fy = f"{start % 100:02d}-{(start + 1) % 100:02d}"
    prefix = "SOC"   # Sensoper Ops Counter
    if location_id and ObjectId.is_valid(str(location_id)):
        loc = await db.locations.find_one({"_id": ObjectId(location_id)})
        if loc and loc.get("code"):
            prefix = f"SOC-{loc['code']}"
    # A counter, not "how many sales exist + 1": after a sale is hard-deleted the count drops and the next sale
    # would reuse the newest invoice number. The counter starts from the existing count the first time.
    key = f"sale_invoice:{prefix}/{fy}"
    if not await db.counters.find_one({"_id": key}):
        n = await db.sales.count_documents({"invoice_number": {"$regex": f"^{re.escape(prefix)}/{re.escape(fy)}/"}})
        try:
            await db.counters.insert_one({"_id": key, "seq": n})
        except DuplicateKeyError:
            pass
    doc = await db.counters.find_one_and_update({"_id": key}, {"$inc": {"seq": 1}}, return_document=ReturnDocument.AFTER)
    return f"{prefix}/{fy}/{int(doc['seq']):04d}"


async def apply_sale_cancellation(db, sale_id: str, actor_name: str = "admin", actor: Optional[dict] = None) -> bool:
    """A sale entered by mistake: its stock comes back, its due closes, its payments stop counting, and the quotation it was made
    from can be billed again. Used by the direct DELETE and when a cancel request is approved. False when it was already
    cancelled or returned (two approvals at once put the stock back once)."""
    now = datetime.now(timezone.utc).isoformat()
    actor = actor or {"id": None, "name": actor_name}
    sale = await db.sales.find_one_and_update({"_id": ObjectId(sale_id), "status": {"$nin": ["returned", "cancelled"]}},
                                              {"$set": {"status": "cancelled", "cancelled_at": now, "cancelled_by": actor.get("name") or actor_name, "updated_at": now}})
    if not sale:
        return False
    await _restore_stock(db, sale.get("lines", []), sale_id, actor)
    await db.customer_credits.update_one({"reference_type": "sale", "reference_id": sale_id}, {"$set": {"balance": 0, "status": "cancelled"}})
    if sale.get("material_quote_id"):
        from material_quotes import reopen_sold   # imported here: material_quotes imports this module
        await reopen_sold(db, sale["material_quote_id"], sale_id, sale.get("invoice_number") or "", actor)
    return True


def paid_on_sale(payments: List[dict], refunds: List[dict]) -> float:
    return _round(sum(float(p.get("amount") or 0) for p in payments or [] if not p.get("voided")) - sum(float(r.get("amount") or 0) for r in refunds or []))


async def settle_sale(db, sale: dict, payments: Optional[List[dict]] = None, refunds: Optional[List[dict]] = None, extra: Optional[dict] = None, push: Optional[dict] = None) -> dict:
    """What is paid and still due on a sale, from its own payments and refunds, with its customer due kept the same. The only
    place that writes them. Refuses when someone else changed the sale since it was read."""
    payments = payments if payments is not None else sale.get("payments") or []
    refunds = refunds if refunds is not None else sale.get("refunds") or []
    doc = {**sale, **(extra or {})}
    grand, paid = _round(doc.get("grand_total")), paid_on_sale(payments, refunds)
    balance = _round(max(grand - paid, 0))
    status = "paid" if paid >= grand - 1 else "partial" if paid > 0 else "credit"
    now = datetime.now(timezone.utc).isoformat()
    upd: Dict[str, Any] = {"$set": {**(extra or {}), "payments": payments, "refunds": refunds, "amount_paid": paid, "balance_due": balance, "payment_status": status, "updated_at": now}}
    if push:
        upd["$push"] = push
    r = await db.sales.update_one({"_id": sale["_id"], "amount_paid": sale.get("amount_paid"), "updated_at": sale.get("updated_at"), "status": sale.get("status")}, upd)
    if r.matched_count == 0:
        raise HTTPException(409, "This sale was just updated by someone else. Reload it and try again")
    sid = str(sale["_id"])
    due = {"total_amount": grand, "paid_amount": paid, "amount_paid": paid, "balance": balance, "status": "open" if balance >= 1 else "closed"}
    if doc.get("status") not in ("returned", "cancelled"):
        found = await db.customer_credits.update_one({"reference_type": "sale", "reference_id": sid}, {"$set": due})
        if found.matched_count == 0 and balance >= 1:       # paid in full when billed, and something is due now
            await db.customer_credits.insert_one(_credit_for(doc, sid, due, now))
    return {"balance_due": balance, "payment_status": status, "amount_paid": paid}


def _credit_for(sale: dict, sale_id: str, due: dict, now: str) -> dict:
    c = sale.get("customer") or {}
    return {"customer_name": c.get("name"), "customer_phone": c.get("phone"), "unified_customer_id": c.get("unified_customer_id"), "reference_type": "sale", "reference_id": sale_id,
            "invoice_number": sale.get("invoice_number"), "bill_date": sale.get("sale_date"), "location_id": sale.get("location_id"), "created_at": now, **due}


async def record_sale_payment(db, sale: dict, payment: dict) -> dict:
    """One payment against a direct sale. The sale and its customer due move together — the Sales page and Accounts both take
    payments, and each must see the other's. Refuses a payment on a cancelled or returned sale and more than is still due."""
    from money import clean_day, clean_mode
    if sale.get("status") in ("returned", "cancelled"):
        raise HTTPException(400, f"This sale is {sale['status']}. No payment is due on it")
    amount = _check_payment(payment.get("amount"))
    mode, day = clean_mode(payment.get("mode")), clean_day(payment.get("paid_on"), "The payment date")
    due = _round(float(sale.get("grand_total") or 0) - float(sale.get("amount_paid") or 0))
    if amount > due + 1:
        raise HTTPException(400, f"₹{amount:,.2f} is more than the ₹{max(due, 0):,.2f} still due on this sale")
    pid = secrets.token_hex(4)
    new_p = {"id": pid, "mode": mode, "amount": _round(amount), "reference": payment.get("reference"), "notes": str(payment.get("notes") or "").strip()[:500], "paid_on": day, "date": day,
             "recorded_at": datetime.now(timezone.utc).isoformat(), "received_by": payment.get("received_by"), "received_by_name": payment.get("received_by_name"),
             **{k: payment[k] for k in ("repeat_ok", "odoo_payment") if payment.get(k)}}
    async with not_twice(db, f"pay:sale:{sale['_id']}:{new_p['amount']}:{mode}:{day}", "This payment", again=bool(payment.get("repeat_ok"))):
        out = await settle_sale(db, sale, [*(sale.get("payments") or []), new_p])
    return {**out, "id": str(sale["_id"]), "payment_id": pid}


async def _decrement_stock(db, sale_lines, sale_id, override, user):
    """Take the sale's goods out of stock, refusing to go below zero unless an override was given. All-or-nothing."""
    need, items = await stock.needed(db, sale_lines, override)
    await stock.take(db, need, override, items)
    for line in sale_lines:
        if line.get("inventory_item_id") and not line.get("cost_price"):     # the cost on the day it was sold
            line["cost_price"] = items[str(line["inventory_item_id"])].get("unit_price", 0)
    await stock.log(db, [{"item": ln.get("inventory_item_id"), "qty": -float(ln.get("quantity") or 0), "kind": "sale_out", "ref_type": "sale", "ref_id": sale_id,
                          "note": f"Sale line: {ln.get('name')}"} for ln in sale_lines], user)


async def _restore_stock(db, sale_lines, sale_id, user):
    rows = [{"item": ln.get("inventory_item_id"), "qty": float(ln.get("quantity") or 0), "kind": "sale_return", "ref_type": "sale_return", "ref_id": sale_id,
             "note": f"Return line: {ln.get('name')}"} for ln in sale_lines if ln.get("inventory_item_id")]
    for r in rows:
        await stock.put(db, {r["item"]: r["qty"]})
    await stock.log(db, rows, user)
    await serials.sale_undone(db, user or {}, sale_id)


def _split_gst(taxable_lines, customer_state, company_state, customer_gstin=None, company_gstin=None):
    """Compute CGST/SGST or IGST based on inter-state vs intra-state supply."""
    inter_state = is_inter_state(company_state, company_gstin, customer_state, customer_gstin)
    total = _round(sum(float(l.get("gst_amount") or 0) for l in taxable_lines))
    if inter_state:
        return 0, 0, total
    cgst = _round(total / 2)
    return cgst, _round(total - cgst), 0   # SGST takes the odd paisa, so CGST + SGST is exactly the GST charged


async def find_customer(db, phone: Any, fields: Optional[dict] = None) -> Optional[dict]:
    """The customer with this phone, however it was typed (+91 98765 43210, 98765-43210 …)."""
    from money import phone_key
    key = phone_key(phone)
    if not key:
        return await db.customers.find_one({"phone": phone}, fields) if phone else None
    return await db.customers.find_one({"$or": [{"phone": phone}, {"phone": {"$regex": r"\D*".join(key) + r"\D*$"}}]}, fields)


def _split_return(lines: List[dict], wanted: Optional[List[Dict[str, Any]]]):
    """(lines that came back, lines the customer keeps). Nothing chosen = everything came back. A line's discounts are shared
    between the two parts by quantity."""
    if not wanted:
        return [dict(ln) for ln in lines], []
    qty: Dict[int, float] = {}
    for w in wanted:
        i, q = w.get("line_index"), w.get("quantity")
        if not isinstance(i, int) or not 0 <= i < len(lines) or not _finite(q):
            raise HTTPException(400, "Pick the items that came back from this sale")
        qty[i] = qty.get(i, 0.0) + float(q or 0)
    back, kept = [], []
    for i, ln in enumerate(lines):
        had, q = float(ln.get("quantity") or 0), qty.get(i, 0.0)
        if q < 0 or q > had + 1e-9:
            raise HTTPException(400, f"{ln.get('name')}: only {had:g} were sold, so {q:g} can't come back")
        for part, n in ((back, q), (kept, had - q)):
            if n > 1e-9:
                share = n / had
                part.append({**ln, "quantity": round(n, 3), **{k: _round(float(ln.get(k) or 0) * share) for k in ("discount_amount", "bill_discount", "gst_amount", "line_total", "margin_amount") if k in ln}})
    if not back:
        raise HTTPException(400, "Enter how many came back")
    return back, kept


# ═══════════ Router ═══════════

def _check_payment(amount: float) -> float:
    if not _finite(amount) or float(amount) <= 0:
        raise HTTPException(400, "The payment amount must be more than ₹0")
    if float(amount) > MAX_PRICE:
        raise HTTPException(400, "That payment amount is too large. Check for a typing slip")
    return float(amount)


async def make_sale(db, user: dict, payload: "SaleCreate", company_profile_fn=None) -> dict:
    """Record a direct sale: price the lines, GST invoice number, stock out, credit record for any balance, and mark the
    material quotation it came from as sold. Used by the Direct sales page and by confirming a store-sale quotation."""
    raw_lines = [l.model_dump() for l in payload.lines]
    _check_lines(raw_lines)
    if not (payload.customer.name or "").strip():
        raise HTTPException(400, "Enter the customer's name")
    try:
        payload.customer.gstin = clean_gstin(payload.customer.gstin) or None
    except ValueError as e:
        raise HTTPException(400, str(e))
    # Compute lines (stock cost first, so the margin is real)
    lines = _price_lines(await _with_costs(db, raw_lines), payload.discount_amount or 0)

    location_id = payload.location_id or user.get("branch_id")
    if not location_allowed(user, location_id):
        raise HTTPException(403, "You can only record sales for your own branch")

    # Company state from profile → GST split (location-specific profile wins if one exists)
    profile = await company_profile_fn(location_id) if company_profile_fn else {}
    company_state = (profile or {}).get("state", "Tamil Nadu")

    t = _sale_totals(lines, payload.round_off or 0, payload.customer.state, company_state, payload.customer.gstin, (profile or {}).get("gst_number"))
    grand_total = t["grand_total"]

    from money import clean_day, clean_mode
    stamp = datetime.now(timezone.utc).isoformat()
    payments = []
    for pay in payload.payments or []:
        day = clean_day(pay.paid_on or pay.date, "The payment date")
        payments.append({"id": secrets.token_hex(4), "mode": clean_mode(pay.mode), "amount": _round(_check_payment(pay.amount)), "reference": pay.reference, "paid_on": day, "date": day,
                         "recorded_at": stamp, "received_by": user.get("id"), "received_by_name": user.get("name")})
    amount_paid = paid_on_sale(payments, [])
    if amount_paid > grand_total + 1:
        raise HTTPException(400, f"The payments (₹{amount_paid:,.2f}) are more than the bill (₹{grand_total:,.2f})")
    payment_status = "paid" if amount_paid >= grand_total - 1 else "partial" if amount_paid > 0 else "credit"

    quote = None
    if payload.material_quote_id:
        quote = await db.material_quotes.find_one({"_id": ObjectId(payload.material_quote_id)}) if ObjectId.is_valid(payload.material_quote_id) else None
        if not quote or not location_allowed(user, quote.get("location_id")):
            raise HTTPException(400, "That quotation doesn't exist")
        if quote.get("read_only"):
            raise HTTPException(400, f"Quotation {quote.get('number')} comes from Odoo. Bill it in Odoo, or copy it and sell the copy")
        if quote.get("status") == "converted":
            raise HTTPException(400, f"Quotation {quote.get('number')} is already sold. Invoice {quote.get('invoice_number')}")

    await twice.sale(db, payload.customer.model_dump(), grand_total, payload.anyway or bool(quote))
    # Check stock before the invoice number is taken, so a refused sale doesn't leave a gap in the series
    await stock.needed(db, lines, payload.override_negative_stock)
    # one bill per press of the button: a quotation is billed once, and the same counter sale isn't saved twice by a double click
    key = f"sale:quote:{payload.material_quote_id}" if quote else f"sale:{user.get('id')}:{(payload.customer.phone or payload.customer.name or '').strip()}:{grand_total}:{len(lines)}"
    async with not_twice(db, key, "This sale", 120 if quote else 12, again=payload.anyway and not quote):
        return await _save_sale(db, user, payload, lines, t, payments, payment_status, amount_paid, location_id, quote)


async def _save_sale(db, user, payload, lines, t, payments, payment_status, amount_paid, location_id, quote) -> dict:
    invoice_no = await _generate_invoice_number(db, location_id)
    now = datetime.now(timezone.utc).isoformat()
    sale_day = today_ist()
    grand_total = t["grand_total"]

    # Unified customer by phone
    unified_customer_id = payload.customer.existing_customer_id
    if not unified_customer_id and payload.customer.phone:
        existing = await find_customer(db, payload.customer.phone, {"_id": 1})
        if existing:
            unified_customer_id = str(existing["_id"])
        else:
            r = await db.customers.insert_one({
                "name": payload.customer.name, "phone": payload.customer.phone,
                "email": payload.customer.email, "gstin": payload.customer.gstin,
                "first_touch_channel": payload.lead_source,
                "first_touch_campaign": payload.lead_source_campaign,
                "created_at": now, "source": "direct_sale"
            })
            unified_customer_id = str(r.inserted_id)

    doc = {
        "invoice_number": invoice_no,
        "sale_date": sale_day.isoformat(),
        "sale_type": payload.sale_type,
        "customer": {**payload.customer.model_dump(), "unified_customer_id": unified_customer_id},
        "linked_project_id": payload.linked_project_id,
        "location_id": location_id,
        "lead_source": payload.lead_source,
        "lead_source_campaign": payload.lead_source_campaign,
        "lines": lines,
        "subtotal": t["subtotal"],
        "total_discount": t["total_discount"],
        "header_discount": t["header_discount"],
        "taxable_value": t["taxable_value"],
        "cgst": t["cgst"], "sgst": t["sgst"], "igst": t["igst"],
        "gst_total": t["gst_total"],
        "round_off": _round(payload.round_off or 0),
        "grand_total": grand_total,
        "amount_paid": _round(amount_paid),
        "balance_due": _round(max(grand_total - amount_paid, 0)),
        "payment_status": payment_status,
        "payments": payments,
        "refunds": [],
        "delivery_mode": payload.delivery_mode,
        "warranty_months": payload.warranty_months,
        "warranty_expiry": warranty_until(sale_day, payload.warranty_months),
        "sold_by": user.get("id"), "sold_by_name": user.get("name") or user.get("email"),
        "notes": payload.notes, "status": "confirmed",
        "material_quote_id": payload.material_quote_id if quote else None,
        "material_quote_number": quote.get("number") if quote else None,
        "created_at": now, "updated_at": now,
        **({"repeat_ok": True} if payload.anyway else {}),
    }

    r = await db.sales.insert_one(doc)
    sale_id = str(r.inserted_id)

    # Stock decrement + movement trail (may raise → sale is deleted to keep DB consistent)
    try:
        await _decrement_stock(db, doc["lines"], sale_id, payload.override_negative_stock, user)
    except HTTPException:
        await db.sales.delete_one({"_id": r.inserted_id})
        raise

    if doc["balance_due"] >= 1:      # something is left to pay → it shows in customer dues
        await db.customer_credits.insert_one(_credit_for(doc, sale_id, {"total_amount": grand_total, "paid_amount": doc["amount_paid"], "amount_paid": doc["amount_paid"],
                                                                       "balance": doc["balance_due"], "status": "open"}, now))

    if quote:
        from material_quotes import mark_converted   # imported here: material_quotes imports this module
        await mark_converted(db, payload.material_quote_id, sale_id, invoice_no, doc["grand_total"], user)

    return {"id": sale_id, "invoice_number": invoice_no, "grand_total": doc["grand_total"]}


def warranty_until(sale_day, months) -> Optional[str]:
    """12 months from 5 March 2026 is 5 March 2027 (it used to be 360 days)."""
    return add_months(sale_day, int(months)).isoformat() if months else None


ODOO_CONFIRMED = ("sale", "done")


async def upsert_odoo_sale(db, quote: dict) -> Optional[str]:
    """An order confirmed in Odoo shows in Direct sales with Odoo's number and totals, so sales reports are complete.
    Odoo already billed it: no Sensoper invoice number, no stock out, no payments or credit here. Cancelled or set back to a
    quotation in Odoo → the sale is marked cancelled here too. Returns the sale id when there is one."""
    odoo = quote.get("odoo") or {}
    oid = odoo.get("id")
    if quote.get("source") != "odoo" or not oid:
        return None
    existing = await db.sales.find_one({"source": "odoo", "odoo.model": "sale.order", "odoo.id": oid})
    now = datetime.now(timezone.utc).isoformat()
    if odoo.get("state") not in ODOO_CONFIRMED:
        if existing and existing.get("status") != "cancelled":
            await db.sales.update_one({"_id": existing["_id"]}, {"$set": {
                "status": "cancelled", "cancelled_reason": "Cancelled (or set back to a quotation) in Odoo", "updated_at": now}})
        return str(existing["_id"]) if existing else None
    lines = []
    for ln in await _with_costs(db, [dict(x) for x in quote.get("lines") or []]):
        qty = float(ln.get("quantity") or 0)
        taxable = round(float(ln.get("line_total") or 0) - float(ln.get("gst_amount") or 0), 2)
        cost = float(ln.get("cost_price") or 0)
        margin = round(taxable - cost * qty, 2) if cost else 0.0   # cost unknown → no margin claimed
        lines.append({k: ln.get(k) for k in ("inventory_item_id", "name", "sku_code", "hsn_code", "quantity", "unit", "unit_price",
                                             "discount_pct", "discount_amount", "gst_percentage", "gst_amount", "line_total")}
                     | {"cost_price": cost, "margin_amount": margin, "margin_pct": round(margin / taxable * 100, 2) if taxable > 0 and cost else 0,
                        "serial_numbers": []})
    c = quote.get("customer") or {}
    unified = None
    if c.get("phone"):
        found = await find_customer(db, c["phone"], {"_id": 1})
        unified = str(found["_id"]) if found else None
    doc = {
        "invoice_number": quote.get("number"), "sale_date": quote.get("quote_date") or _ist_now().date().isoformat(),
        "sale_type": "b2b" if c.get("gstin") else "counter",
        "customer": {"name": c.get("name") or "Customer", "phone": c.get("phone") or None, "email": c.get("email") or None,
                     "address": c.get("address") or None, "state": c.get("state") or None, "gstin": c.get("gstin") or None,
                     "is_registered": bool(c.get("gstin")), "unified_customer_id": unified},
        "location_id": quote.get("location_id"), "lines": lines,
        "subtotal": quote.get("subtotal", 0), "total_discount": quote.get("total_discount", 0), "header_discount": 0,
        "taxable_value": quote.get("taxable_value", 0), "cgst": quote.get("cgst", 0), "sgst": quote.get("sgst", 0), "igst": quote.get("igst", 0),
        "gst_total": quote.get("gst_total", 0), "round_off": quote.get("round_off", 0), "grand_total": quote.get("grand_total", 0),
        "amount_paid": 0, "balance_due": 0, "payment_status": "odoo", "payments": [],
        "delivery_mode": "delivered", "warranty_months": 0, "warranty_expiry": None,
        "sold_by": None, "sold_by_name": quote.get("created_by_name") or "Odoo",
        "notes": f"Confirmed in Odoo. Order {quote.get('number')}", "status": "confirmed",
        "material_quote_id": str(quote["_id"]), "material_quote_number": quote.get("number"),
        "source": "odoo", "odoo": {"model": "sale.order", "id": oid, "state": odoo.get("state")}, "updated_at": now,
    }
    if existing:
        doc["location_id"] = doc["location_id"] or existing.get("location_id")          # a branch given here stays when Odoo has none
        same = all(existing.get(k) == v for k, v in doc.items() if k != "updated_at")
        if not same:
            await db.sales.update_one({"_id": existing["_id"]}, {"$set": doc})
        return str(existing["_id"])
    try:
        r = await db.sales.insert_one({**doc, "created_at": now})
    except DuplicateKeyError:   # another sync made it at the same moment
        return None
    return str(r.inserted_id)


async def backfill_odoo_sales(db) -> int:
    """Orders confirmed in Odoo that came in before Direct sales showed them."""
    n = 0
    async for q in db.material_quotes.find({"source": "odoo", "odoo.model": "sale.order", "odoo.state": {"$in": list(ODOO_CONFIRMED)}}):
        if not await db.sales.find_one({"source": "odoo", "odoo.id": q["odoo"]["id"]}, {"_id": 1}):
            if await upsert_odoo_sale(db, q):
                n += 1
    return n


def _not_from_odoo(sale: dict) -> None:
    """A sale confirmed in Odoo is shown here for reports only; Odoo holds its invoice, payments and stock."""
    if sale.get("source") == "odoo":
        raise HTTPException(400, f"Sale {sale.get('invoice_number')} was confirmed in Odoo, its invoice, payments and returns are handled in Odoo")


def create_router(db, get_current_user, require_role, generate_pdf=None, company_profile_fn=None, check_module_permission=None):
    """Factory returning an APIRouter mounted at /sales.
    `db`, `get_current_user`, `require_role` are injected from server.py so
    we don't pull them into a circular import.
    """
    router = APIRouter(prefix="/sales", tags=["sales"])

    async def _sale_out(doc):
        return {**{k: v for k, v in doc.items() if k != "_id"}, "id": str(doc["_id"])}

    async def _sale_for(user, sale_id: str) -> dict:
        """The sale, if this user's branch may see it (another branch's sale reads as not found)."""
        sale = await db.sales.find_one({"_id": ObjectId(sale_id)})
        if not sale or not location_allowed(user, sale.get("location_id")):
            raise HTTPException(404, "Sale not found")
        return sale

    @router.get("")
    async def list_sales(request: Request,
                         start: Optional[str] = None, end: Optional[str] = None,
                         sale_type: Optional[str] = None, payment_status: Optional[str] = None,
                         staff: Optional[str] = None, item: Optional[str] = None,
                         status: Optional[str] = None, limit: int = 200, location_id: Optional[str] = None):
        user = await get_current_user(request)
        query = {}
        loc_filter = location_scope_filter(user, location_id)
        if loc_filter: query.update(loc_filter)
        if start or end:
            query["sale_date"] = {}
            if start: query["sale_date"]["$gte"] = start
            if end: query["sale_date"]["$lte"] = end
        if sale_type: query["sale_type"] = sale_type
        if payment_status: query["payment_status"] = payment_status
        if staff: query["sold_by"] = staff
        if status: query["status"] = status
        if item: query["lines.name"] = {"$regex": re.escape(item), "$options": "i"}
        docs = await db.sales.find(query).sort([("sale_date", -1), ("created_at", -1)]).limit(limit).to_list(limit)      # by the day it was sold: Odoo orders are all created on the day they synced
        return [await _sale_out(d) for d in docs]

    @router.get("/summary")
    async def sales_summary(request: Request, start: Optional[str] = None, end: Optional[str] = None, location_id: Optional[str] = None):
        user = await get_current_user(request)
        # Compute default: last 30 days (India dates, like sale_date)
        now = _ist_now()
        if not start: start = (now - timedelta(days=30)).date().isoformat()
        if not end: end = now.date().isoformat()
        q: Dict[str, Any] = {"sale_date": {"$gte": start, "$lte": end}, "status": {"$nin": ["cancelled", "returned"]}}
        q.update(location_scope_filter(user, location_id))   # a branch sees its own takings, like the sales list
        docs = await db.sales.find(q).to_list(None)
        from business_numbers import by_person, line_profit, sale_row, summary   # imported here: they read sales too
        from money import mode_of
        rows = [sale_row(d) for d in docs]
        tot = summary(rows)
        by_type: Dict[str, float] = {}
        by_channel: Dict[str, float] = {}   # payment channel
        by_item: Dict[str, dict] = {}
        for d in docs:
            st = d.get("sale_type", "counter")
            by_type[st] = _round(by_type.get(st, 0) + (d.get("grand_total") or 0))
            for p in d.get("payments") or []:
                if not p.get("voided"):
                    m = mode_of(p.get("mode"))
                    by_channel[m] = _round(by_channel.get(m, 0) + float(p.get("amount") or 0))
            for ln in d.get("lines") or []:
                it = by_item.setdefault(ln.get("name") or "Item", {"units": 0, "revenue": 0.0, "margin": 0.0, "cost_known": True})
                pr = line_profit(ln)
                it["units"] += float(ln.get("quantity") or 0)
                it["revenue"] = _round(it["revenue"] + float(ln.get("line_total") or 0))
                it["margin"] = _round(it["margin"] + pr["profit"])
                it["cost_known"] = it["cost_known"] and pr["unknown"] == 0
        top_items = sorted(by_item.items(), key=lambda x: -x[1]["revenue"])[:15]
        return {
            "period_start": start, "period_end": end,
            "total_revenue": tot["value"], "total_net": tot["net"],
            "total_margin": tot["profit"], "margin_pct": tot["margin_pct"], "unknown_cost_value": tot["unknown"],
            "total_units": _round(sum(i["units"] for i in by_item.values())),
            "sale_count": len(docs),
            "avg_ticket": _round(tot["value"] / len(docs)) if docs else 0,
            "by_sale_type": by_type,
            "by_payment_mode": by_channel,
            "top_items": [{"name": k, **v} for k, v in top_items],
            "by_staff": {x["name"]: x["value"] for x in by_person(rows)},
        }

    @router.get("/{sale_id}")
    async def get_sale(sale_id: str, request: Request):
        user = await get_current_user(request)
        d = await _sale_for(user, sale_id)
        return await _sale_out(d)

    @router.post("")
    async def create_sale(payload: SaleCreate, request: Request):
        user = await get_current_user(request)
        return await make_sale(db, user, payload, company_profile_fn)

    @router.post("/{sale_id}/payment")
    async def add_payment(sale_id: str, payload: SalePaymentAdd, request: Request):
        user = await get_current_user(request)
        if user["role"] != "admin" and check_module_permission and not await check_module_permission(user, "module_direct_sales", "edit"):
            raise HTTPException(status_code=403, detail="Permission denied: module_direct_sales.edit")
        sale = await _sale_for(user, sale_id)
        _not_from_odoo(sale)
        await twice.receipt(db, payload.amount, payload.paid_on, (sale.get("customer") or {}).get("name"), payload.reference, payload.anyway)
        return await record_sale_payment(db, sale, {**payload.model_dump(exclude={"anyway"}), "repeat_ok": payload.anyway, "received_by": user.get("id"), "received_by_name": user.get("name")})

    @router.post("/{sale_id}/return")
    async def return_sale(sale_id: str, payload: SaleReturn, request: Request):
        """The customer brought goods back: all of them, or some lines. Stock comes back, the bill drops to what they kept, and
        money given back is recorded as paid out."""
        from money import clean_mode
        user = await require_role("admin", "manager")(request)
        sale = await _sale_for(user, sale_id)
        _not_from_odoo(sale)
        if sale.get("status") in ("returned", "cancelled"):
            # a cancelled sale's stock is already back — returning it too would add the stock a second time
            raise HTTPException(400, "Sale already returned" if sale.get("status") == "returned" else "This sale was cancelled, its stock is already back")
        reason = (payload.reason or "").strip()[:300]
        if not reason:
            raise HTTPException(400, "Say why the goods came back")
        back, kept = _split_return(sale.get("lines") or [], payload.lines)
        paid = paid_on_sale(sale.get("payments") or [], sale.get("refunds") or [])
        now = datetime.now(timezone.utc).isoformat()

        if kept:
            profile = await company_profile_fn(sale.get("location_id")) if company_profile_fn else {}
            c = sale.get("customer") or {}
            lines = _price_lines([{k: v for k, v in ln.items() if k != "bill_discount"} for ln in kept], sum(float(ln.get("bill_discount") or 0) for ln in kept))
            t = _sale_totals(lines, 0, c.get("state"), (profile or {}).get("state", "Tamil Nadu"), c.get("gstin"), (profile or {}).get("gst_number"))
            if float(sale.get("round_off") or 0):       # a bill rounded to whole rupees stays rounded
                t["round_off"] = _round(round(t["grand_total"]) - t["grand_total"])
                t["grand_total"] = _round(round(t["grand_total"]))
            else:
                t["round_off"] = 0
        new_total = t["grand_total"] if kept else 0.0
        refund = _round(max(paid - new_total, 0)) if payload.refund_amount is None else _round(payload.refund_amount)
        if refund < 0 or not _finite(refund):
            raise HTTPException(400, "The refund can't be negative")
        if refund > paid + 0.005:
            raise HTTPException(400, f"The customer has paid ₹{paid:,.2f} on this sale. The refund can't be more than that")
        refunds = list(sale.get("refunds") or [])
        if refund > 0:
            refunds.append({"id": secrets.token_hex(4), "amount": refund, "mode": clean_mode(payload.refund_mode), "paid_on": today_ist().isoformat(), "recorded_at": now,
                            "by": user.get("name"), "reason": reason})
        note = {"at": now, "by": user.get("name"), "reason": reason, "refund": refund, "lines": [{"name": ln.get("name"), "quantity": ln.get("quantity"), "value": ln.get("line_total")} for ln in back]}
        if kept:
            extra = {"lines": lines, **{k: t[k] for k in ("subtotal", "total_discount", "header_discount", "taxable_value", "cgst", "sgst", "igst", "gst_total", "round_off", "grand_total")}, "part_returned": True}
        else:
            extra = {"status": "returned", "return_reason": reason, "returned_by": user.get("id"), "returned_by_name": user.get("name"), "returned_at": now,
                     "return_refund_amount": refund, "return_refund_mode": refunds[-1]["mode"] if refund > 0 else None}
        async with not_twice(db, f"sale-return:{sale_id}", "This return", 5):
            await settle_sale(db, sale, refunds=refunds, extra=extra, push={"returns": note})
            await _restore_stock(db, back, sale_id, user)
        if not kept:
            await db.customer_credits.update_one({"reference_type": "sale", "reference_id": sale_id}, {"$set": {"balance": 0, "status": "cancelled"}})
        return {"message": "Sale returned; stock restored" if not kept else f"{len(back)} item(s) returned; the bill is now ₹{new_total:,.2f}", "refund": refund, "grand_total": new_total}

    @router.put("/{sale_id}")
    async def update_sale(sale_id: str, payload: SaleUpdate, request: Request):
        user = await require_role("admin", "manager")(request)
        sale = await _sale_for(user, sale_id)
        _not_from_odoo(sale)
        upd = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
        if "status" in upd:
            # cancelling / returning puts stock back — only the Cancel and Return actions do that
            if upd["status"] in ("cancelled", "returned"):
                raise HTTPException(400, "Use Cancel or Return on the sale so its stock comes back")
            if sale.get("status") in ("cancelled", "returned"):
                raise HTTPException(400, f"This sale is {sale['status']}. Record a new sale instead of reopening it")
            if upd["status"] not in ("confirmed", "delivered"):
                raise HTTPException(400, "A sale is either confirmed or delivered")
        if "warranty_months" in upd:
            if not 0 <= upd["warranty_months"] <= 360:
                raise HTTPException(400, "The warranty must be between 0 and 360 months")
            upd["warranty_expiry"] = warranty_until(date.fromisoformat(str(sale.get("sale_date"))[:10]), upd["warranty_months"])
        upd["updated_at"] = datetime.now(timezone.utc).isoformat()
        await db.sales.update_one({"_id": sale["_id"]}, {"$set": upd})
        return {"message": "updated"}

    @router.put("/{sale_id}/edit")
    async def edit_sale(sale_id: str, payload: SaleFullEdit, request: Request):
        """Full line-item edit (Iter 43 Change 2c) — recomputes GST/totals and applies only the
        quantity DELTA per inventory item to stock, mirroring Inbound/Outbound/Assets edit logic."""
        user = await get_current_user(request)
        if check_module_permission and not await check_module_permission(user, "module_direct_sales", "edit"):
            raise HTTPException(403, "You don't have permission to edit sales")
        sale = await _sale_for(user, sale_id)
        _not_from_odoo(sale)
        if sale.get("status") in ("returned", "cancelled"):
            raise HTTPException(400, f"Cannot edit a sale that is '{sale.get('status')}'")

        now = datetime.now(timezone.utc).isoformat()
        old_lines = sale.get("lines", [])
        new_lines_in = payload.lines if payload.lines is not None else old_lines
        raw_lines = [dict(l) if isinstance(l, dict) else l.model_dump() for l in new_lines_in]
        _check_lines(raw_lines)
        # The bill discount stays as it was unless a new one is given (older sales kept it only inside total_discount;
        # it used to be worked out from the NEW lines' discounts, so changing a line discount moved the bill discount)
        if payload.discount_amount is not None:
            header_discount = payload.discount_amount
        elif sale.get("header_discount") is not None:
            header_discount = sale["header_discount"]
        else:
            header_discount = max(float(sale.get("total_discount") or 0) - sum(float(l.get("discount_amount") or 0) for l in old_lines), 0.0)
        new_lines = _price_lines(await _with_costs(db, raw_lines), header_discount)

        # Delta per inventory_item_id: positive delta = more sold now = further stock decrement
        old_by_item: Dict[str, float] = {}
        for l in old_lines:
            iid = l.get("inventory_item_id")
            if iid: old_by_item[iid] = old_by_item.get(iid, 0) + float(l.get("quantity") or 0)
        new_by_item: Dict[str, float] = {}
        for l in new_lines:
            iid = l.get("inventory_item_id")
            if iid: new_by_item[iid] = new_by_item.get(iid, 0) + float(l.get("quantity") or 0)

        deltas = {}
        for iid in set(old_by_item) | set(new_by_item):
            d = new_by_item.get(iid, 0) - old_by_item.get(iid, 0)
            if d: deltas[iid] = d

        # Guard against negative stock before applying anything
        items: Dict[str, dict] = {}
        for iid, d in deltas.items():
            item = await db.inventory_items.find_one({"_id": ObjectId(iid)}) if ObjectId.is_valid(str(iid)) else None
            if not item:
                raise HTTPException(400, f"Inventory item {iid} not found")
            items[iid] = item
            if d > 0 and not payload.override_negative_stock and (item.get("quantity", 0) or 0) < d:
                raise HTTPException(400, f"Insufficient stock for {item.get('name', iid)}: available {item.get('quantity', 0)}, need {d:g} more")

        # Recompute totals before touching stock, so a refused edit changes nothing
        customer = payload.customer.model_dump() if payload.customer else sale.get("customer", {})
        profile = await company_profile_fn(sale.get("location_id")) if company_profile_fn else {}
        company_state = (profile or {}).get("state", "Tamil Nadu")
        round_off = payload.round_off if payload.round_off is not None else sale.get("round_off", 0)
        t = _sale_totals(new_lines, round_off, customer.get("state"), company_state, customer.get("gstin"), (profile or {}).get("gst_number"))
        grand_total = t["grand_total"]
        amount_paid = sale.get("amount_paid", 0)
        if amount_paid > grand_total + 1:
            raise HTTPException(400, f"₹{amount_paid:,.2f} has already been paid. The edited bill (₹{grand_total:,.2f}) can't be less than that. If goods came back, use Return: it records the refund too.")

        more = {iid: d for iid, d in deltas.items() if d > 0}
        await stock.take(db, more, payload.override_negative_stock, items)
        before = {"lines": old_lines, "grand_total": sale.get("grand_total")}
        update_fields = {
            "lines": new_lines, "customer": customer,
            "subtotal": t["subtotal"], "total_discount": t["total_discount"], "header_discount": t["header_discount"],
            "taxable_value": t["taxable_value"], "cgst": t["cgst"], "sgst": t["sgst"], "igst": t["igst"],
            "gst_total": t["gst_total"], "round_off": _round(round_off), "grand_total": grand_total,
            "edited": True, "edited_at": now, "edited_by": user.get("name"),
        }
        edit_entry = {"edited_by": user.get("name"), "edited_at": now, "before": before,
                      "after": {"lines": new_lines, "grand_total": update_fields["grand_total"]}, "deltas": deltas,
                      "reason": payload.admin_reason}
        try:
            await settle_sale(db, sale, extra=update_fields, push={"edit_history": edit_entry})
        except HTTPException:
            await stock.put(db, more)       # someone else changed the sale first: nothing of this edit is kept
            raise
        await stock.put(db, {iid: -d for iid, d in deltas.items() if d < 0})
        await stock.log(db, [{"item": iid, "qty": -d, "kind": "sale_edit_adjustment", "ref_type": "sale", "ref_id": sale_id, "note": f"Sale edited: quantity adjusted by {d:g}"} for iid, d in deltas.items()], user)
        return {"message": "Sale updated", "deltas": deltas, "grand_total": update_fields["grand_total"]}

    @router.delete("/{sale_id}")
    async def delete_sale(sale_id: str, request: Request):
        """Cancel a wrongly-entered sale (distinct from a customer /return): restores full stock.
        Permission-gated, with an admin-approval queue fallback (Iter 43 Change 2)."""
        user = await get_current_user(request)
        sale = await _sale_for(user, sale_id)
        _not_from_odoo(sale)
        if sale.get("status") in ("returned", "cancelled"):
            raise HTTPException(400, f"Sale is already '{sale.get('status')}'")

        can_delete = True if user.get("role") == "admin" else (await check_module_permission(user, "module_direct_sales", "delete") if check_module_permission else False)
        now = datetime.now(timezone.utc).isoformat()
        if not can_delete:
            existing = await db.action_requests.find_one({"resource_type": "sale", "resource_id": sale_id, "status": "pending"})
            if existing:
                return {"status": "pending_approval", "message": "A cancellation request for this sale is already awaiting admin approval"}
            await db.action_requests.insert_one({
                "resource_type": "sale", "resource_id": sale_id, "action": "cancel",
                "requested_by": user["id"], "requested_by_name": user["name"],
                "status": "pending", "requested_at": now, "location_id": sale.get("location_id"),
                "snapshot": {"invoice_number": sale.get("invoice_number"), "grand_total": sale.get("grand_total")},
            })
            return {"status": "pending_approval", "message": "You don't have permission to cancel this sale. Request sent to an admin for approval"}

        await apply_sale_cancellation(db, sale_id, user.get("name", "admin"), user)
        return {"status": "cancelled", "message": "Sale cancelled; stock restored"}

    @router.get("/{sale_id}/invoice")
    async def get_invoice_pdf(sale_id: str, request: Request):
        """The sale's GST invoice, ready to print (the app draws the PDF)."""
        user = await get_current_user(request)
        sale = await _sale_for(user, sale_id)
        _not_from_odoo(sale)
        profile = await company_profile_fn(sale.get("location_id")) if company_profile_fn else {}
        # the profile is a raw Mongo document: its ObjectId made every invoice request a server error
        profile = {**{k: v for k, v in (profile or {}).items() if k != "_id"}, **({"id": str(profile["_id"])} if (profile or {}).get("_id") else {})}
        if sale.get("status") == "cancelled":
            raise HTTPException(400, "This sale was cancelled. There is no invoice to give")
        from sale_invoice import sale_invoice
        return {"sale": await _sale_out(sale), "company_profile": profile, "invoice": await sale_invoice(db, sale, profile)}

    return router
