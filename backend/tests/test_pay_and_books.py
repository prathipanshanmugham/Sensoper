"""Pay reaches the accounts: advances, cash pay, held salaries, deposits, and commission on a payment that came back."""
from datetime import date, datetime, timedelta, timezone

import pytest
from bson import ObjectId
from inproc import World, db

import money

TODAY = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
DAY, LAST = TODAY.isoformat(), (TODAY.replace(day=1) - timedelta(days=1))
MONTH = LAST.strftime("%Y-%m")


@pytest.fixture(scope="module")
def w():
    with World("paybooks") as world:
        def clean():
            world.empty()
            for c in ("payroll_runs", "payroll_profiles", "payroll_settings", "pay_advances", "pay_extras", "commission_rules", "commission_links", "account_entries", "notifications"):
                world.run(db[c].delete_many({}))
        clean()
        for n in ("anbu", "bharath", "chitra"):
            world.person(n)
            world.run(db.users.update_one({"email": f"{n}.{world.tag}@example.com"}, {"$set": {"created_at": "2024-01-01T00:00:00+00:00", "joining_date": "2024-01-01"}}))
            world.post(f"/payroll/people/{uid(world, n)}/salary", {"effective_from": "2024-01", "basic": 15000, "hra": 5000})
        yield world
        clean()


def uid(w, name):
    return str(w.run(db.users.find_one({"email": f"{name}.{w.tag}@example.com"}))["_id"])


def paid_out(w, kind):
    return [(r["mode"], r["amount"]) for r in w.run(money.outflows(db, None, DAY, DAY)) if r["kind"] == kind]


def test_an_advance_is_money_paid_out(w):
    a = uid(w, "anbu")
    body = {"user_id": a, "amount": 5000, "given_on": DAY, "monthly": 2000, "start_month": MONTH, "reason": "Rent"}
    w.post("/payroll/advances", {**body, "given_on": (TODAY + timedelta(days=1)).isoformat()}, want=400)
    w.post("/payroll/advances", {**body, "paid_by": "cash"})
    w.post("/payroll/advances", {**body, "amount": 700, "monthly": 700})                 # typed in Accounts already: not counted twice
    assert paid_out(w, "advance") == [("cash", 5000)]


def test_each_salary_leaves_where_it_was_paid_from(w):
    w.put(f"/payroll/people/{uid(w, 'bharath')}", {"pay_mode": "cash"})
    w.post("/payroll/runs", {"month": MONTH})
    w.put(f"/payroll/runs/{MONTH}/lines/{uid(w, 'chitra')}", {"hold": True})
    r = w.post(f"/payroll/runs/{MONTH}/approve")
    net = {x["name"].split()[0]: x["net"] for x in r["lines"]}
    w.post(f"/payroll/runs/{MONTH}/paid", {"paid_on": (TODAY + timedelta(days=2)).isoformat()}, want=400)
    w.post(f"/payroll/runs/{MONTH}/paid", {"paid_on": DAY, "mode": "bank"})
    assert sorted(paid_out(w, "salary")) == sorted([("bank", net["Anbu"]), ("cash", net["Bharath"])])
    w.post(f"/payroll/runs/{MONTH}/release/{uid(w, 'anbu')}", {"paid_on": DAY}, want=400)          # not on hold
    w.post(f"/payroll/runs/{MONTH}/release/{uid(w, 'chitra')}", {"paid_on": DAY, "mode": "upi"})
    assert sorted(paid_out(w, "salary")) == sorted([("bank", net["Anbu"]), ("cash", net["Bharath"]), ("upi", net["Chitra"])])
    w.post(f"/payroll/runs/{MONTH}/release/{uid(w, 'chitra')}", {"paid_on": DAY}, want=400)
    assert w.run(db.pay_advances.find_one({"user_id": uid(w, "anbu"), "amount": 5000}))["recovered"] == 2000


def test_a_deposit_is_entered_once(w):
    r = w.get(f"/payroll/runs/{MONTH}")
    t = r["totals"]
    assert r["to_deposit"]["pf"] == t["pf_ee"] + t["pf_er_epf"] + t["eps"] > 0
    w.post(f"/payroll/runs/{MONTH}/deposit", {"what": "pf", "paid_on": DAY, "mode": "bank", "reference": "TRRN 1"})
    w.post(f"/payroll/runs/{MONTH}/deposit", {"what": "pf", "paid_on": DAY}, want=400)
    rows = w.run(db.account_entries.find({"payroll_deposit": "pf"}).to_list(None))
    assert len(rows) == 1 and rows[0]["amount"] == r["to_deposit"]["pf"] and rows[0]["entry_type"] == "operational_expense"
    w.delete(f"/accounts/{rows[0]['_id']}")                                                  # taken out of the accounts: it can be entered again
    w.post(f"/payroll/runs/{MONTH}/deposit", {"what": "pf", "paid_on": DAY, "mode": "bank"})


def test_commission_on_a_cancelled_payment_is_taken_back(w):
    a, this = uid(w, "anbu"), TODAY.strftime("%Y-%m")
    w.post("/payroll/commission/rules", {"name": "Two percent", "mode": "percent", "percent": 2, "base": "with_gst"})
    p = w.project(100000, 5000, created_by=a)
    pay = w.add("payments", project_id=p, amount=50000, payment_method="cheque", paid_on=DAY, created_at=f"{DAY}T05:00:00+00:00")
    assert w.post("/payroll/commission/approve", {"month": this})["total"] == 1000
    w.run(db.payments.update_one({"_id": ObjectId(pay)}, {"$set": {"voided": True}}))
    w.run(db.recent_saves.delete_many({}))
    back = w.get("/payroll/commission", month=this)["to_take_back"]
    assert [(b["user_id"], b["amount"]) for b in back] == [(a, 1000)]
    assert w.post("/payroll/commission/approve", {"month": this})["total"] == -1000
    x = w.run(db.pay_extras.find_one({"source": "commission_back"}))
    assert x["kind"] == "deduction" and x["amount"] == 1000 and x["status"] == "approved"
    assert not w.get("/payroll/commission", month=this)["to_take_back"]
