"""Subsidy calculators — PM Surya Ghar (rooftop) + PM-KUSUM (pump)."""
from __future__ import annotations
from typing import Dict, Optional
from .base import num


# PM Surya Ghar for homes (MNRE operational guidelines): ₹30,000 a kW up to 2 kW, ₹18,000 for the third kW, at most ₹78,000.
# Part of a kW counts in proportion: 1.5 kW → ₹45,000, 2.5 kW → ₹69,000. The government pays it into the customer's bank
# account after commissioning; it never reduces what the customer pays the installer.
SURYA_GHAR_STEPS = [{"upto_kw": 1, "amount": 30000}, {"upto_kw": 2, "amount": 60000}, {"upto_kw": 3, "amount": 78000}]


def surya_ghar_amount(kw: float, config: Optional[Dict] = None) -> int:
    """The subsidy for a system size. The configured table gives the amount at whole sizes; sizes between two rows are
    worked out in proportion (they used to drop to the row below, so 2.5 kW got the 2 kW amount)."""
    kw = max(0.0, num(kw))
    cfg = (config or {}).get("pm_surya_ghar") or {}
    points = sorted(((num(s.get("upto_kw")), num(s.get("amount"))) for s in cfg.get("slabs") or SURYA_GHAR_STEPS), key=lambda x: x[0])
    amount, last_kw, last_amt = 0.0, 0.0, 0.0
    for size, amt in points:
        if kw >= size:
            amount = amt
        elif size > last_kw:
            amount = last_amt + (amt - last_amt) * (kw - last_kw) / (size - last_kw)
            break
        last_kw, last_amt = size, amt
    return round(min(amount, num(cfg.get("cap"), 78000)))


def pm_surya_ghar_subsidy(system_size_kw: float, category: str = "Domestic",
                          system_type: str = "on-grid", config: Optional[Dict] = None) -> Dict:
    """PM Surya Ghar: Muft Bijli Yojana — homes with a grid-connected system only."""
    kw = max(0, num(system_size_kw))
    if system_type not in ("on-grid", "hybrid") or category != "Domestic" or kw <= 0:
        return {"amount": 0, "eligible": False, "reason": "Not eligible (only homes with a grid-connected system)"}
    cap = num(((config or {}).get("pm_surya_ghar") or {}).get("cap"), 78000)
    return {"amount": surya_ghar_amount(kw, config), "eligible": True, "cap": cap}


def pm_kusum_subsidy(pump_kw: float, component: str = "B",
                     central_share_pct: float = 30, state_share_pct: float = 30,
                     farmer_share_pct: float = 40, config: Optional[Dict] = None) -> Dict:
    """PM-KUSUM component B (standalone off-grid solar pump) or C (grid-connected).

    Standard funding pattern: 30% central + 30% state + 40% farmer (adjustable).
    Config may override with region-specific splits. Amount is calculated on the
    benchmark cost per kW published by MNRE.
    """
    kw = max(0, num(pump_kw))
    if kw <= 0:
        return {"amount": 0, "eligible": False, "reason": "Invalid pump size"}

    cfg = (config or {}).get("pm_kusum", {}) or {}
    # MNRE benchmark ~ ₹40k / kW for solar pumps
    per_kw = num(cfg.get("benchmark_per_kw", 40000), 40000)

    total_benchmark = kw * per_kw
    central = total_benchmark * num(central_share_pct, 30) / 100
    state = total_benchmark * num(state_share_pct, 30) / 100
    farmer = total_benchmark * num(farmer_share_pct, 40) / 100

    return {
        "amount": round(central + state),
        "eligible": True,
        "component": component,
        "benchmark_cost": round(total_benchmark),
        "central_share": round(central),
        "state_share": round(state),
        "farmer_share": round(farmer),
    }
