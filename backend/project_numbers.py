"""One definition of a solar project's numbers. Every screen, report, invoice and commission uses these.

  price     = cost_estimation.payable_total — what the customer pays Sensoper, incl. GST. A PM Surya Ghar subsidy is NOT taken
              off it: the government pays that into the customer's own bank account after commissioning, so Sensoper bills
              and collects the full price. (Older screens used total_cost, the customer's cost after subsidy, as revenue —
              a 3 kW home counted ₹78,000 too little.)
  net cost  = cost_estimation.total_cost    — what it costs the customer once the subsidy has arrived
  taxable   = cost_estimation.taxable_total — the price before GST
  profit    = selling price − cost, only on the lines whose cost is known; the rest is reported as "cost not known"
  won day   = the day it was first approved. Later edits and re-approvals don't move it to another month.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from dates import ist_day

WON = ("approved", "completed")
SYSTEM_LINES = ("panels", "inverter", "battery", "structure", "cabling", "installation")


def _f(v) -> float:
    try:
        x = float(v or 0)
        return x if x == x and abs(x) != float("inf") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _ce(p: Dict[str, Any]) -> Dict[str, Any]:
    return p.get("cost_estimation") or {}


# ───────────── price ─────────────
def price_of(ce: Dict[str, Any]) -> float:
    """The full price incl. GST from a stored cost estimation. Estimates saved before `payable_total` existed: the price
    after subsidy plus the subsidy (that keeps the cash rounding); the oldest ones only have a total, before subsidy."""
    if ce.get("payable_total") is not None:
        return round(_f(ce["payable_total"]), 2)
    if ce.get("gross_total") is not None:
        return round(_f(ce.get("total_cost")) + _f(ce.get("subsidy")), 2)
    return round(_f(ce.get("total_cost")), 2)


def project_price(p: Dict[str, Any]) -> float:
    return price_of(_ce(p))


def project_subsidy(p: Dict[str, Any]) -> float:
    return _f(_ce(p).get("subsidy"))


def project_net_cost(p: Dict[str, Any]) -> float:
    """What it costs the customer after the subsidy."""
    return round(max(project_price(p) - project_subsidy(p), 0), 2)


def subsidy_paid_to_us(p: Dict[str, Any]) -> bool:
    """PM-KUSUM and state pump schemes pay their share to the company that installs the pump, so the farmer owes only the
    rest. PM Surya Ghar pays the customer. The project can say otherwise (subsidy_paid_to: "company" / "customer")."""
    to = p.get("subsidy_paid_to")
    if to in ("company", "customer"):
        return to == "company"
    return project_subsidy(p) > 0 and project_system_type(p) == "solar-pump"


def project_taxable(p: Dict[str, Any]) -> float:
    """The price before GST."""
    ce = _ce(p)
    if ce.get("taxable_total") is not None:
        return _f(ce["taxable_total"])
    return fill_missing(ce)["taxable_total"] if ce else 0.0


# ───────────── profit ─────────────
def system_profit(ce: Dict[str, Any], package: Optional[bool] = None) -> Dict[str, float]:
    """The calculator's lines: what they sell for, what they cost, and how much of the price has no known cost.

    A line's cost is known when it carries `cost` (service rates) or a margin % (stock items sell at cost + margin).
    Market-rate lines have neither. When the system is sold at a package price (slab rate), the price isn't the sum of the
    lines, so the profit is the package price less the lines' cost — and unknown if any line's cost is. `package` says
    whether it was; None works it out from what the estimate holds."""
    price = _f(ce.get("system_cost"))
    if price <= 0:
        return {"profit": 0.0, "known": 0.0, "unknown": 0.0}
    lines = ce.get("system_lines")
    known = cost = unknown = 0.0
    for key in SYSTEM_LINES:
        ln = (lines or {}).get(key) if isinstance(lines, dict) else None
        if not isinstance(ln, dict) or ln.get("excluded"):
            continue
        amt = _f(ln.get("amount"))
        if amt <= 0:
            continue
        m = ln.get("margin_pct")
        if ln.get("benchmark"):
            unknown += amt
        elif ln.get("cost") is not None:
            known, cost = known + amt, cost + _f(ln.get("cost"))
        elif m not in (None, "") and _f(m) > -100:
            known, cost = known + amt, cost + amt / (1 + _f(m) / 100)
        else:
            unknown += amt
    listed = known + unknown
    if listed <= 0:
        return {"profit": 0.0, "known": 0.0, "unknown": round(price, 2)}
    gap = price - listed
    if abs(gap) > max(1.0, price * 0.001):          # the price isn't the sum of the lines
        if package is None:
            package = bool(ce["system_package"]) if "system_package" in ce else unknown == 0
        if package:
            if unknown > 0:
                return {"profit": 0.0, "known": 0.0, "unknown": round(price, 2)}
            return {"profit": round(price - cost, 2), "known": round(price, 2), "unknown": 0.0}
        if gap > 0:                                 # part of the price isn't on any line
            unknown += gap
    return {"profit": round(known - cost, 2), "known": round(known, 2), "unknown": round(unknown, 2)}


def system_margin(ce: Dict[str, Any]) -> float:
    return system_profit(ce)["profit"]


def estimate_profit(ce: Dict[str, Any], package: Optional[bool] = None) -> Dict[str, float]:
    """profit, the price before GST it was made on (`known`), and the price before GST with no known cost (`unknown`)."""
    out = system_profit(ce, package)
    for it in ce.get("items_breakdown") or []:
        cost, margin = _f(it.get("amount")), _f(it.get("margin_amount"))
        if cost > 0 and it.get("margin_percentage") is not None:
            out["profit"] += margin
            out["known"] += cost + margin
        else:
            out["unknown"] += cost + margin
    for c in ce.get("manual_costs") or []:
        cost, margin = _f(c.get("amount")), _f(c.get("margin_amount"))
        if c.get("margin_pct") is not None:
            out["profit"] += margin
            out["known"] += cost + margin
        else:
            out["unknown"] += cost + margin
    return {k: round(v, 2) for k, v in out.items()}


def project_profit(p: Dict[str, Any]) -> Dict[str, float]:
    return estimate_profit(_ce(p), True if package_price(p) else None)


def project_margin(p: Dict[str, Any]) -> float:
    return project_profit(p)["profit"]


def margin_pct(profit: float, known: float) -> Optional[float]:
    """Profit as a % of the sales it was made on (before GST); None when no cost is known."""
    return round(profit / known * 100, 1) if known > 0 else None


def fill_missing(ce: Dict[str, Any]) -> Dict[str, Any]:
    """The shared money fields for an estimation saved before they existed."""
    ce = dict(ce or {})
    gross = ce.get("gross_total")
    if "taxable_total" not in ce:
        ce["taxable_total"] = round(_f(gross) - _f(ce.get("total_gst")), 2) if gross is not None else round(_f(ce.get("subtotal")) + _f(ce.get("total_margin")), 2)
    ce["payable_total"] = price_of(ce)
    ce["system_margin"] = system_margin(ce)
    ce["margin_total"] = estimate_profit(ce)["profit"]
    return ce


# ───────────── what must be right before a quotation is approved or invoiced ─────────────
def package_price(p: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The slab-rate package the solar system was sold at ({gst_pct, rate_per_unit, unit, value}), or None when it was priced
    line by line."""
    ce = _ce(p)
    if "system_package" in ce:
        return ce["system_package"]
    quick = (((p.get("custom_fields") or {}).get("proposed_solution") or {}).get("_quick")) or {}
    return dict(quick["slab"]) if quick.get("pricing_source") == "slab" and isinstance(quick.get("slab"), dict) else None


