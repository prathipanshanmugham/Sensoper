"""
Quick Solar Calculator (Iteration 48) — the engine behind Step 4 of the site-visit form.

Pure function `compute_quick()` + `POST /api/calculate/quick` + `GET /api/company/sales-stats`.
The frontend mirrors these exact formulas in `frontend/src/utils/solarCalc.js` for instant
feedback; `backend/tests/test_iter48_calculator.py` pins three worked examples so the numbers
cannot silently drift.

Formulas (all shares are of the admin `cost_per_kwp` config):
  period     = 2 if billing_cycle == "bimonthly" else 1          # TN domestic bills come every 2 months
  units      = monthly_eb_units / period  or  round(monthly_eb_bill / period / tariff)   # per MONTH (bill/units are per bill)
  kW (auto)  = ceil((units/30 / specific_yield) * 2) / 2      # up to nearest 0.5 kW, roof-capped at 100 sqft/kW
  panels     = ceil(kW*1000 / panel_wattage)
  sell price = unit_price * (1 + margin_pct/100)               # margin defaults to 15 like the Pricelist
  panel cost = panels * panel_sell            (benchmark 45% * cost_per_kwp[on-grid] * kW if no panel picked)
  inverter   = inverter_sell                  (benchmark 15% * cost_per_kwp[type] * kW if none)
  battery    = batteries * battery_sell       (hybrid/off-grid; benchmark kWh * battery_benchmark_per_kwh)
  BOS+install= 40% * cost_per_kwp[on-grid] * kW
  gen/yr     = kW * specific_yield * 365
  saving/mo  = min(gen/12, units) * tariff    (gen/12 * tariff when units unknown)
             + surplus * export_rate           (on-grid/hybrid: surplus = gen/12 − units, paid by the DISCOM)
             − network charge                  (on-grid/hybrid: ₹/unit generated, or ₹/kW per month)
  net cost   = price incl. GST − subsidy     (what it costs the customer in the end; GST is part of what they pay)
  payback    = net_cost / annual_saving
"""
from __future__ import annotations
import math
import re
from typing import Any, Dict, Optional, List
from fastapi import APIRouter, Request
from pydantic import BaseModel
from bson import ObjectId

from calculators.subsidy import surya_ghar_amount
from companies import company_of
from project_numbers import FIELDS, project_kw

BOS_SHARE = 0.40
# Iter 52: the old BOS lump is split into three priced lines, each with its own GST% and margin%
BOS_SPLIT = {"structure": 0.40, "cabling": 0.25, "installation": 0.35}
PANEL_BENCH_SHARE = 0.45
INVERTER_BENCH_SHARE = 0.15
ROOF_SQFT_PER_KW = 100
BATTERY_HEADROOM = 1.2
GRID_TYPES = ("on-grid", "off-grid", "hybrid")


def _round(v: float, dp: int = 0):
    """Half a rupee goes up, exactly as in the browser's Math.round (Python's own round() sends 2.5 to 2)."""
    f = 10 ** dp
    n = math.floor(v * f + 0.5)
    return n if dp == 0 else n / f


def _num(v, default=0.0) -> float:
    try:
        f = float(v)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


MAX_GST_PCT = 40.0       # the highest GST rate since 22 Sep 2025 (the usual ones are 5% and 18%)
MAX_MARGIN_PCT = 300.0   # above this a "margin %" is almost certainly an amount typed in the wrong box


def _pct(v) -> Optional[float]:
    """Explicit percentage or None. Iter 52: there is NO blanket default — None means 'missing'."""
    if v is None or v == "":
        return None
    return _num(v, 0.0)


def sell_price(item: Optional[Dict[str, Any]]) -> float:
    """Selling price = cost × (1 + item margin). Items without a margin sell at cost and are flagged missing."""
    if not item:
        return 0.0
    margin = _pct(item.get("margin_pct")) or 0.0
    return _num(item.get("unit_price")) * (1 + margin / 100)


