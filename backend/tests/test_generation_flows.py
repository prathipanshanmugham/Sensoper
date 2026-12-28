"""Generation readings: tied to the project, one figure a month, and what the customer sees of them."""
from datetime import date, datetime, timedelta, timezone

import pytest
from inproc import World, db

from customer_portal import build_dashboard_numbers, project_dashboard

TODAY = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
LAST = (TODAY.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


@pytest.fixture(scope="module")
def w():
    with World("genflow") as world:
        world.empty()
        world.run(db.readings.delete_many({}))
        yield world
        world.run(db.readings.delete_many({}))


def plant(w, **x):
    return w.project(300000, 24000, status="completed", custom_fields={"proposed_solution": {"system_type": "on-grid", "system_size_kw": 3}}, commissioning_date=(TODAY - timedelta(days=365)).isoformat(), **x)


def test_a_site_comes_from_its_project(w):
    p = plant(w)
    r = w.post("/readings", {"project_id": p, "start_date": (TODAY - timedelta(days=70)).isoformat()})
    assert r["site_name"] == "Proj genflow" and r["system_kw"] == 3 and r["estimated_monthly_kwh"] == round(3 * 4.4 * 365 / 12)
    assert r["missing_month"] == LAST and not r["low"]
    assert "watched already" in w.post("/readings", {"project_id": p, "start_date": TODAY.isoformat()}, want=400)["detail"]
    r = w.post(f"/readings/{r['id']}/generation", {"date": LAST, "kwh": 200})
    assert r["missing_month"] is None and r["last"]["percent"] == 50 and r["low"]
    r = w.post(f"/readings/{r['id']}/generation", {"date": LAST, "kwh": 390})            # typed again: corrected, not added
    assert r["total_actual_kwh"] == 390 and not r["low"]
    s = w.get("/readings/summary")
    assert (s["total"], s["missing"], s["low"]) == (1, 0, 0)


def test_overdue_is_never_kept(w):
    r = w.post("/readings", {"site_name": "Farm", "start_date": (TODAY - timedelta(days=60)).isoformat(), "days": 30})
    assert r["status"] == "overdue"
    r = w.put(f"/readings/{r['id']}", {"status": "overdue", "days": 365})                 # an old screen sends the word back
    assert r["status"] == "active" and w.one("readings", r["id"])["status"] == "active"
    assert w.put(f"/readings/{r['id']}", {"status": "completed"})["status"] == "completed"
    w.post("/readings", {"site_name": " ", "start_date": TODAY.isoformat()}, want=400)


def test_another_branch_s_plants_stay_theirs(w):
    north, south = (w.post("/locations", {"name": f"{n} genflow", "type": "branch"})["id"] for n in ("North", "South"))
    mgr = w.person("gopi", "manager", north)
    r = w.post("/readings", {"project_id": plant(w, location_id=south), "start_date": TODAY.isoformat()})
    assert r["id"] not in {x["id"] for x in w.get("/readings", by=mgr)}
    w.put(f"/readings/{r['id']}", {"notes": "x"}, by=mgr, want=404)


def test_one_reading_is_not_all_a_plant_ever_made():
    p = {"status": "completed", "commissioning_date": "2025-01-01", "custom_fields": {"proposed_solution": {"system_size_kw": 3, "_quick": {"annual_generation_units": 4800}}}}
    at = date(2027, 1, 1)
    n = build_dashboard_numbers(p, [], 350, at, 1)["energy"]
    assert n["measured"] and n["units_so_far"] == round(4800 * 730 / 365.25 - 400 + 350)
    assert build_dashboard_numbers(p, [], None, at)["energy"]["units_so_far"] == round(4800 * 730 / 365.25)


def test_two_plants_of_one_customer_keep_their_own_readings(w):
    a, b = plant(w), plant(w)
    r = w.post("/readings", {"project_id": a, "start_date": (TODAY - timedelta(days=70)).isoformat()})
    w.post(f"/readings/{r['id']}/generation", {"date": LAST, "kwh": 300})
    show = lambda pid: w.run(project_dashboard(db, w.one("projects", pid)))  # noqa: E731
    e = lambda d: (d.get("energy") or d["numbers"]["energy"])  # noqa: E731
    assert e(show(a))["measured"] and not e(show(b))["measured"]
