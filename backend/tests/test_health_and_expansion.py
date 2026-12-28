"""Unit tests for the Company Health Score and Expansion module aggregators."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from datetime import date

from health import compute, DEFAULT_HEALTH_CONFIG
from expansion import compute_district_scores, simulate_breakeven, DEFAULT_EXPANSION_CONFIG


def _mk_project(district="Coimbatore", state="Tamil Nadu", status="completed",
                cost=300000, margin=60000, created="2026-01-15T00:00:00", created_by_name="Ravi"):
    return {
        "location": {"district": district, "state": state},
        "status": status, "won_at": created,
        "cost_estimation": {"payable_total": cost, "total_cost": cost, "items_breakdown": [{"amount": cost - margin, "margin_amount": margin, "margin_percentage": 20}]},
        "created_at": created, "created_by_name": created_by_name,
        "customer": {"name": f"Cust {district}"}, "id": f"p-{district}-{created[:10]}",
    }


# ═══════════ HEALTH ═══════════

def _facts(**over):
    none = {"value": 0, "net": 0, "profit": 0, "known": 0, "unknown": 0, "margin_pct": None, "count": 0}
    return {"month": none, "last_month": none, "six": none, "won": 0, "lost": 0, "pipeline": 0, "margins": [], "ticket": None, "owed": {"total": 0, "overdue": 0, "top": []}, "days_of_sales": None,
            "finished": 0, "on_time": 0, "limit_days": 90, "waiting": 0, "waiting_long": 0, "with_level": 0, "low": 0, "returns": 0, "sales_count": 0, "top_person": 0, "people_total": 0, "people": 0,
            "reports_due": 0, "reports_sent": 0, "audits": 0, "audits_closed": 0, **over}


def _money(value, margin=20, known=None):
    known = value if known is None else known
    return {"value": value, "net": value, "profit": known * margin / 100, "known": known, "unknown": value - known, "margin_pct": margin if known else None, "count": 1}


BUSY = _facts(month=_money(2_000_000), last_month=_money(1_600_000), six=_money(9_000_000), won=7, lost=3, pipeline=3_000_000, margins=[20, 18, 9], ticket=450_000,
              owed={"total": 1_000_000, "overdue": 100_000, "top": [{"name": "A", "value": 200_000}]}, days_of_sales=20, finished=4, on_time=3, waiting=2, waiting_long=1, with_level=20, low=2,
              sales_count=30, top_person=4_000_000, people_total=9_000_000, people=3, reports_due=100, reports_sent=80, audits=4, audits_closed=4)


def test_health_is_the_weighted_average_of_five_parts():
    r = compute(BUSY, DEFAULT_HEALTH_CONFIG, date(2026, 12, 28))
    assert set(r["pillars"]) == {"sales_growth", "profitability", "cash_collections", "operations", "team_compliance"}
    whole = sum(p["weight"] for p in r["pillars"].values())
    assert abs(r["score"] - sum(p["score"] * p["weight"] for p in r["pillars"].values()) / whole) < 0.1
    assert r["band"] in ("strong", "healthy", "attention") and len(r["dragging"]) == 3
    assert r["pillars"]["sales_growth"]["metrics"]["mom_growth_pct"] == 25.0


def test_nothing_to_go_on_is_left_out_not_scored_zero():
    r = compute(_facts(), DEFAULT_HEALTH_CONFIG, date(2026, 12, 28))
    names = {c["name"]: c["score"] for p in r["pillars"].values() for c in p["components"]}
    assert names["Projects finished on time"] is None and names["Growth on last month"] is None and names["Daily reports sent"] is None
    assert "Projects finished on time" in r["left_out"] and 0 <= r["score"] <= 100


def test_late_money_lowers_the_cash_part():
    late = {**BUSY, "owed": {"total": 1_000_000, "overdue": 900_000, "top": [{"name": "A", "value": 800_000}]}, "days_of_sales": 90}
    good, bad = (compute(f, DEFAULT_HEALTH_CONFIG, date(2026, 12, 28))["pillars"]["cash_collections"]["score"] for f in (BUSY, late))
    assert bad < 20 < good


def test_the_month_is_judged_by_the_day():
    """₹10 lakh by the 10th of a ₹25 lakh month is on target; by the 28th it isn't."""
    f = {**BUSY, "month": _money(1_000_000)}
    early, end = (compute(f, DEFAULT_HEALTH_CONFIG, d)["pillars"]["sales_growth"]["components"][0]["score"] for d in (date(2026, 12, 10), date(2026, 12, 28)))
    assert early == 100 and end < 50


# ═══════════ EXPANSION ═══════════