def round_cash(value: float, config: Dict[str, Any]) -> float:
    """Single cash-rounding rule (Iter 52): step ∈ {1,10,100}, mode ∈ {nearest,up,down}. Applied to totals only."""
    step = _num((config or {}).get("rounding_step"), 1) or 1
    mode = (config or {}).get("rounding_mode") or "nearest"
    if mode == "up":
        return math.ceil(value / step) * step
    if mode == "down":
        return math.floor(value / step) * step
    return _round(value / step) * step


def inr(v: float) -> str:
    """Indian digit grouping: 1,85,000."""
    n = str(_round(abs(v)))
    if len(n) > 3:
        head, tail = n[:-3], n[-3:]
        n = ",".join(filter(None, [head[max(i - 2, 0):i] for i in range(len(head), 0, -2)][::-1])) + "," + tail
    return ("-" if v < 0 else "") + n


def looks_non_dcr(panel: Optional[Dict[str, Any]]) -> bool:
    """The panel is marked as not DCR, or its name says so (NDCR / Non-DCR)."""
    if not panel:
        return False
    flag = (panel.get("specs") or {}).get("is_dcr")
    if flag is not None and flag != "":
        return flag in (False, "false", "no", "No", 0)
    return bool(re.search(r"\bn(on)?[\s-]?dcr\b", str(panel.get("name") or ""), re.I))


def pm_surya_ghar_reference(kw: float, config: Dict[str, Any]) -> int:
    """What PM Surya Ghar pays a home for this size — the hint next to the subsidy box."""
    return surya_ghar_amount(kw, config)


