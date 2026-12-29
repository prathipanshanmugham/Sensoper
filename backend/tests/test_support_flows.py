"""Customer support: the clock, who looks after a request, and ratings that are really the customer's."""
from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId
from inproc import World, db

from support import _breach_flags, hours_to_fix

NOW = datetime.now(timezone.utc)
SLA = {"medium": {"response": 8, "resolution": 48}}


def ago(h):
    return (NOW - timedelta(hours=h)).isoformat()


@pytest.fixture(scope="module")
def w():
    with World("support") as world:
        world.empty()
        for c in ("support_tickets", "notifications", "support_settings", "amc_contracts"):
            world.run(db[c].delete_many({}))
        world.tech = world.person("tech", "staff")
        yield world


def uid(w, name):
    return str(w.run(db.users.find_one({"email": {"$regex": name}}))["_id"])


def test_the_clock():
    t = {"priority": "medium", "created_at": ago(60), "first_response_at": ago(59), "status": "in_progress"}
    assert _breach_flags(t, SLA)["sla_bucket"] == "breached" and round(hours_to_fix(t)) == 60
    waited = {**t, "waited_hours": 30}
    assert _breach_flags(waited, SLA)["sla_bucket"] == "on_track" and round(hours_to_fix(waited)) == 30              # the customer took 30 of those hours
    assert round(hours_to_fix({**t, "status": "pending_customer", "waiting_since": ago(40)})) == 20                 # and it stands still while we wait
    again = {**t, "created_at": ago(900), "reopened_at": ago(5), "status": "reopened"}
    assert round(hours_to_fix(again)) == 5 and _breach_flags(again, SLA)["breached_resolution_sla"] is False         # opened again after a month used to be late at once
    shut = {"priority": "medium", "created_at": ago(500), "closed_at": ago(499), "status": "closed"}
    assert _breach_flags(shut, SLA)["sla_bucket"] == "on_track"                                                      # closed in an hour, but shown as late for ever


def test_a_request_finds_the_customers_plant_and_contract(w):
    pid = w.project(status="completed", customer={"name": "Mill Owner", "phone": "+91 98765 00077"}, location={"district": "Karur"})
    c = w.post("/amc/contracts", {"customer_name": "Mill Owner", "system_type": "on-grid", "project_id": pid, "start_date": NOW.date().isoformat(), "annual_value": 5000})
    t = w.post("/support/tickets", {"customer_name": "Mill Owner", "contact_phone": "9876500077", "description": "No power since morning", "category": "no_power", "priority": "high"})
    assert (t["project_id"], t["amc_contract_id"], t["district"], t["status"]) == (pid, c["id"], "Karur", "open")     # typed by hand it was tied to nothing
    w.post("/support/tickets", {"customer_name": " ", "description": "x"}, want=400)
    w.post("/support/tickets", {"customer_name": "X", "description": "y", "priority": "urgent"}, want=400)


def test_giving_it_to_someone_tells_them(w):
    t = w.post("/support/tickets", {"customer_name": "Nobody Known", "description": "Inverter beeps"})
    w.put(f"/support/tickets/{t['id']}", {"assigned_to": "Ravi"}, want=400)                                          # a typed name went in as the person's id
    tech = uid(w, "tech")
    r = w.put(f"/support/tickets/{t['id']}", {"assigned_to": tech, "note": "Go today"})
    assert r["status"] == "assigned" and r["assigned_to"] == tech and r["first_response_at"] and r["timeline"][-1]["note"].endswith("Go today")
    assert [x["title"] for x in w.get("/notifications", by=w.tech)["rows"]] == ["Nobody Known needs help"]
    assert r["helper_can_open"] is False                                                                             # staff can't open this page unless Permissions says so


def test_no_invented_ratings(w):
    t = w.post("/support/tickets", {"customer_name": "Quiet One", "description": "Bill question"})
    done = w.post(f"/support/tickets/{t['id']}/close", {"resolution_notes": "Explained the bill"})
    assert (done["status"], done["customer_satisfaction_rating"], done["resolution_notes"]) == ("closed", None, "Explained the bill") and done["resolved_at"]
    w.post(f"/support/tickets/{t['id']}/close", {"customer_satisfaction_rating": 5}, want=400)
    again = w.post(f"/support/tickets/{t['id']}/status", {"status": "reopened", "note": "Still wrong"})
    assert again["reopen_count"] == 1 and again["resolved_at"] is None and again["sla_bucket"] == "on_track"
    w.post(f"/support/tickets/{t['id']}/status", {"status": "pending_customer"})
    w.run(db.support_tickets.update_one({"_id": ObjectId(t["id"])}, {"$set": {"waiting_since": ago(10)}}))
    assert round(w.post(f"/support/tickets/{t['id']}/status", {"status": "in_progress"})["waited_hours"]) == 10
    w.post(f"/support/tickets/{t['id']}/close", {"customer_satisfaction_rating": 4})
    assert w.get("/support/dashboard")["avg_csat"] == 4


def test_the_hours_make_sense(w):
    hours = {f"{p}_{k}_hours": v for p in ("critical", "high", "medium", "low") for k, v in (("response", 2), ("resolution", 10))}
    w.put("/support/sla-config", {**hours, "low_response_hours": 0}, want=400)
    w.put("/support/sla-config", {**hours, "low_response_hours": 11}, want=400)
    assert w.put("/support/sla-config", hours)["low"] == {"response": 2, "resolution": 10}
