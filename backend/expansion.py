"""Expansion Module — Where should we open the next branch?

Reads project + credit + inventory + return data, aggregates per district,
scores each district on 7 admin-weightable parts, and returns a
0-100 composite plus a break-even simulator.

Score >= min-samples-threshold or is greyed out. This is deliberate — a
district with 3 projects should never look like an opportunity.
"""
from __future__ import annotations
import math
from collections import defaultdict

from business_numbers import win_rate
from dates import add_months, ist_day, now_iso, today_ist
from money import customer_key
from project_numbers import _f, is_won, margin_pct, project_kw, project_price, project_profit, project_system_type, won_day


DEFAULT_EXPANSION_CONFIG = {
    "_id": "singleton",
    "weights": {
        "demand_density": 20,
        "revenue_contribution": 15,
        "growth_momentum": 15,
        "margin_quality": 15,
        "service_burden": 10,
        "travel_cost_drag": 10,
        "payment_health": 10,
    },
    "thresholds": {
        "minimum_projects_for_score": 10,
        "default_branch_monthly_cost": 250000,
        "default_setup_capex": 1500000,
        "target_margin_pct": 20,
        "distance_per_km_cost": 50,
    },
    "bands": {"strong": 80, "watch": 60, "serve": 40},
}


def _clip(x, lo=0, hi=100):
    try: return max(lo, min(hi, float(x)))
    except Exception: return lo


_STATE_ALIASES = {"tn": "Tamil Nadu", "t n": "Tamil Nadu", "tamilnadu": "Tamil Nadu", "tamil nadu": "Tamil Nadu", "kl": "Kerala", "ka": "Karnataka",
                  "ap": "Andhra Pradesh", "ts": "Telangana", "py": "Puducherry", "pondicherry": "Puducherry"}


def _state(v) -> str:
    """One spelling per state, so "TN", "Tamilnadu" and "Tamil Nadu" are one row."""
    t = " ".join(str(v or "").replace(".", " ").split())
    return _STATE_ALIASES.get(t.lower(), t.title() if t.islower() or t.isupper() else t)


def _place(v) -> str:
    t = " ".join(str(v or "").split())
    return t.title() if t.islower() or t.isupper() else t


def _dist_km(a, b):
    """Straight-line distance between two records with latitude and longitude; None when either has no position."""
    try:
        lat1, lon1, lat2, lon2 = (math.radians(float(v)) for v in (a["latitude"], a["longitude"], b["latitude"], b["longitude"]))
    except (KeyError, TypeError, ValueError):
        return None
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def _nearest(district, projects, branches):
    """Km to the nearest branch: 0 with one in the district, else from the site positions; None when no position is known."""
    if any(_place(b.get("district")).lower() == district.lower() for b in branches if b.get("district")):
        return 0.0
    sites = [p.get("location") or {} for p in projects if (p.get("location") or {}).get("latitude")]
    found = [d for site in sites[:20] for b in branches if (d := _dist_km(site, b)) is not None]
    return min(found) if found else None


