"""Maintenance contracts: they end, renew once, bill on their days, and show what was paid."""
import asyncio
from datetime import timedelta

import pytest
from bson import ObjectId
from inproc import World, db

from amc_terms import state, term_end
from dates import add_months, today_ist

T = today_ist()
TODAY = T.isoformat()


def day(n):
    return (T + timedelta(days=n)).isoformat()


@pytest.fixture(scope="module")
def w():
    with World("amc-flow") as world:
        world.empty()
        world.run(db.amc_settings.delete_many({}))
        world.person("staffer", "staff")
        yield world


def contract(w, start=None, **extra):
    return w.post("/amc/contracts", {"customer_name": f"Plant {extra.pop('n', 1)}", "contact": "9876512345", "system_type": "on-grid", "system_capacity_kw": 10, "start_date": start or day(-30),
                                     "annual_value": 10000, "visits_per_year": 4, **extra})


def test_a_year_ends_the_day_before():
    assert term_end("2026-01-15", 12) == "2027-01-14" and term_end("2026-01-01", 12) == "2026-12-31"
    assert term_end("2026-08-31", 6) == "2027-02-27"             # the 31st: used to end on the 28th of every month


def test_a_contract_past_its_last_day_has_ended(w):
    assert [state(c, T) for c in ({"status": "active", "start_date": day(-400), "end_date": day(-35)}, {"status": "active", "start_date": day(5), "end_date": day(370)},
                                  {"status": "renewed", "start_date": day(-300), "end_date": day(60)}, {"status": "renewed", "start_date": day(-400), "end_date": day(-1)},
                                  {"status": "cancelled", "start_date": day(-1), "end_date": day(300)})] == ["expired", "upcoming", "active", "renewed", "cancelled"]
    old, now = contract(w, day(-400), n="old"), contract(w, n="now")
    assert old["status"] == "expired" and now["status"] == "active"
    d = w.get("/amc/dashboard")
    assert d["active_contracts"] == 1 and d["arr"] == 10000 and d["expired"] == 1          # the old one used to stay in the yearly income
    assert [r["id"] for r in w.get("/amc/contracts", status="expired")] == [old["id"]]


def test_payments_show_on_the_contract_and_in_accounts(w):
    c = contract(w, n="paid")
    assert (c["value"], c["total_billed"], c["outstanding"]) == (11800, 11800, 11800)       # 10,000 + 18% GST, billed at the start
    in_before = w.get("/accounts/money-in")["total"]
    w.post(f"/amc/contracts/{c['id']}/payments", {"amount": 12000, "payment_method": "upi"}, want=400)
    w.post(f"/amc/contracts/{c['id']}/payments", {"amount": 5000, "payment_method": "upi"})
    one = w.get(f"/amc/contracts/{c['id']}")
    assert (one["total_collected"], one["outstanding"], one["balance"]) == (5000, 6800, 6800) and one["payments"][0]["mode"] == "upi"
    assert w.get("/accounts/money-in")["total"] == in_before + 5000
    assert next(r for r in w.get("/accounts/dues")["rows"] if r["id"] == c["id"])["balance"] == 6800
    w.put(f"/amc/contracts/{c['id']}", {"annual_value": 3000}, want=400)                    # worth less than was paid


def test_bills_follow_the_billing_frequency(w):
    c = contract(w, add_months(T, -4).isoformat(), n="quarterly", billing_frequency="quarterly")
    assert c["total_billed"] == 5900 and c["next_billing_date"] == add_months(add_months(T, -4), 6).isoformat()


def test_only_real_contracts_and_real_changes(w):
    for bad in ({"start_date": "soon"}, {"duration_months": 0}, {"annual_value": -1}, {"billing_frequency": "weekly"}, {"customer_name": " "}, {"visits_per_year": -2}):
        w.post("/amc/contracts", {"customer_name": "Bad", "system_type": "on-grid", "start_date": TODAY, **bad}, want=400)
    c = contract(w, n="edit")
    w.put(f"/amc/contracts/{c['id']}", {"duration_months": 24, "visits_per_year": 3, "status": "cancelled", "contract_number": "AMC-0"})
    one = w.get(f"/amc/contracts/{c['id']}")
    assert one["status"] == "active" and one["contract_number"] == c["contract_number"]     # those aren't typed in
    assert one["end_date"] == term_end(day(-30), 24) and one["visits_in_term"] == 6 and one["value"] == 23600


def test_renewing_twice_makes_one_renewal(w):
    c = contract(w, day(-350), n="renew")

    async def go():
        return await asyncio.gather(*(w.admin.post(f"/api/amc/contracts/{c['id']}/renew") for _ in range(2)))
    codes = sorted(r.status_code for r in w.run(go()))
    assert codes == [200, 400]
    rows = [r for r in w.get("/amc/contracts", search="Plant renew")]
    assert sorted(r["status"] for r in rows) == ["active", "upcoming"]                      # it runs on until its own last day
    new, old = next(r for r in rows if r["status"] == "upcoming"), next(r for r in rows if r["status"] == "active")
    assert new["start_date"] == (T.fromisoformat(old["end_date"]) + timedelta(days=1)).isoformat() and not old["can_renew"]
    ended = contract(w, day(-500), n="late")
    assert w.post(f"/amc/contracts/{ended['id']}/renew")["start_date"] == TODAY              # nothing is billed for the days it wasn't covered
    assert w.post("/amc/contracts/bulk-renew", {"contract_ids": [ended["id"]]})["failed"][0]["reason"] == "This contract was already renewed"


