"""What a solar project costs the customer: the calculator's system, the add-ons and other charges, GST, subsidy, rounding."""

import uuid
from typing import Optional

from core import db
from project_numbers import estimate_profit, system_margin


def _system_from_custom_fields(custom_fields: Optional[dict]) -> dict:
    """Base system (panels + inverter + battery + structure/cabling/installation) as computed by the step-4 calculator."""
    ps = ((custom_fields or {}).get("proposed_solution") or {})
    def _f(v):
        try:
            return float(v or 0)
        except (TypeError, ValueError):
            return 0.0
    quick = ps.get("_quick") or {}
    issues = list(quick.get("pricing_issues") or [])
    lines = quick.get("lines")
    # Quotes saved before the calculator checked its inputs can carry an amount typed into a margin % box (e.g. 24900%).
    for key, ln in (lines.items() if isinstance(lines, dict) else []):
        m = _f((ln or {}).get("margin_pct")) if isinstance(ln, dict) else 0.0
        if m > 300:
            msg = f"{str(key).capitalize()}: margin {m:g}% isn't a sensible percentage. Open the calculator, enter it as a %, and save again."
            if msg not in issues:
                issues.append(msg)
    slab = quick.get("slab") if quick.get("pricing_source") == "slab" and isinstance(quick.get("slab"), dict) else None
    return {"system_cost": _f(ps.get("total_cost")), "subsidy": _f(ps.get("subsidy")), "system_size_kw": _f(ps.get("system_size_kw")),
            "lines": lines, "system_gst": quick.get("total_gst"), "pricing_issues": issues,
            "package": {k: slab.get(k) for k in ("gst_pct", "rate_per_unit", "unit", "value")} if slab else None}


