"""Subcontractor jobs and their payments, and the one inbox for everything that waits for a yes."""
import asyncio
from datetime import timedelta

import pytest
from bson import ObjectId
from inproc import World, db

from dates import today_ist

TODAY = today_ist().isoformat()


def ago(n):
    return (today_ist() - timedelta(days=n)).isoformat()


@pytest.fixture(scope="module")
def w():
    with World("jobs-yes") as world:
        world.run(db.account_entries.delete_many({}))
        world.post("/accounts", {"entry_type": "cash_on_hand", "entry_date": ago(5), "amount": 50000})
        world.person("meera", "manager")
        world.person("kumar", "manager")
        world.person("ravi", "staff")
        yield world


def partner(w, **extra):
    return w.post("/partners", {"name": "Erode Fixers", "retention_pct": 10, "rate_card": [{"activity": "Mounting", "unit": "kW", "rate": 1000, "effective_from": "2026-01-01"}], **extra})["id"]


def job(w, pid, project=None, qty=10):
    return w.post(f"/partners/{pid}/assignments", {"project_id": project or w.project(), "activities": [{"activity": "Mounting", "quantity": qty}]})["id"]


def cash(w):
    return w.get("/accounts/cash-book")["amount"]


# ── subcontractors ──

def test_a_job_is_paid_up_to_what_is_not_held_back(w):
    p = partner(w)
    a, before = job(w, p), cash(w)
    pay = {"assignment_id": a, "mode": "cash"}
    w.post(f"/partners/{p}/payments", {**pay, "amount": 9500}, want=400)             # 1,000 of the 10,000 is held until commissioning
    w.post(f"/partners/{p}/payments", {**pay, "amount": 0}, want=400)
    w.post(f"/partners/{p}/payments", {**pay, "amount": -100}, want=400)
    one = w.post(f"/partners/{p}/payments", {**pay, "amount": 4000, "date": ago(1)})
    w.post(f"/partners/{p}/payments", {**pay, "amount": 4000, "date": ago(1)}, want=409)      # the same click twice
    assert cash(w) == before - 4000                                                  # a cash payment used to stay in the cash book
    row = w.get(f"/partners/{p}")["assignments"][0]
    assert (row["paid"], row["payable_now"], row["retention_open"], row["balance_due"]) == (4000, 5000, 1000, 6000)
    w.post(f"/partners/payments/{one['id']}/void", {"reason": ""}, want=400)
    w.post(f"/partners/payments/{one['id']}/void", {"reason": "Paid to someone else"})
    assert cash(w) == before and w.get(f"/partners/{p}")["running_balance"] == 9000


def test_two_payments_at_once_both_count(w):
    p = partner(w)
    a = job(w, p)

    async def go():
        return await asyncio.gather(*(w.admin.post(f"/api/partners/{p}/payments", json={"assignment_id": a, "amount": x, "mode": "bank"}) for x in (1000, 2000)))
    assert [r.status_code for r in w.run(go())] == [200, 200]
    assert w.one("partner_assignments", a)["balance_due"] == 7000 and w.get(f"/partners/{p}")["total_paid"] == 3000


def test_retention_is_released_after_commissioning_without_a_subsidy_file(w):
    p, project = partner(w), w.project()
    a = job(w, p, project)
    w.post(f"/partners/assignments/{a}/release-retention", want=400)
    w.run(db.projects.update_one({"_id": ObjectId(project)}, {"$set": {"commissioning_date": ago(3)}}))      # a commercial plant has no subsidy file
    before = cash(w)
    w.post(f"/partners/assignments/{a}/release-retention", {"mode": "cash"})
    assert cash(w) == before - 1000
    w.post(f"/partners/assignments/{a}/release-retention", {"mode": "cash"}, want=400)
    assert w.get(f"/partners/{p}")["assignments"][0]["balance_due"] == 9000


def test_jobs_only_for_people_and_projects_that_can_take_them(w):
    p = partner(w)
    w.post(f"/partners/{p}/assignments", {"project_id": w.project(status="rejected"), "activities": [{"activity": "Mounting", "quantity": 1}]}, want=400)
    w.post(f"/partners/{p}/assignments", {"project_id": w.project(), "activities": [{"activity": "Mounting", "quantity": -2}]}, want=400)
    w.put(f"/partners/{p}", {"status": "inactive"})
    w.post(f"/partners/{p}/assignments", {"project_id": w.project(), "activities": [{"activity": "Mounting", "quantity": 1}]}, want=400)