def price_problems(p: Dict[str, Any]) -> List[str]:
    """Plain sentences for whoever approves: no price, or a line without a GST rate (it would be billed with no GST)."""
    ce = _ce(p)
    out = []
    if price_of(ce) <= 0:
        out.append("The quotation has no price yet.")
    package = package_price(p)
    if package:
        if package.get("gst_pct") is None:
            out.append("The package rate has no GST %. Set it in Price list → Packages, then open this quotation's calculator and save.")
    elif _f(ce.get("system_cost")) > 0:
        lines = ce.get("system_lines") if isinstance(ce.get("system_lines"), dict) else {}
        missing = [k for k in SYSTEM_LINES if isinstance(lines.get(k), dict) and not lines[k].get("excluded") and _f(lines[k].get("amount")) > 0
                   and lines[k].get("gst_pct") in (None, "")]
        if missing:
            out.append(f"GST % is not set for {_list(missing)} in the solar system.")
        elif not lines and _f(ce.get("system_gst")) <= 0:
            out.append("The solar system has no GST. Open the calculator and save it again.")
    no_gst = [str(i.get("name") or "an item") for i in ce.get("items_breakdown") or [] if i.get("gst_percentage") is None]
    no_gst += [str(c.get("description") or "a charge") for c in ce.get("manual_costs") or [] if c.get("gst_pct") is None]
    if no_gst:
        out.append(f"GST % is not set for {_list(no_gst[:4])}{' and more' if len(no_gst) > 4 else ''}.")
    return out


