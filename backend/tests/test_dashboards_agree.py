"""Home, the CEO report, the health score, the target and the expansion page all read the same figures."""
from datetime import timedelta

import pytest
from inproc import World

from dates import months_back, today_ist

TODAY = today_ist().isoformat()


def ago(n):
    return (today_ist() - timedelta(days=n)).isoformat()


@pytest.fixture(scope="module")
def w():
    with World("agree") as world:
        world.empty()
        world.erode = world.post("/locations", {"name": "Erode", "district": "Erode", "state": "Tamil Nadu"})["id"]
        world.karur = world.post("/locations", {"name": "Karur", "district": "Karur", "state": "Tamil Nadu"})["id"]
        world.person("devi", "manager", world.karur)
        # one solar project (₹2,00,000 incl. GST with a ₹78,000 subsidy) won today, one won last year, one draft
        site = {"location": {"district": "erode", "state": "TN"}, "location_id": world.erode}
        world.solar = world.project(200000, 10000, 78000, approved_at=f"{TODAY}T05:00:00+00:00", **site)
        world.project(90000, 4500, approved_at="2025-01-10T05:00:00+00:00", created_at="2025-01-02T05:00:00+00:00", **site)
        world.project(50000, 2500, status="draft", approved_at=None)
        # one counter sale at a profit, one of something whose cost nobody entered
        world.known = world.sale([world.line(world.item(qty=10, cost=1000), 2, 1500)], payments=[{"mode": "cash", "amount": 3540}])
        world.unknown = world.sale([world.line(world.item(qty=10, cost=0), 1, 700)])
        yield world


def ceo(w, by=None, **q):
    return w.get("/reports/ceo", by=by, **{"period": "this_month", **q})


def test_revenue_is_the_same_number_everywhere(w):
    head, home = ceo(w)["headline"], w.get("/dashboard/stats")
    sales = w.known["grand_total"] + w.unknown["grand_total"]
    assert head["revenue"]["value"] == home["month_revenue"] == 200000 + sales             # the project at its full price, not less the subsidy
    assert ceo(w, period="custom", start="2025-01-01", end=TODAY)["headline"]["revenue"]["value"] == home["total_revenue"] == 290000 + sales
    trend = ceo(w)["trend"]
    assert len(trend) == 12 and trend[-1]["revenue"] == head["revenue"]["value"]
    assert sum(m["value"] for m in ceo(w)["mix"]) == head["revenue"]["value"]


def test_profit_says_what_it_leaves_out(w):
    r = ceo(w)
    g = r["headline"]["gross_profit"]
    assert g["value"] == pytest.approx(1000, abs=1) and g["unknown"] >= 700 / 1.18 - 1
    assert any("cost isn't known" in c["text"] for c in r["checks"])


def test_money_received_and_owed(w):
    r, home = ceo(w), w.get("/accounts/overview")
    assert r["headline"]["received"]["value"] == w.known["grand_total"] == home["month"]["in"]
    owed = r["headline"]["owed_to_us"]
    assert owed["value"] == home["owed"]["total"] == w.unknown["grand_total"]
    assert owed["running"] == 200000 + 90000 and owed["running_projects"] == 2        # approved, not finished: not a due yet


def test_a_branch_manager_sees_the_branch(w):
    """Devi runs Karur: Erode's project isn't hers; the two sales belong to no branch, and those are shared."""
    own, whole = ceo(w, by=w.people["devi"])["headline"], ceo(w)["headline"]
    assert own["revenue"]["value"] == whole["revenue"]["value"] - 200000
    assert w.get("/dashboard/stats", by=w.people["devi"])["month_revenue"] == own["revenue"]["value"]
    assert ceo(w, location_id=w.erode)["headline"]["revenue"]["value"] == 200000


def test_health_and_target_use_the_same_month(w):
    h = w.get("/dashboard/ceo")
    t = w.get("/dashboard/monthly-target")
    month = w.get("/dashboard/stats")["month_revenue"]
    assert h["health_score"]["pillars"]["sales_growth"]["metrics"]["this_month_revenue"] == month
    assert t["achieved"] == month


def test_health_settings_are_numbers(w):
    cfg = w.get("/dashboard/health/config")
    w.put("/dashboard/health/config", {"weights": {k: 0 for k in cfg["weights"]}}, want=400)
    w.put("/dashboard/health/config", {"weights": {**cfg["weights"], "sales_growth": -5}}, want=400)
    w.put("/dashboard/health/config", {"targets": {"monthly_revenue_target": "lots"}}, want=400)


def test_saving_one_target_keeps_the_others(w):
    before = w.get("/dashboard/health/config")
    w.put("/dashboard/health/config", {"targets": {"target_margin_pct": 17}})
    out = w.put("/dashboard/health/config", {"targets.monthly_revenue_target": 1800000})           # how the price settings page sends it
    assert out["targets"]["monthly_revenue_target"] == 1800000 and out["targets"]["target_margin_pct"] == 17
    assert out["targets"]["max_collection_days"] == before["targets"]["max_collection_days"] and out["weights"] == before["weights"]
    assert w.get("/dashboard/health/score")["target_used"]["monthly_revenue_target"] == 1800000
    w.put("/dashboard/health/config", {"location_targets": {"a": 5, "b": 7}})
    assert w.put("/dashboard/health/config", {"location_targets": {"b": 7}})["location_targets"] == {"b": 7}      # one taken away
    w.put("/dashboard/health/config", {"targets": before["targets"], "location_targets": {}})


def test_expansion_reads_the_real_branches(w):
    r = w.get("/expansion/overview")
    erode = next(d for d in r["districts"] if d["district"] == "Erode")
    assert erode["metrics"]["nearest_branch_km"] == 0 and erode["metrics"]["revenue"] == 290000 and erode["state"] == "Tamil Nadu"
    assert [b["name"] for b in w.get("/expansion/branches")] == ["Erode", "Karur"]
    assert r["without_district"] == 1
    assert next(d for d in w.get("/expansion/overview", months=6)["districts"] if d["district"] == "Erode")["metrics"]["revenue"] == 200000


def test_the_twelve_months_never_skip_one(w):
    assert [m["month"] for m in ceo(w)["trend"]] == months_back(today_ist(), 12)