def _pct_or_none(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _with_line_id(si: dict) -> dict:
    """Iter 55: every quotation line gets a stable id so ad-hoc lines can be promoted/linked later."""
    if not si.get("line_id"):
        si["line_id"] = uuid.uuid4().hex[:12]
    if si.get("is_adhoc") and not si.get("inventory_item_id"):
        si["promoted"] = bool(si.get("promoted"))
    return si


def calculate_cost_estimation(selected_items: list, manual_costs: list, custom_fields: Optional[dict] = None,
                              rounding: Optional[dict] = None) -> dict:
    """The price = the calculator's system (each line with its own GST) + add-ons and other charges (each with its own GST
    and margin). No blanket GST or margin: anything missing is listed in `pricing_issues`.

    `payable_total` is what the customer pays Sensoper: the whole price, cash-rounded once (step 1/10/100 ×
    nearest/up/down). The subsidy is shown but never taken off it — the government pays it to the customer.
    `total_cost` is the customer's own cost once the subsidy has arrived (payable_total − subsidy)."""
    from quick_calc import round_cash
    system = _system_from_custom_fields(custom_fields)
    pricing_issues = list(system["pricing_issues"])
    items_breakdown = []
    total_items_cost = 0
    total_gst = 0
    total_margin = 0

    for item in selected_items:
        item_cost = item["unit_price"] * item["quantity"]
        gst_pct = _pct_or_none(item.get("gst_percentage"))
        margin_pct = _pct_or_none(item.get("margin_percentage"))
        bad_margin = margin_pct is not None and not (0 <= margin_pct <= 300)
        if bad_margin:
            pricing_issues.append(f"Add-on '{item['name']}': margin {margin_pct:g}% isn't a sensible percentage. Enter it as a % (0–300).")
            margin_pct = None
        if gst_pct is None:
            pricing_issues.append(f"Add-on '{item['name']}': GST% missing.")
        if margin_pct is None and not bad_margin:
            pricing_issues.append(f"Add-on '{item['name']}': margin% missing.")
        item_margin = item_cost * ((margin_pct or 0) / 100)
        # GST is charged on what the customer pays for the line — cost + margin (same rule as other charges and
        # the calculator's lines). It used to be worked out on cost only, so the invoice's GST didn't match its taxable value.
        item_gst = (item_cost + item_margin) * ((gst_pct or 0) / 100)
        total_items_cost += item_cost
        total_gst += item_gst
        total_margin += item_margin
        items_breakdown.append({
            "name": item["name"],
            "category": item["category"],
            "inventory_item_id": item.get("inventory_item_id"),
            "unit_price": item["unit_price"],
            "quantity": item["quantity"],
            "gst_percentage": gst_pct,
            "margin_percentage": margin_pct,
            "amount": round(item_cost, 2),
            "gst_amount": round(item_gst, 2),
            "margin_amount": round(item_margin, 2),
            "sell_unit_price": round(item["unit_price"] * (1 + (margin_pct or 0) / 100), 2),
            "sell_amount": round(item_cost + item_margin, 2),
            # Iter 55 — ad-hoc provenance travels with the breakdown (internal only; PDFs ignore these flags)
            "line_id": item.get("line_id"),
            "is_adhoc": bool(item.get("is_adhoc")),
            "hsn_code": item.get("hsn_code"),
            "sku_code": item.get("sku_code"),
            "specification": item.get("specification"),
            "promoted": bool(item.get("promoted")),
            "promoted_inventory_item_id": item.get("promoted_inventory_item_id"),
        })

    manual_rows = []
    manual_total = 0.0
    for c in manual_costs:
        amt = float(c.get("amount") or 0)
        gst_pct = _pct_or_none(c.get("gst_pct"))
        margin_pct = _pct_or_none(c.get("margin_pct"))
        if gst_pct is None:
            pricing_issues.append(f"Line '{c.get('description')}': GST% missing.")
        if margin_pct is None:
            pricing_issues.append(f"Line '{c.get('description')}': margin% missing.")
        m_amt = amt * ((margin_pct or 0) / 100)
        g_amt = (amt + m_amt) * ((gst_pct or 0) / 100)
        manual_total += amt
        total_margin += m_amt
        total_gst += g_amt
        manual_rows.append({"description": c.get("description"), "amount": round(amt, 2), "gst_pct": gst_pct, "margin_pct": margin_pct,
                            "margin_amount": round(m_amt, 2), "gst_amount": round(g_amt, 2), "line_total": round(amt + m_amt + g_amt, 2)})

    addons_total = total_items_cost + manual_total + total_margin + total_gst
    system_cost = system["system_cost"]
    if system_cost > 0 and system["system_gst"] is None:
        pricing_issues.append("Base system: per-line GST not available. Re-run the Solar Calculator so panels, inverter, structure, cabling and installation carry their own GST%.")
    system_gst = float(system["system_gst"] or 0)
    subsidy = min(system["subsidy"], system_cost + system_gst) if system_cost > 0 else 0.0
    subtotal = system_cost + total_items_cost + manual_total            # ex-GST, ex-margin
    gross_exact = system_cost + system_gst + addons_total               # the whole price incl. GST, before cash rounding
    payable_total = round_cash(gross_exact, rounding or {})
    total_exact = gross_exact - subsidy                                 # the customer's cost after subsidy, before rounding
    total_cost = payable_total - subsidy

    estimate = {
        "items_breakdown": items_breakdown,
        "manual_costs": manual_rows,
        "system_cost": round(system_cost, 2),
        "system_gst": round(system_gst, 2),
        "system_size_kw": system["system_size_kw"],
        "system_lines": system["lines"],
        "system_package": system["package"],       # sold at a package (slab) rate: the lines are for reference, not the price
        "system_total": round(system_cost + system_gst, 2),
        "items_subtotal": round(total_items_cost, 2),
        "manual_subtotal": round(manual_total, 2),
        "addons_total": round(addons_total, 2),
        "subtotal": round(subtotal, 2),
        "total_margin": round(total_margin, 2),
        "total_gst": round(total_gst + system_gst, 2),
        "addons_gst": round(total_gst, 2),
        "subsidy": round(subsidy, 2),
        "gross_total": round(gross_exact, 2),
        "payable_total": round(payable_total, 2),
        "total_exact": round(total_exact, 2),
        "rounding": {"step": (rounding or {}).get("rounding_step", 1), "mode": (rounding or {}).get("rounding_mode", "nearest"),
                     "adjustment": round(total_cost - total_exact, 2)},
        "total_cost": round(total_cost, 2),
        "pricing_issues": pricing_issues,
        # one set of numbers for every screen (see project_numbers.py)
        "taxable_total": round(system_cost + total_items_cost + manual_total + total_margin, 2),   # price before GST
    }
    profit = estimate_profit(estimate)
    estimate.update({
        "system_margin": system_margin(estimate),
        "margin_total": profit["profit"],          # profit on the lines whose cost is known …
        "margin_known_on": profit["known"],        # … which is this much of the price before GST …
        "cost_unknown_on": profit["unknown"],      # … and this much has no known cost (market-rate lines, missing margin)
    })
    return estimate


async def build_cost_estimation(selected_items: list, manual_costs: list, custom_fields: Optional[dict]) -> dict:
    cfg = await db.pricing_config.find_one({"key": "defaults"}) or {}
    return calculate_cost_estimation(selected_items, manual_costs, custom_fields,
                                     {"rounding_step": cfg.get("rounding_step", 1), "rounding_mode": cfg.get("rounding_mode", "nearest")})
