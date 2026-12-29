"""Odoo's bills and payments, as copies to compare with (read-only): customer invoices, credit notes, supplier bills, and the money
received and paid. odoo_sync.py brings them in; odoo_match.py sets them against what is entered here.

They live in their own collections, `odoo_bills` and `odoo_payments`, and don't touch any figure by themselves.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional

from bson import ObjectId

from project_numbers import _f

KINDS = {"out_invoice": "invoice", "out_receipt": "invoice", "out_refund": "credit_note", "in_invoice": "bill", "in_receipt": "bill", "in_refund": "supplier_credit"}
KIND_LABEL = {"invoice": "Invoice", "credit_note": "Credit note", "bill": "Supplier bill", "supplier_credit": "Supplier's credit note"}
BANKED = "account.partial.reconcile"          # money that was matched to a bill on the bank statement, without a payment record in Odoo
PAYMENT_DONE = ("in_process", "paid", "posted", "sent", "reconciled")          # the words differ between Odoo 14 and 19; a draft or a cancelled one isn't money
WANT = {
    "account.move": ["name", "move_type", "state", "payment_state", "partner_id", "invoice_partner_display_name", "invoice_date", "invoice_date_due", "date", "amount_untaxed", "amount_tax", "amount_total",
                     "amount_residual", "ref", "payment_reference", "invoice_origin", "invoice_line_ids", "invoice_user_id", "company_id", "reversed_entry_id", "matched_payment_ids", "l10n_in_gstin",
                     "l10n_in_gst_treatment", "l10n_in_state_id", "write_date", "create_date"],
    "account.move.line": ["move_id", "product_id", "name", "quantity", "price_unit", "discount", "tax_ids", "price_subtotal", "price_total", "display_type", "sequence", "l10n_in_hsn_code"],
    "account.payment": ["name", "payment_type", "partner_type", "partner_id", "amount", "date", "memo", "ref", "payment_reference", "journal_id", "state", "invoice_ids", "reconciled_invoice_ids", "reconciled_bill_ids",
                        "company_id", "paired_internal_transfer_payment_id", "is_internal_transfer", "write_date", "create_date"],
}
_COMMON = {"sensoper", "controls", "control", "renewables", "renewable", "and", "the", "pvt", "ltd", "private", "limited", "branch", "office", "head", "main", "company", "solar"}


# ───────────── Odoo's companies are our branches ─────────────
def _own_words(name: Any) -> set:
    return {w for w in re.findall(r"[a-z]{3,}", str(name or "").lower())} - _COMMON


def guess_branch(company: str, branches: List[Dict[str, Any]]) -> Optional[str]:
    """The branch an Odoo company is, by the place in its name ("Sensoper_Erode"); one without a place is the head office."""
    said = _own_words(company)
    for b in branches:
        if said and (said & _own_words(b.get("name")) or said & _own_words(b.get("district"))):
            return str(b["_id"])
    head = [b for b in branches if b.get("type") == "head_office"]
    return str(head[0]["_id"]) if not said and head else None


async def branch_map(db, companies: Iterable[Dict[str, Any]], chosen: Optional[Dict[str, str]] = None) -> Dict[int, Optional[str]]:
    """{Odoo company id: branch id}: what was chosen in the Odoo settings, else by name."""
    branches = await db.locations.find({"active": {"$ne": False}}, {"name": 1, "district": 1, "type": 1}).to_list(None)
    known = {str(b["_id"]) for b in branches}
    return {c["id"]: (chosen or {}).get(str(c["id"])) if (chosen or {}).get(str(c["id"])) in known else guess_branch(c.get("name"), branches) for c in companies}


# ───────────── a record of Odoo as we keep it ─────────────
def _day(v: Any) -> Optional[str]:
    return str(v)[:10] if v else None


def _name(v: Any) -> str:
    return str(v[1]) if isinstance(v, (list, tuple)) and len(v) >= 2 else ""


def _id(v: Any) -> Optional[int]:
    return v[0] if isinstance(v, (list, tuple)) and v and isinstance(v[0], int) else None


def _words(v: Any, n: int = 200) -> str:
    return " ".join(str(v).split())[:n] if v not in (None, False) else ""


def loose_paid(rec: Dict[str, Any], loose: Dict[int, float]) -> float:
    """What payments without a journal entry cover: since Odoo 18 an invoice can be paid while its `amount_residual` still says
    nothing came. `loose` is {payment id: what is left of it}, used up as the bills take it."""
    left, got = max(_f(rec.get("amount_residual")), 0), 0.0
    for i in rec.get("matched_payment_ids") or []:
        take = min(_f(loose.get(i)), left - got)
        if take > 0:
            loose[i] = round(loose[i] - take, 2)
            got += take
    return round(got, 2)


def banked(widget: Any) -> List[Dict[str, Any]]:
    """The money on a bill that has no payment record of its own (Odoo's `invoice_payments_widget`): matched on the bank statement."""
    if isinstance(widget, str):
        try:
            widget = json.loads(widget)
        except ValueError:
            widget = None
    rows = (widget or {}).get("content") or [] if isinstance(widget, dict) else []
    return [{"id": r["partial_id"], "amount": round(_f(r.get("amount")), 2), "day": _day(r.get("date")), "journal": _words(r.get("journal_name"), 60), "name": _words(r.get("name") or r.get("ref"), 120)}
            for r in rows if isinstance(r, dict) and isinstance(r.get("partial_id"), int) and _f(r.get("amount")) > 0 and not (r.get("account_payment_id") or r.get("is_refund") or r.get("is_exchange"))]


async def save_banked(db, b: Dict[str, Any], bill_id: int, rows: List[Dict[str, Any]], journals: Dict[int, Dict[str, Any]], now: str) -> None:
    """Those become payments like the others, so nothing else needs to know the difference. Their ids are negative."""
    wallets = {j.get("name"): j.get("type") for j in journals.values()}
    ids = [-r["id"] for r in rows]
    await db.odoo_payments.delete_many({"odoo.model": BANKED, "bills": bill_id, "odoo.id": {"$nin": ids}})
    for r in rows if b["state"] == "posted" else []:
        doc = {"number": r["name"], "way": "in" if b["kind"] in ("invoice", "supplier_credit") else "out", "with": "customer" if b["kind"] in ("invoice", "credit_note") else "supplier", "partner": b["partner"], "partner_id": b["partner_id"], "phone": b["phone"],
               "amount": r["amount"], "day": r["day"], "ref": r["name"], "memo": "", "journal": r["journal"], "wallet": "cash" if wallets.get(r["journal"]) == "cash" else "bank", "state": "paid", "done": True, "transfer": False, "bills": [bill_id],
               "company": b["company"], "company_id": b["company_id"], "location_id": b["location_id"], "source": "odoo", "odoo": {"model": BANKED, "id": -r["id"], "removed": False, "synced_at": now}, "updated_at": now}
        await db.odoo_payments.update_one({"odoo.model": BANKED, "odoo.id": -r["id"]}, {"$set": doc, "$setOnInsert": {"created_at": now}}, upsert=True)


def bill(rec: Dict[str, Any], lines: List[Dict[str, Any]], taxes: Dict[int, Dict[str, Any]], partner: Dict[str, Any], branch: Optional[str], phone: str, loose: float = 0.0) -> Dict[str, Any]:
    kind = KINDS.get(rec.get("move_type"), "invoice")
    total, left = round(_f(rec.get("amount_total")), 2), round(max(_f(rec.get("amount_residual")) - loose, 0), 2)
    posted = rec.get("state") == "posted"
    rows, igst = [], False
    for ln in sorted(lines, key=lambda x: (x.get("sequence") or 0, x.get("id") or 0)):
        if ln.get("display_type") not in (None, False, "product"):
            continue
        its = [taxes.get(t, {}) for t in ln.get("tax_ids") or []]
        igst = igst or any(t.get("igst") for t in its)
        rows.append({"name": _words(ln.get("name") or _name(ln.get("product_id")), 200) or "Item", "product": _id(ln.get("product_id")), "hsn": _words(ln.get("l10n_in_hsn_code"), 12), "qty": _f(ln.get("quantity")), "price": _f(ln.get("price_unit")),
                     "gst_pct": round(sum(_f(t.get("pct")) for t in its), 2), "net": round(_f(ln.get("price_subtotal")), 2), "total": round(_f(ln.get("price_total")), 2)})
    number = _words(rec.get("name"), 60)
    return {
        "kind": kind, "number": "" if number in ("/", "False") else number, "state": rec.get("state") or "posted", "pay_state": rec.get("payment_state") or "not_paid",
        "partner": _words(rec.get("invoice_partner_display_name") or _name(rec.get("partner_id")) or partner.get("name"), 120), "partner_id": _id(rec.get("partner_id")), "phone": phone,
        "gstin": re.sub(r"\s", "", _words(rec.get("l10n_in_gstin") or partner.get("vat"), 20)).upper(), "day": _day(rec.get("invoice_date")) or _day(rec.get("date")), "due_on": _day(rec.get("invoice_date_due")),
        "net": round(_f(rec.get("amount_untaxed")), 2), "tax": round(_f(rec.get("amount_tax")), 2), "igst": igst, "total": total, "left": left if posted else total, "paid": round(total - left, 2) if posted else 0.0,
        "ref": _words(rec.get("ref"), 80), "pay_ref": _words(rec.get("payment_reference"), 80), "origin": _words(rec.get("invoice_origin"), 120), "reverses": _id(rec.get("reversed_entry_id")), "reverses_number": _name(rec.get("reversed_entry_id")).split(" ")[0],
        "gst_treatment": rec.get("l10n_in_gst_treatment") or "", "state_name": re.sub(r"\s*\([A-Z]{2}\)\s*$", "", _name(rec.get("l10n_in_state_id"))), "payments": sorted(i for i in rec.get("matched_payment_ids") or [] if isinstance(i, int)),
        "lines": rows, "company": _name(rec.get("company_id")), "company_id": _id(rec.get("company_id")), "location_id": branch, "salesperson": _name(rec.get("invoice_user_id"))}


def payment(rec: Dict[str, Any], journals: Dict[int, Dict[str, Any]], partner: Dict[str, Any], branch: Optional[str], phone: str) -> Dict[str, Any]:
    j = journals.get(_id(rec.get("journal_id"))) or {}
    return {
        "number": _words(rec.get("name"), 60), "way": "in" if rec.get("payment_type") == "inbound" else "out", "with": "supplier" if rec.get("partner_type") == "supplier" else "customer",
        "partner": _words(_name(rec.get("partner_id")) or partner.get("name"), 120), "partner_id": _id(rec.get("partner_id")), "phone": phone, "amount": round(_f(rec.get("amount")), 2), "day": _day(rec.get("date")),
        "ref": _words(rec.get("payment_reference") or rec.get("memo") or rec.get("ref"), 120), "memo": _words(rec.get("memo") or rec.get("ref"), 200), "journal": _name(rec.get("journal_id")), "wallet": "cash" if j.get("type") == "cash" else "bank",
        "state": rec.get("state") or "", "done": rec.get("state") in PAYMENT_DONE, "transfer": bool(rec.get("paired_internal_transfer_payment_id") or rec.get("is_internal_transfer")),
        "bills": sorted({i for k in ("invoice_ids", "reconciled_invoice_ids", "reconciled_bill_ids") for i in rec.get(k) or [] if isinstance(i, int)}), "company": _name(rec.get("company_id")), "company_id": _id(rec.get("company_id")), "location_id": branch}


async def save(db, coll: str, model: str, rec: Dict[str, Any], doc: Dict[str, Any], extra: Dict[str, Any], now: str, created: Any, dry: bool = False) -> Dict[str, Any]:
    """One record in step with Odoo: nobody edits these here, so Odoo's values simply replace ours."""
    title = f"{doc.get('number') or 'Not numbered'}: {doc.get('partner') or 'No name'}"
    old = await db[coll].find_one({"odoo.model": model, "odoo.id": rec["id"]})
    ref = {"model": model, "id": rec["id"], "write_date": rec.get("write_date"), "extra": extra, "removed": False, "synced_at": now}
    amount = "total" if coll == "odoo_bills" else "amount"
    if not old:
        if not dry:
            await db[coll].insert_one({**doc, "odoo": ref, "source": "odoo", "created_at": created or now, "updated_at": now})
        return {"action": "created", "title": title, "changes": [{"field": amount, "from": None, "to": doc[amount]}] if dry else []}
    changes = [{"field": k, "from": old.get(k), "to": v} for k, v in doc.items() if k != "lines" and old.get(k) != v]
    if not changes and old.get("lines") == doc.get("lines") and (old.get("odoo") or {}).get("extra") == extra:
        return {"action": "unchanged", "title": title}
    if not dry:
        await db[coll].update_one({"_id": old["_id"]}, {"$set": {**doc, "odoo": ref, "updated_at": now}})
    return {"action": "updated", "title": title, "changes": changes if dry else []}


# ───────────── what the bills say about the orders that are here already ─────────────
def names_in(origin: Any) -> List[str]:
    """"S00012, S00014" → both order numbers."""
    return [x.strip() for x in re.split(r"[,;]", str(origin or "")) if x.strip()]


async def mark_orders(db) -> None:
    """Direct sales and purchase orders that came from Odoo carry how they stand there: billed or not, and what is still to pay."""
    alive = [b["odoo"]["id"] async for b in db.odoo_bills.find({"state": "posted"}, {"odoo.id": 1})]
    await db.odoo_payments.delete_many({"odoo.model": BANKED, "bills": {"$nin": alive}})
    bills: Dict[str, Dict[str, List[Dict[str, Any]]]] = {"sale": {}, "purchase": {}}
    async for b in db.odoo_bills.find({"state": "posted"}, {"lines": 0}):
        side = "sale" if b["kind"] in ("invoice", "credit_note") else "purchase"
        for n in names_in(b.get("origin")):
            bills[side].setdefault(n.lower(), []).append(b)
    for coll, field, side in (("sales", "invoice_number", "sale"), ("purchase_orders", "po_number", "purchase")):
        async for s in db[coll].find({"source": "odoo"}, {field: 1, "odoo_bill": 1}):
            got = bills[side].get(str(s.get(field) or "").lower(), [])
            sign = lambda b: -1 if b["kind"] in ("credit_note", "supplier_credit") else 1  # noqa: E731
            now = {"numbers": sorted(b["number"] for b in got if b["number"]), "total": round(sum(sign(b) * b["total"] for b in got), 2), "left": round(sum(sign(b) * b["left"] for b in got), 2)} if got else None
            if "odoo_bill" not in s or now != s["odoo_bill"]:          # None = looked, and Odoo has no bill for it
                await db[coll].update_one({"_id": s["_id"]}, {"$set": {"odoo_bill": now}})


def oid(v: Any) -> Optional[ObjectId]:
    return ObjectId(str(v)) if ObjectId.is_valid(str(v or "")) else None