def _list(xs: List[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


# ───────────── size and type ─────────────
def project_kw(p: Dict[str, Any]) -> float:
    """System size in kW, from wherever this project's generation of the form kept it (newest first)."""
    ps = ((p.get("custom_fields") or {}).get("proposed_solution") or {})
    sizing = ((p.get("solar_report") or {}).get("sizing") or {})
    ce, ss = _ce(p), p.get("solar_system") or {}
    for v in (ps.get("system_size_kw"), ce.get("system_size_kw"), sizing.get("kwp_recommended"), ce.get("total_capacity_kw"),
              ss.get("system_size_kw"), ss.get("capacity_kw")):
        if _f(v) > 0:
            return _f(v)
    return 0.0


UNITS_PER_KW_DAY = 4.4          # what 1 kW makes a day in Tamil Nadu, over a year


def annual_units(p: Dict[str, Any]) -> float:
    """The units this plant should make in a year: what the quotation promised, else its size x 4.4 units a day."""
    ps = ((p.get("custom_fields") or {}).get("proposed_solution") or {})
    return _f((ps.get("_quick") or {}).get("annual_generation_units")) or _f((ps.get("_derived") or {}).get("annual_generation_units")) or round(project_kw(p) * UNITS_PER_KW_DAY * 365)


def project_system_type(p: Dict[str, Any]) -> str:
    """on-grid / off-grid / hybrid / solar-pump … as recorded on the project (older projects keep it under solar_system)."""
    ps = ((p.get("custom_fields") or {}).get("proposed_solution") or {})
    return str(ps.get("system_type") or (p.get("solar_system") or {}).get("system_type") or "on-grid").lower()


# ───────────── dates ─────────────
def is_won(p: Dict[str, Any]) -> bool:
    return p.get("status") in WON


def won_day(p: Dict[str, Any]) -> str:
    """The day the customer's order was won: the first approval. `updated_at` is never used — any later edit would move the
    sale into another month."""
    return ist_day(p.get("won_at") or p.get("approved_at") or (p.get("completed_at") if p.get("status") == "completed" else None)
                   or p.get("submitted_at") or p.get("created_at"))


def installed_day(p: Dict[str, Any]) -> str:
    """The day a finished plant started: its commissioning date, else the day it was marked completed."""
    if p.get("status") != "completed":
        return ""
    return ist_day(p.get("commissioning_date") or p.get("completed_at") or p.get("installation_date")) or won_day(p)


# the project fields the numbers above read (for a lean Mongo projection)
FIELDS = {"status": 1, "won_at": 1, "approved_at": 1, "completed_at": 1, "submitted_at": 1, "created_at": 1, "commissioning_date": 1, "installation_date": 1,
          "cost_estimation": 1, "custom_fields.proposed_solution.system_size_kw": 1, "custom_fields.proposed_solution.system_type": 1,
          "solar_report.sizing": 1, "solar_system": 1, "subsidy_paid_to": 1, "location_id": 1, "location": 1, "created_by": 1, "created_by_name": 1,
          "sales_owner_id": 1, "customer": 1, "reference_number": 1, "invoice_date": 1, "invoice_number": 1}