def test_expansion_returns_district_scores():
    projects = [_mk_project() for _ in range(12)] + [_mk_project(district="Chennai") for _ in range(5)]
    r = compute_district_scores(projects, dues=[], brand_returns=[], branches=[], config=DEFAULT_EXPANSION_CONFIG)
    districts = {d["district"]: d for d in r["districts"]}
    assert "Coimbatore" in districts and "Chennai" in districts
    assert districts["Coimbatore"]["confidence_low"] is False   # 12 >= 10
    assert districts["Chennai"]["confidence_low"] is True       # 5 < 10


def test_sites_without_a_district_are_counted_not_ranked():
    r = compute_district_scores([_mk_project(), _mk_project(district="")], dues=[], brand_returns=[], branches=[], config=DEFAULT_EXPANSION_CONFIG)
    assert [d["district"] for d in r["districts"]] == ["Coimbatore"] and r["without_district"] == 1


def test_a_branch_in_the_district_is_no_distance_away():
    r = compute_district_scores([_mk_project(created="2026-12-01T00:00:00")], dues=[], brand_returns=[], branches=[{"name": "HO", "district": "coimbatore"}], config=DEFAULT_EXPANSION_CONFIG, today=date(2026, 12, 28))
    assert r["districts"][0]["metrics"]["nearest_branch_km"] == 0 and r["districts"][0]["metrics"]["growth_6m_pct"] is None
    names = {c["name"]: c["score"] for c in r["districts"][0]["components"]}
    assert names["Distance from our nearest branch"] == 0 and "Market Headroom" not in names
    assert r["districts"][0]["has_branch"] and r["districts"][0]["band"] == "here"          # it isn't a place to open one


def test_expansion_score_within_0_to_100():
    projects = [_mk_project() for _ in range(15)]
    r = compute_district_scores(projects, dues=[], brand_returns=[], branches=[], config=DEFAULT_EXPANSION_CONFIG)
    for d in r["districts"]:
        assert 0 <= d["score"] <= 100


def test_a_far_district_has_a_stronger_case_than_a_near_one():
    """The page asks where to open a branch; it used to give the most points to the place next to the branch we have."""
    here = [{"name": "HO", "district": "Erode", "latitude": 11.34, "longitude": 77.72}]
    def at(name, lat, lon): return [{**_mk_project(district=name), "location": {"district": name, "state": "Tamil Nadu", "latitude": lat, "longitude": lon}} for _ in range(10)]      # noqa: E704
    r = compute_district_scores(at("Erode", 11.34, 77.72) + at("Tiruppur", 11.11, 77.34) + at("Madurai", 9.92, 78.12), dues=[], brand_returns=[], branches=here, config=DEFAULT_EXPANSION_CONFIG)
    assert [d["district"] for d in r["districts"]] == ["Madurai", "Tiruppur", "Erode"]


def test_expansion_travel_score_when_branch_nearby():
    projects = [_mk_project() for _ in range(12)]
    # Ensure at least one project has lat/lon so travel-cost can compute
    projects[0]["location"] = {"district": "Coimbatore", "state": "Tamil Nadu", "latitude": 11.017, "longitude": 76.958}
    r_no_branch = compute_district_scores(projects, dues=[], brand_returns=[], branches=[], config=DEFAULT_EXPANSION_CONFIG)
    branches = [{"name": "CBE Branch", "latitude": 11.017, "longitude": 76.958}]
    r_with = compute_district_scores(projects, dues=[], brand_returns=[], branches=branches, config=DEFAULT_EXPANSION_CONFIG)
    d0 = next(d for d in r_no_branch["districts"] if d["district"] == "Coimbatore")
    d1 = next(d for d in r_with["districts"] if d["district"] == "Coimbatore")
    travel0 = next(c["score"] for c in d0["components"] if c["name"] == "Distance from our nearest branch")
    travel1 = next(c["score"] for c in d1["components"] if c["name"] == "Distance from our nearest branch")
    assert travel0 is None and travel1 == 0          # no branch position: the part is left out, not guessed


def test_breakeven_gap_is_negative_when_run_rate_high():
    """If current run-rate covers branch cost, gap must be ≤ 0."""
    r = simulate_breakeven(
        monthly_run_rate=2000000, target_margin_pct=20,
        monthly_branch_cost=250000, setup_capex=1500000,
        current_monthly_projects=8, current_avg_ticket=300000,
    )
    assert r["gap_projects_per_month"] <= 0
    assert r["months_to_breakeven"] is not None
    assert r["months_to_breakeven"] > 0


def test_breakeven_no_viability_when_run_rate_low():
    r = simulate_breakeven(
        monthly_run_rate=200000, target_margin_pct=20,
        monthly_branch_cost=250000, setup_capex=1500000,
        current_monthly_projects=1, current_avg_ticket=300000,
    )
    # Margin is 40k but branch costs 250k → surplus negative → no month
    assert r["months_to_breakeven"] is None
    assert r["gap_projects_per_month"] > 0