def compute_district_scores(projects, dues, brand_returns, branches, config, leads=(), start=None, today=None):
    """Districts scored 0–100 from their own work. `projects` count from `start` (a won order by the day it was won, others by the
    day they were made); `dues` are money.dues() rows; `branches` the company's locations. A part with nothing to go on is left
    out of a district's score, and a district with too few projects is marked as a weak sample. Sites without a district can't be
    placed, so they are only counted."""
    today = today or today_ist()
    weights = {**DEFAULT_EXPANSION_CONFIG["weights"], **(config.get("weights") or {})}
    limits = {**DEFAULT_EXPANSION_CONFIG["thresholds"], **(config.get("thresholds") or {})}
    bands = {**DEFAULT_EXPANSION_CONFIG["bands"], **(config.get("bands") or {})}

    def day_of(p):
        return won_day(p) if is_won(p) else ist_day(p.get("created_at"))

    groups, lost_places = defaultdict(list), 0
    for p in projects:
        if p.get("status") == "deleted" or (start and day_of(p) < start):
            continue
        loc = p.get("location") or {}
        district = _place(loc.get("district"))
        if not district:
            lost_places += 1
            continue
        groups[(district, _state(loc.get("state")))].append(p)

    due_by_project = {r["id"]: r for r in dues if r.get("type") == "project"}
    due_by_customer = defaultdict(list)
    for r in dues:
        if r.get("type") != "project" and not r.get("running"):
            due_by_customer[customer_key(r.get("customer"), r.get("phone"))].append(r)
    back = defaultdict(int)
    for r in brand_returns:
        back[str(r.get("project_id") or "")] += 1
    enquiries = defaultdict(int)
    for x in leads:
        if x.get("district") and (not start or ist_day(x.get("created_at")) >= start):
            enquiries[_place(x["district"]).lower()] += 1

    everything = [p for ps in groups.values() for p in ps]
    all_won = [p for p in everything if is_won(p)]
    revenue_all, profit_all = sum(project_price(p) for p in all_won), [project_profit(p) for p in all_won]
    company_margin = margin_pct(sum(x["profit"] for x in profit_all), sum(x["known"] for x in profit_all))
    half, year = add_months(today, -6).isoformat(), add_months(today, -12).isoformat()

    out = []
    for (district, state), ps in groups.items():
        won = [p for p in ps if is_won(p)]
        done = [p for p in ps if p.get("status") == "completed"]
        lost = sum(1 for p in ps if p.get("status") == "rejected")
        revenue = sum(project_price(p) for p in won)
        profits = [project_profit(p) for p in won]
        margin = margin_pct(sum(x["profit"] for x in profits), sum(x["known"] for x in profits))
        recent = sum(project_price(p) for p in won if won_day(p) >= half)
        earlier = sum(project_price(p) for p in won if year <= won_day(p) < half)
        growth = (recent - earlier) / earlier * 100 if earlier else None
        returns = sum(back[str(p.get("_id") or p.get("id"))] for p in ps)
        rows = [due_by_project[str(p.get("_id") or p.get("id"))] for p in won if str(p.get("_id") or p.get("id")) in due_by_project]
        rows += [r for k in {customer_key((p.get("customer") or {}).get("name"), (p.get("customer") or {}).get("phone")) for p in ps} for r in due_by_customer.get(k, [])]
        owed = sum(r["balance"] for r in rows if not r.get("running"))
        late = sum(r["balance"] for r in rows if r.get("overdue_days", 0) > 0)
        overdue = late / owed * 100 if owed else 0.0 if won else None
        km = _nearest(district, ps, branches)
        share = len(ps) / len(everything) * 100
        parts = [("Share of our projects", "demand_density", _clip(share * 5)),                                # a fifth of all the work = 100
                 ("Share of our sales", "revenue_contribution", _clip(revenue / revenue_all * 500) if revenue_all else None),
                 ("Growth in six months", "growth_momentum", _clip(50 + growth * 2) if growth is not None else None),
                 ("Margin against the company's", "margin_quality", _clip(margin / company_margin * 90) if margin is not None and company_margin and company_margin > 0 else None),
                 ("Few goods sent back", "service_burden", _clip(100 - returns / len(ps) * 1000) if won else None),
                 ("Distance from our nearest branch", "travel_cost_drag", _clip(km / 1.5) if km is not None else None),   # 150 km away = 100: the further, the more a branch there saves
                 ("Customers pay on time", "payment_health", _clip(100 - overdue * 3) if overdue is not None else None)]
        used = [(k, v) for _, k, v in parts if v is not None and weights.get(k, 0) > 0]
        score = round(sum(v * weights[k] for k, v in used) / sum(weights[k] for k, _ in used), 1) if used else 0.0
        band, verdict = next(((b, v) for b, v in (("strong", "Strong case for a branch."), ("watch", "Promising. Look at what is weak below."),
                                                  ("serve", "Not yet. Serve it from the branch we have.")) if score >= bands[b]), ("no_case", "No case for a branch now."))
        here = km == 0.0
        if here:            # the question is where to open the next one
            band, verdict = "here", "We already have a branch here."
        kinds = defaultdict(lambda: {"kwp": 0.0, "count": 0, "revenue": 0.0})
        for p in won:
            k = kinds[project_system_type(p)]
            k["kwp"] += project_kw(p)
            k["count"] += 1
            k["revenue"] += project_price(p)
        customers = defaultdict(int)
        for p in ps:
            customers[(p.get("customer") or {}).get("customer_type") or "residential"] += 1

        def kw(rows_, pump=False):
            return round(sum(project_kw(p) for p in rows_ if (project_system_type(p) == "solar-pump") == pump), 2)
        installed, quoted = kw(done), kw([p for p in ps if p.get("status") != "draft"])
        out.append({
            "district": district, "state": state, "score": score, "band": band, "verdict": verdict,
            "has_branch": here, "confidence_low": len(ps) < limits["minimum_projects_for_score"], "sample_size": len(ps),
            "metrics": {
                "projects": len(ps), "enquiries": len(ps) + enquiries[district.lower()], "leads": enquiries[district.lower()], "quotes": sum(1 for p in ps if p.get("status") != "draft"), "wins": len(won), "completed": len(done),
                "revenue": round(revenue), "margin_pct": margin, "avg_ticket": round(revenue / len(won)) if won else 0, "conversion_rate_pct": win_rate(len(won), lost),
                "growth_6m_pct": round(growth, 1) if growth is not None else None, "nearest_branch_km": round(km, 1) if km is not None else None, "overdue_pct": round(overdue, 1) if overdue is not None else None,
                "returns": returns, "kwp_installed": installed, "kwp_quoted": quoted, "kwp_pipeline": kw([p for p in ps if p.get("status") == "approved"]),
                "hp_pump": round(sum(_f(((p.get("custom_fields") or {}).get("proposed_solution") or {}).get("pump_hp")) for p in done if project_system_type(p) == "solar-pump"), 2),
                "capacity_conversion_pct": round(installed / quoted * 100, 1) if quoted else 0, "avg_system_kw": round(installed / len(done), 2) if done else 0,
            },
            "by_system_type": {k: {"kwp": round(v["kwp"], 2), "count": v["count"], "revenue": round(v["revenue"])} for k, v in kinds.items()},
            "by_customer_type": dict(customers),
            "components": [{"name": n, "score": round(v, 1) if v is not None else None, "weight": weights.get(k, 0)} for n, k, v in parts],
        })
    out.sort(key=lambda x: (not x["has_branch"], not x["confidence_low"], x["score"]), reverse=True)          # places we could go to first
    mix = defaultdict(lambda: {"kwp": 0.0, "count": 0, "revenue": 0.0})
    for r in out:
        for k, v in r["by_system_type"].items():
            for f in ("kwp", "count", "revenue"):
                mix[k][f] += v[f]
    return {
        "generated_at": now_iso(), "period_start": start, "period_end": today.isoformat(),
        "min_projects_for_score": limits["minimum_projects_for_score"], "company_avg_margin_pct": company_margin, "districts": out, "without_district": lost_places,
        "totals": {"revenue_all_districts": round(revenue_all), "projects_all_districts": len(everything), "kwp_installed_all": round(sum(r["metrics"]["kwp_installed"] for r in out), 2),
                   "hp_pump_all": round(sum(r["metrics"]["hp_pump"] for r in out), 2)},
        "system_type_mix": {k: {"kwp": round(v["kwp"], 2), "count": v["count"], "revenue": round(v["revenue"])} for k, v in mix.items()},
    }


