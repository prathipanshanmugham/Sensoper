"""
Project GST Tax Invoice + Profit Calculator (Iteration 44 — Batch A)
=====================================================================
Two project-detail financial features that both read from the project's
existing `cost_estimation` (never recompute their own numbers):

1. GST Tax Invoice — a proper Indian tax invoice, distinct from the sales
   quotation PDF. Numbered from an admin-configurable sequence, stored once
   per project so the sequence never regenerates/skips. CGST+SGST vs IGST is
   derived automatically from the site's state (place of supply) vs the
   company's registered state — never manually chosen.
2. Profit Calculator — admin-only revenue/cost/margin breakdown for a single
   project, enforced server-side (not just hidden in the UI).
"""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List
import re
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from companies import company_of
from gst_state import is_inter_state, state_code
from project_numbers import WON, _f, margin_pct, package_price, price_problems, project_price, project_profit, project_subsidy, project_taxable, subsidy_paid_to_us
from project_status import find as find_project, live_invoice

LABOUR_CATEGORIES = {"service", "labor", "labour", "installation", "commissioning", "subcontractor"}

ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
        "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two_digit_words(n: int) -> str:
    if n < 20:
        return ONES[n]
    return (TENS[n // 10] + (f" {ONES[n % 10]}" if n % 10 else "")).strip()


def _three_digit_words(n: int) -> str:
    if n >= 100:
        rest = n % 100
        return f"{ONES[n // 100]} Hundred" + (f" {_two_digit_words(rest)}" if rest else "")
    return _two_digit_words(n)


def amount_in_words(amount: float) -> str:
    """Indian numbering (crore/lakh/thousand) — 'Rupees X Lakh Y Thousand ... and Z Paise Only'."""
    # whole paise first: 99.999 used to give 100 paise (and an IndexError), and a negative amount garbage words
    rupees, paise = divmod(int(round(abs(float(amount or 0)) * 100)), 100)
    if rupees == 0 and paise == 0:
        return "Rupees Zero Only"
    if float(amount or 0) < 0:
        return "Minus " + amount_in_words(abs(float(amount)))
    parts = []
    crore, rupees = divmod(rupees, 10000000)
    lakh, rupees = divmod(rupees, 100000)
    thousand, rupees = divmod(rupees, 1000)
    hundred = rupees
    if crore: parts.append(f"{_three_digit_words(crore)} Crore")
    if lakh: parts.append(f"{_three_digit_words(lakh)} Lakh")
    if thousand: parts.append(f"{_three_digit_words(thousand)} Thousand")
    if hundred: parts.append(_three_digit_words(hundred))
    words = "Rupees " + " ".join(parts) if parts else "Rupees Zero"
    if paise:
        words += f" and {_two_digit_words(paise)} Paise"
    return words + " Only"


def _sgst_half(gst: float) -> float:
    """SGST is the GST less the (rounded) CGST, so CGST + SGST always equals the GST on the line — halving and
    rounding both sides lost or added a paisa on odd amounts (₹181.25 → 90.62 + 90.62)."""
    return round(round(float(gst), 2) - round(float(gst) / 2, 2), 2)


class InvoiceSettingsUpdate(BaseModel):
    prefix: Optional[str] = None
    next_number: Optional[int] = None


class InvoiceCancel(BaseModel):
    reason: str = ""


class InvoiceGenerate(BaseModel):
    reverse_charge: bool = False
    place_of_supply_override: Optional[str] = None


SYSTEM_NAMES = {"panels": ("Solar PV Panels", "8541"), "inverter": ("Solar Inverter", "8504"), "battery": ("Battery Storage", "8507"),
                "structure": ("Mounting Structure", "7308"), "cabling": ("Cabling & Electrical", "8544"), "installation": ("Installation & Commissioning", "995461")}


def _line_cost(ln: Dict[str, Any]) -> Optional[float]:
    """What a calculator line cost us, when that is known (a market-rate line isn't)."""
    if ln.get("benchmark"):
        return None
    if ln.get("cost") is not None:
        return _f(ln["cost"])
    m = ln.get("margin_pct")
    return _f(ln.get("amount")) / (1 + _f(m) / 100) if m not in (None, "") and _f(m) > -100 else None


def cost_breakdown(project: Dict[str, Any]) -> Dict[str, Any]:
    """The Profit card: what the project sells for before GST, what it costs, line by line, and the profit on the part whose cost
    is known. The profit is the same figure every report uses (project_numbers.project_profit)."""
    ce = project.get("cost_estimation") or {}
    pr, revenue, package = project_profit(project), project_taxable(project), package_price(project)
    rows: List[Dict[str, Any]] = []

    def add(kind, name, sell, cost, gst=0.0):
        rows.append({"kind": kind, "category": name, "sell": round(sell, 2), "base_cost": round(cost, 2) if cost is not None else None, "margin_amount": round(sell - cost, 2) if cost is not None else None,
                     "gst_amount": round(gst, 2), "count": 1, "cost_known": cost is not None})

    lines = ce.get("system_lines") if isinstance(ce.get("system_lines"), dict) else {}
    listed = 0.0
    for k, (label, _) in SYSTEM_NAMES.items():
        ln = lines.get(k)
        if isinstance(ln, dict) and not ln.get("excluded") and _f(ln.get("amount")) > 0:
            listed += _f(ln["amount"])
            add("labour" if k == "installation" else "material", label, _f(ln["amount"]), _line_cost(ln), _f(ln.get("gst_amount")))
    system = _f(ce.get("system_cost"))
    if system > 0 and abs(system - listed) > max(1.0, system * 0.001):       # sold at a package price, or an estimate without its lines
        if package and rows:
            add("package", "Package price above the listed lines" if system > listed else "Package price below the listed lines", system - listed, 0.0)
        else:
            add("material", "Solar system" if not rows else "Solar system. Not itemised", system - listed, None, _f(ce.get("system_gst")) if not rows else 0.0)
    for it in ce.get("items_breakdown") or []:
        labour = str(it.get("category") or "other").lower() in LABOUR_CATEGORIES
        cost, margin = _f(it.get("amount")), _f(it.get("margin_amount"))
        add("labour" if labour else "material", it.get("name") or "Item", cost + margin, cost if cost > 0 and it.get("margin_percentage") is not None else None, _f(it.get("gst_amount")))
    for c in ce.get("manual_costs") or []:
        cost, margin = _f(c.get("amount")), _f(c.get("margin_amount"))
        add("other", c.get("description") or "Charge", cost + margin, cost if c.get("margin_pct") is not None else None, _f(c.get("gst_amount")))
    total = {k: round(sum(r["base_cost"] or 0 for r in rows if r["kind"] == k), 2) for k in ("material", "labour", "other")}
    return {
        "price": project_price(project), "subsidy": project_subsidy(project),
        "revenue": round(revenue, 2),
        "material_cost": total["material"],
        "labour_subcontractor_cost": total["labour"],
        "other_direct_costs": total["other"],
        "total_direct_cost": round(sum(total.values()), 2),
        "gross_profit": pr["profit"],
        "gross_margin_pct": margin_pct(pr["profit"], pr["known"]),
        "known": pr["known"], "unknown": pr["unknown"],
        "package": bool(package),
        "breakdown_by_category": rows,
        "other_direct_cost_lines": [{"description": c.get("description", ""), "amount": round(_f(c.get("amount")), 2)} for c in ce.get("manual_costs") or []],
    }


def create_router(db, get_current_user, create_audit_log):
    router = APIRouter(tags=["invoicing"])

    async def _require_billing_access(request: Request) -> Dict[str, Any]:
        user = await get_current_user(request)
        # the Permissions page can give "Make GST invoices" to another role (policy_grant is set by get_current_user)
        if user.get("role") not in ("admin", "manager") and not getattr(request.state, "policy_grant", False):
            raise HTTPException(status_code=403, detail="Only admin/manager can access billing documents")
        return user

    # ─────────────────────────── Invoice settings (admin-configurable series) ───────────────────────────
    @router.get("/invoice-settings")
    async def get_invoice_settings(request: Request):
        await _require_billing_access(request)
        doc = await db.invoice_settings.find_one({"key": "defaults"}) or {}
        return {"prefix": doc.get("prefix", "INV"), "next_number": doc.get("last_used_number", 0) + 1}

    @router.put("/invoice-settings")
    async def update_invoice_settings(payload: InvoiceSettingsUpdate, request: Request):
        user = await get_current_user(request)
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Admin only")
        update: Dict[str, Any] = {}
        now_doc = await db.invoice_settings.find_one({"key": "defaults"}) or {}
        prefix = payload.prefix.strip() if payload.prefix is not None else now_doc.get("prefix", "INV")
        if payload.prefix is not None:
            if not re.fullmatch(r"[A-Za-z0-9/-]{1,11}", prefix):
                raise HTTPException(status_code=400, detail="The prefix can have letters, numbers, - and / (up to 11, so the whole number stays within GST's 16 characters)")
            update["prefix"] = prefix
        if payload.next_number is not None:
            if not 1 <= payload.next_number <= 9_999_999:
                raise HTTPException(status_code=400, detail="The next number must be 1 or more")
            update["last_used_number"] = payload.next_number - 1
        if not update:
            raise HTTPException(status_code=400, detail="Nothing to update")
        used = [int(m.group(1)) async for i in db.project_invoices.find({"invoice_number": {"$regex": f"^{re.escape(prefix)}-"}}, {"invoice_number": 1})
                if (m := re.fullmatch(re.escape(prefix) + r"-(\d+)", str(i.get("invoice_number"))))]
        if used and update.get("last_used_number", now_doc.get("last_used_number", 0)) < max(used):
            raise HTTPException(status_code=400, detail=f"{prefix}-{max(used):04d} is already used. The next number must be {max(used) + 1} or more, or use another prefix")
        update["updated_at"] = datetime.now(timezone.utc).isoformat()
        await db.invoice_settings.update_one({"key": "defaults"}, {"$set": update}, upsert=True)
        doc = await db.invoice_settings.find_one({"key": "defaults"}) or {}
        return {"prefix": doc.get("prefix", "INV"), "next_number": doc.get("last_used_number", 0) + 1}

    async def _next_invoice_number() -> str:
        settings = await db.invoice_settings.find_one_and_update(
            {"key": "defaults"},
            {"$inc": {"last_used_number": 1}, "$setOnInsert": {"prefix": "INV"}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        prefix = settings.get("prefix", "INV")
        n = settings.get("last_used_number", 1)
        return f"{prefix}-{n:04d}"

    # ─────────────────────────── GST Tax Invoice ───────────────────────────
    @router.get("/projects/{project_id}/invoice")
    async def get_project_invoice(project_id: str, request: Request):
        """The project's GST invoice, with any cancelled ones (their numbers stay used)."""
        await _require_billing_access(request)
        inv = await live_invoice(db, project_id)
        cancelled = [{"id": str(c["_id"]), **{k: c.get(k) for k in ("invoice_number", "invoice_date", "grand_total", "cancelled_at", "cancelled_by", "cancel_reason")}}
                     async for c in db.project_invoices.find({"project_id": project_id, "status": "cancelled"}).sort("_id", -1)]
        if not inv:
            raise HTTPException(status_code=404, detail="No invoice generated for this project yet")
        inv["id"] = str(inv.pop("_id"))
        return {**inv, "place_of_supply_code": state_code(inv.get("place_of_supply")), "cancelled_invoices": cancelled}

    @router.post("/projects/{project_id}/invoice")
    async def generate_project_invoice(project_id: str, payload: InvoiceGenerate, request: Request):
        user = await _require_billing_access(request)
        existing = await _existing_invoice(project_id)
        if existing:
            return existing

        project = await find_project(db, project_id)
        ce = project.get("cost_estimation") or {}
        if not ce.get("items_breakdown") and not ce.get("manual_costs") and not ce.get("system_cost"):
            raise HTTPException(status_code=400, detail="This project has no confirmed cost data to invoice")
        if project.get("status") not in WON:
            raise HTTPException(status_code=400, detail="Approve the quotation before making its GST invoice")
        problems = price_problems(project)
        if problems:
            raise HTTPException(status_code=400, detail=" ".join(problems) + " Correct the quotation first. The invoice would charge the wrong GST.")

        # A project has one GST invoice (asking again returns it). Two clicks at once both found none and each took
        # a number; now the first one claims the project before a number is taken and the second gets the first's.
        claim = await _claim(project_id)
        if not isinstance(claim, ObjectId):
            return claim
        try:
            return await _build_invoice(project_id, payload, user, project, ce, claim)
        except BaseException:
            await db.project_invoices.delete_one({"_id": claim, "invoice_number": {"$exists": False}})
            raise

    async def _existing_invoice(project_id: str) -> Optional[Dict[str, Any]]:
        inv = await live_invoice(db, project_id)
        if not inv:
            return None
        inv["id"] = str(inv.pop("_id"))
        inv["already_existed"] = True
        return inv

    async def _claim(project_id: str):
        """The claim's id when this request makes the invoice; otherwise the invoice already made (or a 409 while the
        other click is still making it). A unique index on the project's live invoice settles it; without the index (old data with
        duplicates) the earliest claim wins."""
        try:
            oid = (await db.project_invoices.insert_one({"project_id": project_id, "creating": True, "live": True,
                                                         "created_at": datetime.now(timezone.utc).isoformat()})).inserted_id
        except DuplicateKeyError:
            oid = None
        if oid is not None:
            first = await db.project_invoices.find_one({"project_id": project_id, "status": {"$ne": "cancelled"}}, sort=[("_id", 1)])
            if first and first["_id"] == oid:
                return oid
            await db.project_invoices.delete_one({"_id": oid})
        done = await _existing_invoice(project_id)
        if done:
            return done
        raise HTTPException(status_code=409, detail="This invoice is being made right now. Refresh in a moment to see it")

    async def _build_invoice(project_id, payload, user, project, ce, claim):
        profile = await company_of(db, project.get("location_id"))
        company_state = profile.get("state") or "Tamil Nadu"
        customer_gstin = (project.get("customer") or {}).get("gstin")
        place_of_supply = payload.place_of_supply_override or (project.get("location") or {}).get("state") or company_state
        # by GST state code: "TN" / "Tamilnadu" / "tamil nadu" are one state; the customer's GSTIN decides when given
        # (an explicit place of supply overrides it)
        inter_state = is_inter_state(company_state, profile.get("gst_number"), place_of_supply,
                                     None if payload.place_of_supply_override else customer_gstin)

        # Line items — HSN/SAC looked up from the linked inventory item where available,
        # falling back to a case-insensitive name match for older projects/estimates.
        line_items: List[Dict[str, Any]] = []
        item_ids = {ObjectId(str(it["inventory_item_id"])) for it in ce.get("items_breakdown", []) if ObjectId.is_valid(str(it.get("inventory_item_id") or ""))}
        stock = {str(d["_id"]): d async for d in db.inventory_items.find({"_id": {"$in": list(item_ids)}}, {"hsn_code": 1, "sku_code": 1, "unit": 1})}
        names_needing_lookup = [it["name"] for it in ce.get("items_breakdown", [])
                                 if not it.get("inventory_item_id") and it.get("name")]
        hsn_by_name: Dict[str, str] = {}
        if names_needing_lookup:
            name_docs = await db.inventory_items.find(
                {"name": {"$in": [re.compile(f"^{re.escape(n)}$", re.IGNORECASE) for n in set(names_needing_lookup)]}}
            ).to_list(500)
            hsn_by_name = {d["name"].lower(): d.get("hsn_code", "") for d in name_docs}
        # Iter 52: the base solar system is invoiced line-by-line — each line carries its own GST% (no composite rate)
        system_cost = float(ce.get("system_cost", 0) or 0)
        if system_cost > 0:
            kw = ce.get("system_size_kw") or (project.get("custom_fields", {}).get("proposed_solution", {}) or {}).get("system_size_kw")
            sys_lines = ce.get("system_lines") or {}
            labels = SYSTEM_NAMES
            priced = [(k, sys_lines.get(k)) for k in labels if isinstance(sys_lines.get(k), dict) and not sys_lines[k].get("excluded") and float(sys_lines[k].get("amount") or 0) > 0]
            itemised = sum(float(ln.get("amount") or 0) for _, ln in priced)
            # sold at a package (slab) price: the parts don't add up to it, so the package is billed as one line at its own GST
            if priced and not package_price(project) and abs(itemised - system_cost) <= max(1.0, system_cost * 0.001):
                for k, ln in priced:
                    amt = float(ln.get("amount") or 0)
                    g = float(ln.get("gst_amount") or 0)
                    line_items.append({
                        "description": f"{labels[k][0]}{f': {kw} kWp system' if k == 'panels' and kw else ''}", "hsn_sac": labels[k][1], "quantity": 1,
                        "unit_price": round(amt, 2), "taxable_value": round(amt, 2), "gst_pct": ln.get("gst_pct"), "gst_amount": round(g, 2),
                        "cgst": round(g / 2, 2) if not inter_state else 0, "sgst": _sgst_half(g) if not inter_state else 0, "igst": round(g, 2) if inter_state else 0,
                    })
            else:
                sys_gst = float(ce.get("system_gst", 0) or 0)
                line_items.append({
                    "description": f"{kw} kWp Solar Power System (panels, inverter, structure, BOS, installation)" if kw else "Solar Power System (panels, inverter, structure, BOS, installation)",
                    "hsn_sac": "8541", "quantity": 1, "unit_price": round(system_cost, 2), "taxable_value": round(system_cost, 2),
                    "gst_pct": round(sys_gst / system_cost * 100, 2) if system_cost else None, "gst_amount": round(sys_gst, 2),
                    "cgst": round(sys_gst / 2, 2) if not inter_state else 0, "sgst": _sgst_half(sys_gst) if not inter_state else 0,
                    "igst": round(sys_gst, 2) if inter_state else 0,
                })
        for it in ce.get("items_breakdown", []):
            qty = float(it.get("quantity", 1) or 1)
            taxable = round(float(it.get("amount", 0) or 0) + float(it.get("margin_amount", 0) or 0), 2)
            pct = it.get("gst_percentage")
            # GST on the taxable value shown on this line (older estimates worked it out on cost only)
            gst_amt = round(taxable * float(pct) / 100, 2) if pct not in (None, "") else float(it.get("gst_amount", 0) or 0)
            # Iter 55: promoted/linked lines reference the real item's SKU+HSN; un-promoted ad-hoc lines use their own HSN
            ours = stock.get(str(it.get("inventory_item_id"))) or {}
            hsn = ours.get("hsn_code") or it.get("hsn_code") or hsn_by_name.get((it.get("name") or "").lower(), "")
            line_items.append({
                "description": it.get("name", ""),
                "hsn_sac": hsn or "",
                "inventory_item_id": it.get("inventory_item_id"),
                "sku_code": ours.get("sku_code") or it.get("sku_code") or "",
                "quantity": it.get("quantity", 1), "unit": it.get("unit") or ours.get("unit") or "",
                "unit_price": it.get("sell_unit_price") or round(taxable / qty, 2),   # selling price, so qty × price = taxable value
                "taxable_value": taxable,
                "gst_pct": it.get("gst_percentage", 0),
                "gst_amount": round(gst_amt, 2),
                "cgst": round(gst_amt / 2, 2) if not inter_state else 0,
                "sgst": _sgst_half(gst_amt) if not inter_state else 0,
                "igst": round(gst_amt, 2) if inter_state else 0,
            })
        for mc in ce.get("manual_costs", []) or []:
            taxable = float(mc.get("amount", 0) or 0) + float(mc.get("margin_amount", 0) or 0)
            g = float(mc.get("gst_amount", 0) or 0)
            line_items.append({
                "description": mc.get("description", ""), "hsn_sac": "", "quantity": 1,
                "unit_price": round(taxable, 2), "taxable_value": round(taxable, 2),
                "gst_pct": mc.get("gst_pct"), "gst_amount": round(g, 2),
                "cgst": round(g / 2, 2) if not inter_state else 0, "sgst": _sgst_half(g) if not inter_state else 0, "igst": round(g, 2) if inter_state else 0,
            })

        total_taxable = round(sum(li["taxable_value"] for li in line_items), 2)
        total_cgst = round(sum(li["cgst"] for li in line_items), 2)
        total_sgst = round(sum(li["sgst"] for li in line_items), 2)
        total_igst = round(sum(li["igst"] for li in line_items), 2)
        # The invoice is for the whole price. A PM Surya Ghar subsidy is paid by the government into the customer's own bank
        # account, so it is only mentioned — taking it off here billed the customer (and the GST return) too little.
        subsidy, price = project_subsidy(project), project_price(project)
        exact = round(total_taxable + total_cgst + total_sgst + total_igst, 2)
        step = max(_f((await db.pricing_config.find_one({"key": "defaults"}) or {}).get("rounding_step", 1)), 1.0)
        if abs(price - exact) > step + 0.5:
            raise HTTPException(status_code=400, detail=f"The lines come to ₹{exact:,.2f} but the quotation's price is ₹{price:,.2f}. Open the quotation's calculator, check it and save, then make the invoice.")
        grand_total, round_off = price, round(price - exact, 2)

        invoice_number = await _next_invoice_number()
        now = datetime.now(timezone.utc)
        customer = project.get("customer") or {}
        doc = {
            "project_id": project_id,
            "invoice_number": invoice_number,
            "invoice_date": (now + timedelta(hours=5, minutes=30)).date().isoformat(),   # India date: an invoice made at 00:30 IST on 1 April is in the new financial year
            "reverse_charge": payload.reverse_charge,
            "place_of_supply": place_of_supply,
            "company": {
                "name": profile.get("company_name", "Sensoper Controls & Renewables"),
                "address": profile.get("address", ""),
                "gstin": profile.get("gst_number", ""),
                "state": company_state,
                "authorized_signatory": profile.get("authorized_signatory", ""),
                "designation": profile.get("designation", ""),
            },
            "customer": {
                "name": customer.get("name", ""),
                "billing_address": customer.get("address", ""),
                "shipping_address": (project.get("location") or {}).get("address") or customer.get("address", ""),
                "gstin": customer.get("gstin", ""),
                "phone": customer.get("phone", ""),
            },
            "line_items": line_items,
            "total_taxable_value": total_taxable,
            "total_cgst": total_cgst,
            "total_sgst": total_sgst,
            "total_igst": total_igst,
            "grand_total": grand_total,
            "round_off": round_off,
            "amount_in_words": amount_in_words(grand_total),
            "subsidy": subsidy,
            "subsidy_note": (f"Eligible subsidy of ₹{subsidy:,.0f} is paid by the government "
                             + ("to us under the scheme; the balance is payable by the customer." if subsidy_paid_to_us(project) else "directly to the customer's bank account and is not deducted here.")) if subsidy else "",
            "location_id": project.get("location_id"),
            "live": True,
            "declaration": "We declare that this invoice shows the actual price of the goods/services described "
                            "and that all particulars are true and correct.",
            "created_by": user.get("id"),
            "created_by_name": user.get("name"),
            "created_at": now.isoformat(),
        }
        await db.project_invoices.update_one({"_id": claim}, {"$set": doc, "$unset": {"creating": ""}})
        doc.pop("_id", None)
        doc["id"] = str(claim)
        # the invoice keeps the terms in use today, whatever is written later
        terms = None if project.get("invoice_terms_id") else await db.terms_conditions.find_one({"is_active": True, "language": "en", "category": "invoice"}, {"_id": 1})
        await db.projects.update_one({"_id": ObjectId(project_id)}, {"$set": {
            "invoice_number": invoice_number, "invoice_date": doc["invoice_date"], **({"invoice_terms_id": str(terms["_id"])} if terms else {}),
        }})
        await create_audit_log(user["id"], user["name"], "generate_invoice", "project", project_id, None, {"invoice_number": invoice_number})
        return doc

    @router.post("/projects/{project_id}/invoice/cancel")
    async def cancel_project_invoice(project_id: str, payload: InvoiceCancel, request: Request):
        """A wrong invoice: it stays on record as cancelled, its number is never used again, and a corrected one can be made."""
        user = await _require_billing_access(request)
        reason = payload.reason.strip()[:300]
        if len(reason) < 3:
            raise HTTPException(status_code=400, detail="Say why the invoice is cancelled")
        inv = await live_invoice(db, project_id)
        if not inv:
            raise HTTPException(status_code=404, detail="This project has no invoice to cancel")
        now = datetime.now(timezone.utc).isoformat()
        r = await db.project_invoices.update_one({"_id": inv["_id"], "status": {"$ne": "cancelled"}}, {"$set": {"status": "cancelled", "live": False, "cancelled_at": now, "cancelled_by": user.get("name"), "cancel_reason": reason}})
        if r.matched_count:
            await db.projects.update_one({"_id": ObjectId(project_id)}, {"$unset": {"invoice_number": "", "invoice_date": ""}})
            await create_audit_log(user["id"], user["name"], "cancel_invoice", "project", project_id, {"invoice_number": inv["invoice_number"], "grand_total": inv.get("grand_total")}, None, reason)
        return {"message": f"Invoice {inv['invoice_number']} cancelled", "invoice_number": inv["invoice_number"]}

    # ─────────────────────────── Profit Calculator (admin only, server-enforced) ───────────────────────────
    @router.get("/projects/{project_id}/profit")
    async def get_project_profit(project_id: str, request: Request):
        user = await get_current_user(request)
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Profit data is restricted to admin accounts")
        return cost_breakdown(await find_project(db, project_id))

    return router