def test_an_ended_contract_does_not_block_a_new_one(w):
    p = w.project(status="completed", completed_at=f"{day(-500)}T00:00:00+00:00", custom_fields={"proposed_solution": {"system_size_kw": 5}})
    first = w.post(f"/amc/contracts/from-project/{p}")
    assert first["start_date"] == TODAY and first["commissioning_date"] == day(-500)
    w.post(f"/amc/contracts/from-project/{p}", want=400)
    w.run(db.amc_contracts.update_one({"_id": ObjectId(first["id"])}, {"$set": {"start_date": day(-400), "end_date": day(-36)}}))
    w.run(db.recent_saves.delete_many({}))
    w.post(f"/amc/contracts/from-project/{p}")


def test_visits(w):
    c = contract(w, n="visits")
    path = f"/amc/contracts/{c['id']}/schedule"
    w.post(path, {"scheduled_date": day(-3)}, want=400)
    w.post(path, {"scheduled_date": day(500)}, want=400)
    v = w.post(path, {"scheduled_date": day(6)})["visit"]
    assert w.get(f"/amc/contracts/{c['id']}")["next_visit_date"] == day(6)
    waiting = {"visit_id": v["id"], "status": "pending"}
    assert w.run(db.notifications.count_documents(waiting)) == 2
    w.put(f"/amc/visits/{v['id']}", {"scheduled_date": day(9)})
    assert {n["scheduled_date"] for n in w.run(db.notifications.find(waiting).to_list(None))} == {day(9)}
    w.put(f"/amc/visits/{v['id']}/complete", {"actual_date": day(2)}, want=400)             # not yet
    w.put(f"/amc/visits/{v['id']}/complete", {"cost_incurred": "250"})
    w.put(f"/amc/visits/{v['id']}/complete", {}, want=400)
    one = w.get(f"/amc/contracts/{c['id']}")
    assert (one["visits_completed"], one["visits_remaining"]) == (1, 3) and w.run(db.notifications.count_documents(waiting)) == 0
    two = w.post(path, {"scheduled_date": day(20)})["visit"]
    assert w.post(f"/amc/contracts/{c['id']}/cancel", {"reason": "Sold the house"})["visits_cancelled"] == 1
    assert w.run(db.notifications.count_documents({"visit_id": two["id"], "status": "pending"})) == 0        # the customer isn't reminded of a visit nobody makes
    assert w.get("/amc/dashboard")["overdue_visits"] == 0
    w.post(f"/amc/contracts/{c['id']}/cancel", {}, want=400)


def test_the_customer_sees_the_contract_that_runs_now(w):
    p = w.project(status="completed", custom_fields={"proposed_solution": {"system_size_kw": 5}})
    c = contract(w, day(-350), n="portal", project_id=p)
    w.post(f"/amc/contracts/{c['id']}/renew")
    from customer_portal import project_dashboard
    seen = w.run(project_dashboard(db, w.one("projects", p)))["amc"]
    assert seen["start_date"] == day(-350)


def test_a_contract_for_a_plant_we_built_is_never_saved_without_a_price(w):
    kw = {"custom_fields": {"proposed_solution": {"system_type": "on-grid", "system_size_kw": 10}}}
    small, big = w.project(status="completed"), w.project(status="completed", location={"district": "Karur", "address": "1 Mill Road"}, **kw)
    assert "no plant size" in w.post(f"/amc/contracts/from-project/{small}", want=400)["detail"]          # it was saved at ₹0, and could then never be billed
    c = w.post("/amc/contracts", {"customer_name": "Mill", "system_type": "on-grid", "project_id": big, "start_date": TODAY, "annual_value": 9000, "plan_key": "standard", "plan_name": "Standard"})
    assert (c["system_capacity_kw"], c["district"], c["plan_name"], c["value"]) == (10, "Karur", "Standard", 10620)        # what wasn't typed comes from the project
    assert w.post(f"/amc/contracts/from-project/{big}", want=400)["detail"] == "This project already has an active AMC contract"


def test_the_report_counts_the_money_of_its_own_period(w):
    c = contract(w, day(-200), n="report")
    for d in (-190, -5):
        w.post(f"/amc/contracts/{c['id']}/payments", {"amount": 1000, "payment_method": "cash", "paid_on": day(d)})
    before = w.get("/amc/report", start=day(-300), end=day(-100))["summary"]["collected"]
    assert before == 1000 and w.get("/amc/report", start=day(-300), end=TODAY)["summary"]["collected"] >= 2000         # it showed everything ever received, whatever the dates
