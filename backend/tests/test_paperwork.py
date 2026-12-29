"""Subsidy and net meter: which steps a project has, whose turn it is, what waits too long, and the reminders."""
from datetime import timedelta

import pytest
from inproc import World, db

import paperwork
from core import get_permissions
from dates import today_ist


def day(n=0):
    return (today_ist() - timedelta(days=n)).isoformat()


@pytest.fixture(scope="module")
def w():
    with World("papers") as world:
        world.empty()
        world.run(db.subsidy_tracking.delete_many({}))
        world.run(db.paperwork_settings.delete_many({}))
        at = lambda n: f"{day(n)}T06:00:00+00:00"          # noqa: E731
        world.home = world.project(185000, 8800, subsidy=78000, won_at=at(20), custom_fields={"proposed_solution": {"system_type": "on-grid", "system_size_kw": 3}})
        world.shop = world.project(900000, 50000, won_at=at(4), custom_fields={"proposed_solution": {"system_type": "on-grid"}})
        world.pump = world.project(400000, 20000, subsidy=240000, won_at=at(1), custom_fields={"proposed_solution": {"system_type": "solar-pump"}})
        world.farm = world.project(150000, 8000, won_at=at(9), custom_fields={"proposed_solution": {"system_type": "off-grid"}})
        yield world


def row(w, pid):
    return next((r for r in w.get("/subsidy/board")["rows"] if r["project_id"] == pid), None)


def test_each_project_has_its_own_steps(w):
    rows = w.get("/subsidy/board")
    assert {r["project_id"]: (r["track"], r["now"]) for r in rows["rows"]} == {w.home: ("home", "applied"), w.shop: ("meter", "meter_applied"), w.pump: ("pump", "applied")}          # off-grid has no papers
    assert row(w, w.home)["late"] and row(w, w.home)["late_by"] == 17 and not row(w, w.shop)["late"]
    s = rows["summary"]
    assert (s["open"], s["ours"], s["late"], s["to_come"]) == (3, 3, 1, 318000)


def test_going_through_the_steps(w):
    step = lambda k, **x: w.post("/subsidy/step", {"project_id": w.home, "step": k, **x})  # noqa: E731
    p = step("applied", day=day(18), application_number="NP-TN-1")["paper"]
    assert (p["now"], p["who"], p["waiting"], p["late"]) == ("feasible", "eb", 18, True)
    t = w.get(f"/subsidy/tracking/{w.home}")
    assert (t["status"], t["application_number"], t["claimed_amount"]) == ("applied", "NP-TN-1", 78000)
    w.post("/subsidy/note", {"project_id": w.home, "note": "The JE comes on Friday", "look_on": day(-3)})
    r = row(w, w.home)
    assert not r["late"] and r["look_on"] == day(-3) and r["last_note"]["what"] == "The JE comes on Friday"
    w.run(db.subsidy_tracking.update_one({"project_id": w.home}, {"$set": {"look_on": day(2)}}))
    assert row(w, w.home)["late_by"] == 2
    step("feasible", day=day(1))
    p = w.get(f"/subsidy/tracking/{w.home}")["paper"]
    assert p["now"] == "installed" and p["who"] == "us" and p["look_on"] is None
    w.post("/subsidy/step", {"project_id": w.home, "step": "installed"}, want=400)          # that is the project itself
    w.run(db.projects.update_one({"_id": w.one("projects", w.home)["_id"]}, {"$set": {"status": "completed", "completed_at": f"{day(0)}T06:00:00+00:00"}}))
    assert row(w, w.home)["now"] == "meter_applied"
    step("meter_fitted")          # what came before it wasn't entered; it must have happened
    p = row(w, w.home)
    assert p["now"] == "commissioned" and next(s for s in p["steps"] if s["key"] == "inspected") == {"key": "inspected", "label": "Inspected", "next": "The EB inspects the site", "who": "eb", "done_on": None, "done": True}
    step("meter_fitted", undo=True)
    assert row(w, w.home)["now"] == "meter_applied"
    step("applied", day=day(-1)) if False else w.post("/subsidy/step", {"project_id": w.home, "step": "applied", "day": day(-1)}, want=400)
    step("received", amount=76000)
    t = w.get(f"/subsidy/tracking/{w.home}")
    assert t["status"] == "disbursed" and t["disbursed_amount"] == 76000 and t["paper"]["finished"] and row(w, w.home)["now_text"] == "All done"
    assert w.get("/subsidy/board")["summary"]["received"] == 76000
    assert w.get("/subsidy/analytics")["total_disbursed"] == 76000