def compute_quick(inputs: Dict[str, Any], config: Dict[str, Any],
                  panel: Optional[Dict] = None, inverter: Optional[Dict] = None,
                  battery: Optional[Dict] = None, slab_doc: Optional[Dict] = None) -> Dict[str, Any]:
    """`slab_doc` = the category's pricing_slabs document (Iter 59). When present AND inputs.pricing_mode == 'slab',
    the package price kW × slab rate replaces the itemised total; itemised lines stay in the result for reference."""
    system_type = inputs.get("system_type") or "on-grid"
    overrides = inputs.get("overrides") or {}
    customer_type = inputs.get("customer_type") or "residential"
    warnings: List[Dict[str, str]] = []
    warn = lambda field, msg: warnings.append({"field": field, "message": msg})  # noqa: E731

    cost_map = (config or {}).get("cost_per_kwp") or {}
    base_kwp = _num(cost_map.get("on-grid"), 55000)
    type_kwp = _num(cost_map.get(system_type), base_kwp)
    sy = _num(config.get("default_specific_yield"), 4.4) or 4.4
    tariff = _num(inputs.get("tariff_per_unit")) or _num(config.get("default_tariff_per_unit"), 8) or 8

    # ── Consumption ──────────────────────────────────────────────────
    billing_cycle = "bimonthly" if inputs.get("billing_cycle") == "bimonthly" else "monthly"
    period = 2 if billing_cycle == "bimonthly" else 1
    grid_tied = system_type in ("on-grid", "hybrid")
    export_rate = max(_num(inputs.get("export_rate")), 0) if grid_tied else 0
    network_charge = max(_num(inputs.get("network_charge")), 0) if grid_tied else 0
    network_basis = "per_kw_month" if inputs.get("network_charge_basis") == "per_kw_month" else "per_unit"
    units = _num(inputs.get("monthly_eb_units")) / period      # entered per bill → per month
    bill = _num(inputs.get("monthly_eb_bill")) / period        # entered per bill → per month
    units_source = "entered"
    if units <= 0 and bill > 0:
        units = _round(bill / tariff)
        units_source = "from_bill"
    if units <= 0:
        units_source = "none"
    daily_units = units / 30 if units > 0 else 0

    # ── Sizing ───────────────────────────────────────────────────────
    kw_auto = math.ceil((daily_units / sy) * 2) / 2 if daily_units > 0 else 0
    roof_sqft = _num(inputs.get("roof_area_sqft"))
    roof_cap_kw = math.floor((roof_sqft / ROOF_SQFT_PER_KW) * 2) / 2 if roof_sqft > 0 else None
    roof_limited = False
    if roof_cap_kw is not None and kw_auto > roof_cap_kw:
        kw_auto = roof_cap_kw
        roof_limited = True
    kw_manual = overrides.get("system_size_kw")
    kw = _num(kw_manual) if kw_manual not in (None, "") else kw_auto
    if roof_cap_kw is not None and kw > roof_cap_kw:
        warn("system_size_kw", f"Roof of {roof_sqft:g} sq ft fits about {roof_cap_kw:g} kW ({ROOF_SQFT_PER_KW} sq ft per kW). {kw:g} kW may not fit.")
    elif roof_limited:
        warn("system_size_kw", f"Size limited by roof: {roof_sqft:g} sq ft fits about {roof_cap_kw:g} kW.")

    panel_off, inverter_off = inputs.get("panel_mode") == "none", inputs.get("inverter_mode") == "none"
    if panel_off:
        panel = None
    if inverter_off:
        inverter = None
    panel_w = _num((panel or {}).get("specs", {}).get("wattage")) if panel else 0
    if panel and panel_w <= 0:
        warn("panel_item_id", f"'{panel.get('name')}' has no wattage in Inventory. Set the panel count manually or add specs.wattage.")
    panel_count_auto = math.ceil(kw * 1000 / panel_w) if (kw > 0 and panel_w > 0) else None
    pc_manual = overrides.get("panel_count")
    panel_count = 0 if panel_off else (int(_num(pc_manual)) if pc_manual not in (None, "") else (panel_count_auto or 0))

    inverter_kw = _num((inverter or {}).get("specs", {}).get("rated_kw")) if inverter else 0
    if inverter and inverter_kw > 0 and kw > 0:
        if inverter_kw < kw * 0.8:
            warn("inverter_item_id", f"Inverter is {inverter_kw:g} kW for a {kw:g} kW array. Undersized (below 80%). Pick a larger inverter.")
        elif inverter_kw > kw * 1.5:
            warn("inverter_item_id", f"Inverter is {inverter_kw:g} kW for a {kw:g} kW array. Oversized (over 150%). A smaller unit would cost less.")

    # ── Battery (hybrid / off-grid) ──────────────────────────────────
    needs_battery = system_type in ("hybrid", "off-grid")
    backup_hours = _num(inputs.get("backup_hours")) or (8 if system_type == "off-grid" else 4)
    battery_kwh_needed = 0.0
    battery_unit_kwh = 0.0
    battery_count_auto = None
    battery_count = 0
    if needs_battery and daily_units > 0:
        dod = _num((battery or {}).get("specs", {}).get("dod_pct")) if battery else 0
        dod = (dod / 100) if dod > 0 else 0.8
        battery_kwh_needed = _round(daily_units * backup_hours / 24 * BATTERY_HEADROOM / dod, 2)
        battery_unit_kwh = _num((battery or {}).get("specs", {}).get("kwh")) if battery else 0
        if battery and battery_unit_kwh <= 0:
            warn("battery_item_id", f"'{battery.get('name')}' has no kWh in Inventory. Set the battery count manually or add specs.kwh.")
        if battery_unit_kwh <= 0:
            battery_unit_kwh = _num(config.get("battery_unit_kwh"), 5) or 5
        battery_count_auto = math.ceil(battery_kwh_needed / battery_unit_kwh) if battery_kwh_needed > 0 else 0
    bc_manual = overrides.get("battery_count")
    if needs_battery:
        battery_count = int(_num(bc_manual)) if bc_manual not in (None, "") else (battery_count_auto or 0)

    # ── Cost lines (Iter 52: every line carries its own GST% & margin%, no blanket defaults) ──
    pricing_issues: List[str] = []

    def item_pricing(item, field, label):
        """Returns (gst_pct, margin_pct) for an inventory item, flagging anything missing."""
        if not item:
            return None, None
        g, m = _pct(item.get("gst_percentage")), _pct(item.get("margin_pct"))
        if g is None:
            pricing_issues.append(f"{label}: GST% missing on '{item.get('name')}': {'enter it above' if item.get('custom') else 'set it in the Pricelist'}.")
            warn(field, f"'{item.get('name')}' has no GST%{'' if item.get('custom') else ' in the Pricelist'}.")
        if m is None:
            pricing_issues.append(f"{label}: margin% missing on '{item.get('name')}'. Set it in the Pricelist.")
            warn(field, f"'{item.get('name')}' has no margin% in the Pricelist.")
        return g, m

    panel_gst, panel_margin = item_pricing(panel, "panel_item_id", "Panels")
    panel_sell = sell_price(panel)
    panel_cost = 0.0 if panel_off else (panel_sell * panel_count if (panel and panel_sell > 0 and panel_count > 0) else PANEL_BENCH_SHARE * base_kwp * kw)
    panel_benchmark = not panel_off and not (panel and panel_sell > 0 and panel_count > 0)
    inverter_gst, inverter_margin = item_pricing(inverter, "inverter_item_id", "Inverter")
    inverter_sell = sell_price(inverter)
    inverter_cost = 0.0 if inverter_off else (inverter_sell if (inverter and inverter_sell > 0) else INVERTER_BENCH_SHARE * type_kwp * kw)
    inverter_benchmark = not inverter_off and not (inverter and inverter_sell > 0)
    battery_gst, battery_margin = item_pricing(battery, "battery_item_id", "Battery") if needs_battery else (None, None)
    battery_sell = sell_price(battery)
    battery_cost = 0.0
    battery_benchmark = False
    if needs_battery and battery_count > 0:
        if battery and battery_sell > 0:
            battery_cost = battery_sell * battery_count
        else:
            battery_cost = battery_count * battery_unit_kwh * _num(config.get("battery_benchmark_per_kwh"), 20000)
            battery_benchmark = True
    if panel_benchmark and kw > 0:
        pricing_issues.append("Panels: benchmark price used. Pick a panel from Inventory (or type one in) to price with its GST% & margin%.")
    if inverter_benchmark and kw > 0:
        pricing_issues.append("Inverter: benchmark price used. Pick an inverter from Inventory (or type one in) to price with its GST% & margin%.")

    bos_auto = BOS_SHARE * base_kwp * kw
    legacy_bos = overrides.get("bos_cost")
    service_lines: Dict[str, Dict[str, Any]] = {}
    for key, share in BOS_SPLIT.items():
        auto_cost = (_num(legacy_bos) if legacy_bos not in (None, "") else bos_auto) * share
        manual_cost = overrides.get(f"{key}_cost")
        cost = _num(manual_cost) if manual_cost not in (None, "") else auto_cost
        g, m = _pct(overrides.get(f"{key}_gst_pct")), _pct(overrides.get(f"{key}_margin_pct"))
        label = key.capitalize()
        if m is not None and not (0 <= m <= MAX_MARGIN_PCT):
            # e.g. 24900 typed into the % box when ₹24,900 was meant — pricing with it makes the quote ~250× too high
            pricing_issues.append(f"{label}: margin {m:g}% isn't a sensible percentage. Enter the margin as a % (0–{MAX_MARGIN_PCT:g}).")
            warn(f"{key}_margin_pct", f"{label} margin must be a percentage between 0 and {MAX_MARGIN_PCT:g}.")
            m = None
        if g is not None and not (0 <= g <= MAX_GST_PCT):
            pricing_issues.append(f"{label}: GST {g:g}% isn't a GST rate. Solar goods are 5%, most other goods and services 18%.")
            warn(f"{key}_gst_pct", f"{label} GST must be between 0 and {MAX_GST_PCT:g}%.")
            g = None
        if kw > 0 and g is None:
            pricing_issues.append(f"{label}: GST% not set.")
            warn(f"{key}_gst_pct", f"{label} line needs its own GST%.")
        if kw > 0 and m is None:
            pricing_issues.append(f"{label}: margin% not set.")
            warn(f"{key}_margin_pct", f"{label} line needs its own margin%.")
        amount = cost * (1 + (m or 0) / 100)
        service_lines[key] = {"cost": _round(cost), "auto": _round(auto_cost), "amount": _round(amount), "gst_pct": g, "margin_pct": m,
                              "gst_amount": _round(amount * (g or 0) / 100), "gst_missing": g is None, "margin_missing": m is None}
    bos_cost = sum(l["amount"] for l in service_lines.values())

    total_cost = _round(panel_cost + inverter_cost + battery_cost + bos_cost) if kw > 0 else 0
    total_gst = (panel_cost * (panel_gst or 0) / 100 + inverter_cost * (inverter_gst or 0) / 100 + battery_cost * (battery_gst or 0) / 100
                 + sum(l["gst_amount"] for l in service_lines.values())) if kw > 0 else 0
    itemised_total, itemised_gst = total_cost, _round(total_gst)
    from pricing_slabs import price_for  # noqa: E402  (pure helper, no db)
    slab = price_for(slab_doc, kw) if kw > 0 else None
    pricing_source = "itemised"
    if slab and (inputs.get("pricing_mode") == "slab"):
        pricing_source = "slab"
        total_cost = slab["total"]
        total_gst = slab["gst_amount"] or 0
        pricing_issues = [f"Slab rate for {slab['category']} has no GST%. Set it in Price list → Packages."] if slab["gst_missing"] else []
    total_incl_gst = total_cost + total_gst
    subsidy = max(_num(inputs.get("subsidy")), 0)
    home_on_grid = customer_type == "residential" and grid_tied and kw > 0
    subsidy_ref = pm_surya_ghar_reference(kw, config) if home_on_grid else 0
    if subsidy > total_incl_gst > 0:
        warn("subsidy", f"Subsidy ₹{inr(subsidy)} is more than the price ₹{inr(total_incl_gst)}. Check the amount.")
    elif subsidy > 0 and home_on_grid and subsidy > subsidy_ref:
        warn("subsidy", f"PM Surya Ghar pays ₹{inr(subsidy_ref)} for {kw:g} kW: ₹{inr(subsidy)} is more than that.")
    elif subsidy > 0 and customer_type != "residential":
        warn("subsidy", "PM Surya Ghar is only for homes. Check this customer gets a subsidy.")
    if subsidy > 0 and home_on_grid and looks_non_dcr(panel):
        warn("subsidy", f"'{panel.get('name')}' looks like a non-DCR panel. PM Surya Ghar pays only for DCR (made-in-India cell) panels.")
    net_cost = max(total_incl_gst - subsidy, 0)

    # ── Generation & savings ─────────────────────────────────────────
    annual_gen = kw * sy * 365
    monthly_gen = annual_gen / 12
    offset_units = min(monthly_gen, units) if units > 0 else monthly_gen
    export_units = max(monthly_gen - units, 0) if (units > 0 and grid_tied) else 0
    energy_saving = offset_units * tariff
    export_income = export_units * export_rate
    network_monthly = (kw * network_charge if network_basis == "per_kw_month" else monthly_gen * network_charge) if kw > 0 else 0
    monthly_saving = energy_saving + export_income - network_monthly
    annual_saving = monthly_saving * 12
    payback_years = _round(net_cost / annual_saving, 1) if (annual_saving > 0 and net_cost > 0) else (0 if net_cost == 0 and annual_saving > 0 else None)
    if units > 0 and monthly_gen > units * 1.25:
        if export_rate > 0:
            warn("system_size_kw", f"System makes ~{monthly_gen:,.0f} units/month but the customer uses {units:,.0f}. The extra ~{export_units:,.0f} units are sold to the grid at ₹{export_rate:g}/unit.")
        else:
            warn("system_size_kw", f"System makes ~{monthly_gen:,.0f} units/month but the customer uses {units:,.0f}. Savings are capped at what they use.")
    if kw > 0 and monthly_saving <= 0 < network_monthly:
        warn("network_charge", f"The network charge (₹{network_monthly:,.0f}/month) wipes out the saving. Check the rate.")

    life = int(_num(config.get("system_life_years"), 25)) or 25
    deg = _num(config.get("panel_degradation_pct_per_year"), 0.7) / 100
    monthly_bill_now = units * tariff if units > 0 else bill
    yearly = []
    cum_without = 0.0
    cum_with = float(net_cost)
    lifetime_savings = 0.0
    for y in range(1, life + 1):
        factor = (1 - deg) ** (y - 1)
        saving_y = annual_saving * factor
        lifetime_savings += saving_y
        cum_without += monthly_bill_now * 12
        cum_with += max(monthly_bill_now * 12 - saving_y, 0)
        yearly.append({"year": y, "without_solar": _round(cum_without), "with_solar": _round(cum_with)})

    return {
        "system_type": system_type,
        "customer_type": customer_type,
        "tariff_per_unit": tariff,
        "specific_yield": sy,
        "monthly_eb_units": _round(units),
        "units_source": units_source,
        "daily_units": _round(daily_units, 2),
        "system_size_kw_auto": kw_auto,
        "system_size_kw": kw,
        "roof_cap_kw": roof_cap_kw,
        "panel_wattage_w": panel_w or None,
        "panel_count_auto": panel_count_auto,
        "panel_count": panel_count,
        "inverter_rated_kw": inverter_kw or None,
        "backup_hours": backup_hours if needs_battery else None,
        "battery_kwh_needed": battery_kwh_needed if needs_battery else None,
        "battery_unit_kwh": battery_unit_kwh if needs_battery else None,
        "battery_count_auto": battery_count_auto,
        "battery_count": battery_count,
        "lines": {
            "panels": {"amount": _round(panel_cost), "benchmark": panel_benchmark, "excluded": panel_off, "custom": bool((panel or {}).get("custom")), "unit_price": _round(panel_sell, 2) if panel else None,
                       "gst_pct": panel_gst, "margin_pct": panel_margin, "gst_amount": _round(panel_cost * (panel_gst or 0) / 100)},
            "inverter": {"amount": _round(inverter_cost), "benchmark": inverter_benchmark, "excluded": inverter_off, "custom": bool((inverter or {}).get("custom")), "unit_price": _round(inverter_sell, 2) if inverter else None,
                         "gst_pct": inverter_gst, "margin_pct": inverter_margin, "gst_amount": _round(inverter_cost * (inverter_gst or 0) / 100)},
            "battery": {"amount": _round(battery_cost), "benchmark": battery_benchmark, "unit_price": _round(battery_sell, 2) if battery else None,
                        "gst_pct": battery_gst, "margin_pct": battery_margin, "gst_amount": _round(battery_cost * (battery_gst or 0) / 100)} if needs_battery else None,
            "structure": service_lines["structure"],
            "cabling": service_lines["cabling"],
            "installation": service_lines["installation"],
            "bos": {"amount": _round(bos_cost), "auto": _round(bos_auto)},
        },
        "total_cost": total_cost,
        "total_gst": _round(total_gst),
        "total_incl_gst": _round(total_incl_gst),
        "pricing_source": pricing_source,
        "slab": slab,
        "itemised_total": itemised_total,
        "itemised_gst": itemised_gst,
        "pricing_issues": pricing_issues,
        "subsidy": _round(subsidy),
        "subsidy_reference": subsidy_ref,
        "net_cost": _round(net_cost),
        "annual_generation_units": _round(annual_gen),
        "monthly_generation_units": _round(monthly_gen),
        "monthly_bill_now": _round(monthly_bill_now),
        "billing_cycle": billing_cycle,
        "period_months": period,
        "bill_units": _round(units * period),
        "bill_now_per_period": _round(monthly_bill_now * period),
        "saving_per_period": _round(monthly_saving * period),
        "energy_saving_monthly": _round(energy_saving),
        "export_units_monthly": _round(export_units),
        "export_rate": export_rate,
        "export_income_monthly": _round(export_income),
        "network_charge": network_charge,
        "network_charge_basis": network_basis,
        "network_charge_monthly": _round(network_monthly),
        "monthly_saving": _round(monthly_saving),
        "annual_saving": _round(annual_saving),
        "payback_years": payback_years,
        "lifetime_savings": _round(lifetime_savings),
        "roi_pct": _round(annual_saving / net_cost * 100, 1) if net_cost > 0 else None,
        "yearly": yearly,
        "warnings": warnings,
    }


