"""The GST tax invoice of a direct sale, in the same shape as a project's invoice, so both print from one layout.

Nothing is worked out again here: the amounts are the ones saved on the sale."""
from __future__ import annotations

from typing import Any, Dict, List

from bson import ObjectId

from gst_state import state_code
from project_numbers import _f

DECLARATION = "We declare that this invoice shows the actual price of the goods/services described and that all particulars are true and correct."


async def sale_invoice(db, sale: Dict[str, Any], profile: Dict[str, Any]) -> Dict[str, Any]:
    from invoicing import _sgst_half, amount_in_words
    lines: List[Dict[str, Any]] = sale.get("lines") or []
    ids = [ObjectId(str(x["inventory_item_id"])) for x in lines if ObjectId.is_valid(str(x.get("inventory_item_id") or ""))]
    items = {str(i["_id"]): i async for i in db.inventory_items.find({"_id": {"$in": ids}}, {"hsn_code": 1, "sku_code": 1})}
    igst = _f(sale.get("igst")) > 0
    rows = []
    for x in lines:
        item = items.get(str(x.get("inventory_item_id"))) or {}
        gst, off = _f(x.get("gst_amount")), _f(x.get("discount_amount")) + _f(x.get("bill_discount"))
        half = _sgst_half(gst)
        rows.append({"description": f"{x.get('name') or 'Item'}" + (f" (less ₹{off:,.2f} discount)" if off >= 0.01 else ""), "hsn_sac": x.get("hsn_code") or item.get("hsn_code") or "", "sku_code": x.get("sku_code") or item.get("sku_code") or "",
                     "quantity": x.get("quantity"), "unit": x.get("unit") or "", "unit_price": _f(x.get("unit_price")), "taxable_value": round(_f(x.get("line_total")) - gst, 2), "gst_pct": x.get("gst_percentage"), "gst_amount": round(gst, 2),
                     "cgst": 0 if igst else round(gst - half, 2), "sgst": 0 if igst else half, "igst": round(gst, 2) if igst else 0})
    for key, whole in (("taxable_value", "taxable_value"), ("cgst", "cgst"), ("sgst", "sgst"), ("igst", "igst")):
        odd = round(_f(sale.get(whole)) - sum(r[key] for r in rows), 2)        # each line is rounded by itself: the biggest takes the odd paisa,
        if rows and odd and abs(odd) < 1:                                      # so the lines add up to the totals printed under them
            big = max(rows, key=lambda r: r["taxable_value"])
            big[key] = round(big[key] + odd, 2)
    c = sale.get("customer") or {}
    total, paid = _f(sale.get("grand_total")), _f(sale.get("amount_paid"))
    return {
        "sale_id": str(sale.get("_id") or sale.get("id") or ""), "invoice_number": sale.get("invoice_number"), "invoice_date": sale.get("sale_date"), "reverse_charge": False,
        "place_of_supply": c.get("state") or profile.get("state") or "Tamil Nadu", "place_of_supply_code": state_code(c.get("state") or profile.get("state") or "Tamil Nadu"),
        "company": {"name": profile.get("company_name", "Sensoper Controls & Renewables"), "address": profile.get("address", ""), "gstin": profile.get("gst_number", ""), "state": profile.get("state") or "Tamil Nadu",
                    "authorized_signatory": profile.get("authorized_signatory", ""), "designation": profile.get("designation", "")},
        "customer": {"name": c.get("name", ""), "billing_address": c.get("address") or "", "shipping_address": c.get("address") or "", "gstin": c.get("gstin") or "", "phone": c.get("phone") or ""},
        "line_items": rows, "total_taxable_value": _f(sale.get("taxable_value")), "total_cgst": _f(sale.get("cgst")), "total_sgst": _f(sale.get("sgst")), "total_igst": _f(sale.get("igst")),
        "round_off": _f(sale.get("round_off")), "grand_total": total, "amount_in_words": amount_in_words(total), "received": round(paid, 2), "balance": round(max(total - paid, 0), 2), "declaration": DECLARATION,
    }