def simulate_breakeven(monthly_run_rate, target_margin_pct, monthly_branch_cost,
                       setup_capex, current_monthly_projects, current_avg_ticket):
    """Given branch economics + current district run-rate, compute how long to break even.

    All args are numbers. Returns { projects_per_month_needed, revenue_per_month_needed,
    months_to_breakeven, gap_projects_per_month }.
    """
    target_margin_pct = target_margin_pct or 20
    monthly_margin_needed = monthly_branch_cost or 0
    revenue_needed = monthly_margin_needed / (target_margin_pct / 100) if target_margin_pct > 0 else 0
    avg_ticket = current_avg_ticket or 300000
    projects_needed = revenue_needed / avg_ticket if avg_ticket > 0 else 0
    monthly_margin_now = (monthly_run_rate or 0) * (target_margin_pct / 100)
    surplus = monthly_margin_now - monthly_margin_needed
    months_to_be = (setup_capex or 0) / surplus if surplus > 0 else None
    return {
        "revenue_per_month_needed": round(revenue_needed),
        "projects_per_month_needed": round(projects_needed, 1),
        "current_monthly_projects": round(current_monthly_projects or 0, 1),
        "gap_projects_per_month": round(projects_needed - (current_monthly_projects or 0), 1),
        "months_to_breakeven": round(months_to_be, 1) if months_to_be else None,
        "monthly_margin_now": round(monthly_margin_now),
        "monthly_margin_needed": round(monthly_margin_needed),
        "assumption_target_margin_pct": target_margin_pct,
        "assumption_avg_ticket": avg_ticket,
    }