def test_a_job_with_money_on_it_is_closed_not_cancelled(w):
    p = partner(w)
    a, b = job(w, p), job(w, p, qty=3)
    w.post(f"/partners/{p}/payments", {"assignment_id": a, "amount": 500, "mode": "bank"})
    w.put(f"/partners/assignments/{a}", {"status": "cancelled"}, want=400)
    w.put(f"/partners/assignments/{a}", {"status": "finished"}, want=400)
    w.put(f"/partners/assignments/{b}", {"status": "cancelled"})
    s = w.get(f"/partners/{p}")
    assert s["running_balance"] == 8500 and s["lifetime_business"] == 10000        # the cancelled one owes nothing


# ── approvals ──

def test_the_inbox_shows_only_what_someone_here_can_decide(w):
    for c in ("purchase_orders", "projects", "action_requests", "approvals", "deletion_requests"):
        w.run(db[c].delete_many({}))
    w.add("purchase_orders", po_number="P00019", status="pending", source="odoo", odoo_state="draft", supplier_name="SOME SOLAR", items=[], created_at="2026-06-21T00:00:00+00:00")
    assert w.get("/approvals/inbox")["total"] == 0 and w.get("/approvals/inbox/count")["count"] == 0      # a price enquiry in Odoo is decided there
    pid = w.project(status="submitted")
    box = w.get("/approvals/inbox")
    assert box["total"] == box["to_decide"] == 1 and box["items"][0]["data"]["price"] == 100000
    assert w.get("/dashboard/stats")["pending_approvals"] == 1 == w.get("/approvals/pending-count")["count"]
    assert w.get("/approvals/inbox/count", by=w.people["ravi"])["count"] == 0
    w.post(f"/approvals/inbox/project_submission/{pid}/approve")
    assert w.one("projects", pid)["status"] == "approved" and w.get("/approvals/inbox")["total"] == 0


def test_a_manager_cannot_wave_through_their_own_request(w):
    i = w.item(qty=5)
    meera, kumar = w.people["meera"], w.people["kumar"]
    ask = w.post("/approvals", {"type": "inventory_edit", "entity_type": "inventory_item", "entity_id": i, "description": "Recount", "data_payload": {"quantity": 9}}, by=meera)["id"]
    mine = next(x for x in w.get("/approvals/inbox", by=meera)["items"] if x["id"] == ask)
    assert mine["mine"] and not mine["can_act"] and "someone else" in mine["why_not"]
    w.put(f"/approvals/{ask}/approve", by=meera, want=403)
    w.put(f"/approvals/{ask}/approve", by=kumar)
    assert w.stock(i) == 9
    assert w.get(f"/inventory/items/{i}")["transactions"][0]["left"] == 9                      # and the change is in the item's own history


def test_two_approvals_at_once_run_the_action_once(w):
    i = w.item(qty=5)
    ask = w.post("/approvals", {"type": "inventory_edit", "entity_type": "inventory_item", "entity_id": i, "data_payload": {"quantity": 12}}, by=w.people["ravi"])["id"]

    async def go():
        return await asyncio.gather(*(c.put(f"/api/approvals/{ask}/approve") for c in (w.admin, w.people["kumar"])))
    assert sorted(r.status_code for r in w.run(go())) == [200, 400]
    assert w.stock(i) == 12


def test_a_failed_action_stays_waiting(w):
    ask = w.post("/approvals", {"type": "quotation_approval", "entity_type": "project", "entity_id": w.project(price=0, gst=0, status="draft")}, by=w.people["ravi"])["id"]
    w.put(f"/approvals/{ask}/approve", want=409)          # no price: it isn't approved, and the request isn't lost
    assert w.one("approvals", ask)["status"] == "pending"
    w.put(f"/approvals/{ask}/reject", {"reason": "Price it first"})


def test_role_changes_are_for_an_admin(w):
    w.post("/approvals", {"type": "user_access_change", "data_payload": {"user_id": "x", "new_role": "owner"}}, by=w.people["ravi"], want=400)
    uid = str(w.run(db.users.find_one({"email": {"$regex": "^ravi"}}))["_id"])
    ask = w.post("/approvals", {"type": "user_access_change", "data_payload": {"user_id": uid, "new_role": "manager"}}, by=w.people["ravi"])["id"]
    w.put(f"/approvals/{ask}/approve", by=w.people["kumar"], want=403)
    assert not next(x for x in w.get("/approvals/inbox", by=w.people["kumar"])["items"] if x["id"] == ask)["can_act"]
    w.put(f"/approvals/{ask}/reject", {"reason": "No"})


def test_history_marks_what_one_person_asked_and_approved(w):
    rows = w.get("/approvals/inbox/history")
    ours = [r for r in rows if r["source"] == "approval"]
    assert ours and all(not r["same_person"] for r in ours) and {r["status"] for r in ours} == {"approved", "rejected"}