def test_a_finished_job_without_papers_is_still_asked_about(w):
    p = w.project(185000, 8800, subsidy=78000, status="completed", won_at=f"{day(60)}T06:00:00+00:00", completed_at=f"{day(10)}T06:00:00+00:00")
    r = row(w, p)
    assert r["now"] == "applied" and r["late"] and r["waiting"] == 60
    w.post("/subsidy/tracking", {"project_id": p, "track": "none"})
    assert row(w, p) is None
    w.post("/subsidy/tracking", {"project_id": p, "track": "meter", "net_meter_installation_date": day(3)})
    assert row(w, p)["now"] == "commissioned" and w.get(f"/subsidy/tracking/{p}")["status"] == "eligible"
    w.run(db.projects.delete_one({"_id": w.one("projects", p)["_id"]}))


def test_rejected_and_applied_again(w):
    w.post("/subsidy/step", {"project_id": w.pump, "step": "applied"})
    w.post("/subsidy/note", {"project_id": w.pump, "rejected": True}, want=400)
    w.post("/subsidy/note", {"project_id": w.pump, "rejected": True, "note": "The survey number is wrong"})
    r = row(w, w.pump)
    assert r["rejected"] and r["who"] == "us" and r["now_text"].startswith("Rejected")
    w.post("/subsidy/step", {"project_id": w.pump, "step": "applied"})
    r = row(w, w.pump)
    assert not r["rejected"] and r["now"] == "sanctioned"


def test_a_scheme_that_pays_us_goes_into_the_accounts(w):
    w.post("/subsidy/step", {"project_id": w.pump, "step": "received", "amount": 240000, "record_payment": True})
    got = w.run(db.payments.find_one({"project_id": w.pump}))
    assert got["payer"] == "subsidy" and got["amount"] == 240000 and got["paid_on"] == day()


def test_reminders_go_to_whoever_looks_after_it(w):
    old = w.project(185000, 8800, subsidy=78000, won_at=f"{day(40)}T06:00:00+00:00")
    w.person("clerk")
    uid = str(w.run(db.users.find_one({"email": {"$regex": "^clerk"}}))["_id"])
    clerk = w.people["clerk"]
    assert w.get("/subsidy/board", by=clerk)["rows"] == []
    w.post("/subsidy/step", {"project_id": old, "step": "applied"}, by=clerk, want=403)
    w.post("/subsidy/tracking", {"project_id": old, "owner_id": uid})
    assert [r["project_id"] for r in w.get("/subsidy/board", by=clerk)["rows"]] == [old]
    w.run(db.notifications.delete_many({"kind": "papers_late"}))
    w.run(paperwork.remind(db, get_permissions))
    n = w.run(db.notifications.find({"kind": "papers_late"}).to_list(None))
    assert [x["user_id"] for x in n] == [uid] and "apply on the subsidy portal, 40 days" in n[0]["message"]
    w.post("/subsidy/step", {"project_id": old, "step": "applied"}, by=clerk)
    w.put("/subsidy/settings", {"days": {"feasible": 5}}, by=clerk, want=403)
    assert w.put("/subsidy/settings", {"days": {"feasible": 5}, "owner_id": uid})["days"]["feasible"] == 5
    assert row(w, old)["limit"] == 5 and row(w, w.shop)["owner_id"] == uid and len(w.get("/subsidy/board", by=clerk)["rows"]) == 4


def test_the_customer_sees_the_steps_and_the_equipment(w):
    from customer_portal import project_dashboard
    p = w.project(185000, 8800, subsidy=78000, custom_fields={"proposed_solution": {"system_type": "on-grid"}})
    see = lambda: w.run(project_dashboard(db, w.one("projects", p)))  # noqa: E731
    assert see()["papers"] is None and see()["equipment"] == []
    w.add("site_diaries", project_id=p, date=day(2), stages_done=["Net-meter applied"])          # ticked by the crew
    papers = see()["papers"]
    assert papers["now"] == "The EB inspects the site" and [s["done"] for s in papers["steps"]][:4] == [True, True, False, True]
    w.post("/subsidy/step", {"project_id": p, "step": "meter_applied", "undo": True})
    assert see()["papers"] is None and row(w, p)["now"] == "applied"
    w.post("/subsidy/step", {"project_id": p, "step": "applied", "application_number": "NP-9"})
    inv = w.item("Inverter 3 kW", category="inverters", specs={"warranty_years": 5})
    w.post("/serials", {"place": "project", "ref": p, "item_id": inv, "serials": "GW12345"})
    d = see()
    assert d["papers"]["application_number"] == "NP-9" and d["equipment"][0]["serials"] == ["GW12345"]
    r = w.get("/reports/subsidy_papers")
    assert r["summary"]["open_count"] >= 3