class QuickCalcRequest(BaseModel):
    system_type: str = "on-grid"
    customer_type: Optional[str] = "residential"
    monthly_eb_bill: Optional[float] = None
    monthly_eb_units: Optional[float] = None
    tariff_per_unit: Optional[float] = None
    billing_cycle: Optional[str] = "monthly"          # "monthly" | "bimonthly" — bill/units above are per bill
    export_rate: Optional[float] = None               # ₹/unit the DISCOM pays for surplus units (feed-in)
    network_charge: Optional[float] = None            # ₹ — see network_charge_basis
    network_charge_basis: Optional[str] = "per_unit"  # "per_unit" (of solar generated) | "per_kw_month"
    roof_area_sqft: Optional[float] = None
    backup_hours: Optional[float] = None
    subsidy: Optional[float] = 0
    panel_item_id: Optional[str] = None
    inverter_item_id: Optional[str] = None
    battery_item_id: Optional[str] = None
    panel_mode: Optional[str] = "inventory"           # inventory | custom (typed in, not in Inventory) | none (not in this job)
    inverter_mode: Optional[str] = "inventory"
    panel_custom: Optional[Dict[str, Any]] = None     # {name, wattage, unit_price, gst_percentage}
    inverter_custom: Optional[Dict[str, Any]] = None  # {name, rated_kw, unit_price, gst_percentage}
    pricing_mode: Optional[str] = "itemised"
    overrides: Dict[str, Any] = {}


