"""Assets: who has them, what they are worth, and the papers that run out."""
from datetime import timedelta

import pytest
from bson import ObjectId
from inproc import World, db

from dates import today_ist

T = today_ist()


def day(n):
    return (T + timedelta(days=n)).isoformat()


@pytest.fixture(scope="module")
def w():
    with World("assets") as world:
        world.empty()
        for c in ("assets", "asset_movements", "asset_maintenance", "notifications"):
            world.run(db[c].delete_many({}))
        world.tech = world.person("fitter", "staff")
        world.uid = str(world.run(db.users.find_one({"email": {"$regex": "^fitter"}}))["_id"])
        yield world


def test_handing_out_and_taking_back(w):
    a = w.post("/assets", {"name": "Drill", "category": "power_tool", "purchase_cost": 5000, "purchase_date": day(-365), "useful_life_years": 5})
    assert 3990 <= a["current_book_value"] <= 4010 and a["status_label"] == "In store"
    w.post(f"/assets/{a['id']}/return", {}, want=400)                                                    # nobody had it, and it used to write a return
    w.post(f"/assets/{a['id']}/issue", {"assigned_to_name": " "}, want=400)
    w.post(f"/assets/{a['id']}/issue", {"assigned_to": w.uid, "expected_return_date": day(2)})
    assert "has it now" in w.post(f"/assets/{a['id']}/issue", {"assigned_to_name": "Someone"}, want=400)["detail"]
    one = w.get(f"/assets/{a['id']}")
    assert (one["assigned_to"], one["status"], one["late_back_days"]) == (w.uid, "issued", 0)
    assert [n["title"] for n in w.get("/notifications", by=w.tech)["rows"]] == ["Drill is with you now"]
    w.run(db.assets.update_one({"_id": ObjectId(a["id"])}, {"$set": {"expected_return_date": day(-3)}}))
    assert w.get("/assets", search="fitter")[0]["late_back_days"] == 3
    assert "still has it" in w.delete(f"/assets/{a['id']}", want=400)["detail"]
    w.post(f"/assets/{a['id']}/return", {"condition_in": "damaged", "needs_repair": True})
    assert w.get(f"/assets/{a['id']}")["status"] == "under_repair"
    w.post(f"/assets/{a['id']}/issue", {"assigned_to": w.uid}, want=400)
    w.post(f"/assets/{a['id']}/status", {"status": "available"})
    assert [m["action"] for m in w.get(f"/assets/{a['id']}")["movements"]][0] == "available"


def test_a_lost_tool_is_worth_nothing(w):
    a = w.post("/assets", {"name": "Meter", "category": "test_equipment", "purchase_cost": 8000})
    assert "what happened" in w.post(f"/assets/{a['id']}/status", {"status": "lost"}, want=400)["detail"]
    w.post(f"/assets/{a['id']}/status", {"status": "lost", "notes": "Left on a roof in Karur"})
    assert w.get(f"/assets/{a['id']}")["current_book_value"] == 0
    r = w.get("/assets/reports/writeoff")
    assert r["summary"] == {"count": 1, "total_value_written_off": 8000} and "Meter" not in [x["name"] for x in w.get("/assets/reports/register")["rows"]]
    w.post(f"/assets/{a['id']}/status", {"status": "available"})                                         # it turned up
    assert w.get(f"/assets/{a['id']}")["current_book_value"] == 8000


def test_only_what_is_written_about_it_can_be_edited(w):
    a = w.post("/assets", {"name": "Van", "category": "vehicle", "purchase_cost": 600000, "insurance_expiry": day(20), "maintenance_interval_days": 90, "purchase_date": day(-10)})
    assert a["next_maintenance_date"] == day(80)
    for bad in ({"purchase_cost": -1}, {"insurance_expiry": "soon"}, {"name": ""}, {"status": "sold"}, {"asset_code": "AST-1"}):
        w.put(f"/assets/{a['id']}", bad, want=400)                                                       # any field was accepted, the number and "sold" too
    w.put(f"/assets/{a['id']}", {"calibration_interval_days": 30, "last_calibration_date": day(-10)})
    assert w.get(f"/assets/{a['id']}")["next_calibration_date"] == day(20)
    assert {x["what"] for x in w.get("/assets/compliance", days=30)["items"]} == {"Insurance", "Calibration"}
    tags = w.run(db.notifications.distinct("tag", {"source_id": a["id"], "kind": "asset_paper"}))
    assert f"insurance_expiry:{day(20)}:7" in tags and f"insurance_expiry:{day(20)}:30" not in tags      # 30 days before is already past


def test_a_service_keeps_the_next_date_and_can_pay_itself(w):
    a = w.post("/assets", {"name": "Bike", "category": "vehicle", "next_maintenance_date": day(40)})
    w.post(f"/assets/{a['id']}/maintenance", {"date": day(1), "cost": 10}, want=400)
    w.post(f"/assets/{a['id']}/maintenance", {"date": day(-1), "cost": -10}, want=400)
    before = w.get("/accounts/money-out")["total"]
    w.post(f"/assets/{a['id']}/maintenance", {"date": day(-1), "cost": 750, "description": "Puncture", "paid_by": "cash"})
    one = w.get(f"/assets/{a['id']}")
    assert (one["next_maintenance_date"], one["last_maintenance_date"], one["spent_on_it"]) == (day(40), day(-1), 750)       # an empty "next" wiped the planned one
    assert w.get("/accounts/money-out")["total"] == before + 750


def test_a_typed_name_becomes_the_person(w):
    from migrations import _asset_people
    name = w.run(db.users.find_one({"_id": ObjectId(w.uid)}))["name"]
    i = w.add("assets", name="Ladder", status="issued", active=True, assigned_to=name.upper(), assigned_to_name=name.upper(), asset_code="AST-9")
    w.run(_asset_people(db))
    assert w.one("assets", i)["assigned_to"] == w.uid