def custom_item(c: Optional[Dict[str, Any]], kind: str) -> Optional[Dict[str, Any]]:
    """A panel / inverter typed in on the quote (not in Inventory): priced at what was entered, margin 0. Mirrors solarCalc.customItem."""
    if not c or not (_num(c.get("unit_price")) > 0):
        return None
    return {"custom": True, "name": (str(c.get("name") or "").strip() or ("Solar panel" if kind == "panel" else "Inverter")),
            "unit_price": _num(c.get("unit_price")), "gst_percentage": _pct(c.get("gst_percentage")), "margin_pct": 0,
            "specs": {"wattage": _num(c.get("wattage"))} if kind == "panel" else {"rated_kw": _num(c.get("rated_kw"))}}


def create_router(db, get_current_user, get_calc_config):
    router = APIRouter()

    async def _item(item_id: Optional[str]):
        if not item_id or not ObjectId.is_valid(item_id):
            return None
        doc = await db.inventory_items.find_one({"_id": ObjectId(item_id)})
        return doc

    @router.post("/calculate/quick")
    async def quick_calc(payload: QuickCalcRequest, request: Request):
        await get_current_user(request)
        if payload.system_type not in GRID_TYPES:
            return {"error": f"system_type must be one of {list(GRID_TYPES)}. Solar pumps use /calculate/solution"}
        config = await get_calc_config()
        panel, inverter, battery = await _item(payload.panel_item_id), await _item(payload.inverter_item_id), await _item(payload.battery_item_id)
        if payload.panel_mode == "custom":
            panel = custom_item(payload.panel_custom, "panel")
        if payload.inverter_mode == "custom":
            inverter = custom_item(payload.inverter_custom, "inverter")
        slab_doc = await db.pricing_slabs.find_one({"category": payload.system_type, "active": {"$ne": False}})
        return compute_quick(payload.model_dump(), config, panel, inverter, battery, slab_doc)

    @router.get("/company/sales-stats")
    async def sales_stats(request: Request):
        """Real cumulative figures for the 'Why us' block on quotations — never placeholders."""
        await get_current_user(request)
        count, kwp = 0, 0.0
        async for p in db.projects.find({"status": "completed", "deleted_at": {"$exists": False}}, FIELDS):
            count += 1
            kwp += project_kw(p)
        cp = await company_of(db)
        founded = cp.get("founded_year")
        from datetime import datetime, timezone
        years = (datetime.now(timezone.utc).year - int(founded)) if founded else None
        return {"installations_completed": count, "kwp_installed": _round(kwp, 1), "years_in_business": years}

    return router
