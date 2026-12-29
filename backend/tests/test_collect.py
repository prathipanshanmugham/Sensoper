"""Customers who owe money: one row each, how old the money is, what they promised, and whether it came."""
from datetime import timedelta

import pytest
from inproc import World, db

import collect
import money
from dates import today_ist

T = today_ist()
ago = lambda n: (T - timedelta(days=n)).isoformat()  # noqa: E731


@pytest.fixture(scope="module")
def w():
    with World("collect") as world:
        world.empty()
        for c in ("due_calls", "customer_credits", "credit_payments", "projects", "sales", "payments", "amc_contracts"):
            world.run(db[c].delete_many({}))
        world.person("nomoney", "staff")
        yield world


def due(w, name, phone, amount, days, **x):
    return w.post("/credits", {"customer_name": name, "customer_phone": phone, "total_amount": amount, "bill_date": ago(days), **x})["id"]


def row(w, name):
    return next((r for r in w.get("/accounts/collect")["rows"] if r["name"] == name), None)


def said(w, key, **x):
    return w.post("/accounts/collect/said", {"key": key, **x})


def test_one_row_for_each_customer(w):
    due(w, "Kumar", "98765 43210", 50000, 100)
    due(w, "Kumar", "", 10000, 40)                       # no phone on this one: the same Kumar
    due(w, "Kumar", "+91 9876543210", 5000, 2)
    due(w, "Priya", "9123456780", 20000, 5)
    d = w.get("/accounts/collect")
    k, p = row(w, "Kumar"), row(w, "Priya")
    assert len(d["rows"]) == 2 and (k["owed"], k["late"], len(k["bills"]), k["age_days"], k["overdue_days"]) == (65000, 60000, 3, 100, 70)
    assert k["bands"] == {"0_30": 5000, "31_60": 10000, "61_90": 0, "90_plus": 50000} and k["state"] == "today" and "Nobody has asked" in k["why"]
    assert p["state"] == "later" and p["late"] == 0 and p["next_on"] == (T + timedelta(days=25)).isoformat()
    s, owed = d["summary"], w.get("/accounts/dues")["summary"]
    assert (s["total"], s["late"], s["customers"], s["today"], s["never_asked"]) == (85000, 60000, 2, 1, 1) == (owed["total"], owed["overdue"], owed["customers"], 1, 1)
    assert sum(r["bands"][b["key"]] for r in d["rows"] for b in d["bands"]) == s["total"]


def test_a_promise_is_kept_when_the_money_comes(w):
    key = row(w, "Kumar")["key"]
    assert w.post("/accounts/collect/said", {"key": key, "said": "promised"}, want=400) and w.post("/accounts/collect/said", {"key": key, "said": "promised", "promise_on": ago(1)}, want=400)
    assert w.post("/accounts/collect/said", {"key": key, "said": "promised", "promise_on": T.isoformat(), "promise_amount": 999999}, want=400)
    on = (T + timedelta(days=3)).isoformat()
    r = said(w, key, said="promised", promise_on=on, promise_amount=30000, text="After the harvest")
    assert "₹30,000" in r["message"]
    k = row(w, "Kumar")
    assert (k["state"], k["next_on"], k["promise"]["result"]) == ("promised", on, "waiting") and w.get("/accounts/collect")["summary"]["promised_amount"] == 30000
    big = next(b for b in k["bills"] if b["total"] == 50000)
    w.post("/accounts/receive", {"against": "credit", "id": big["id"], "amount": 30000, "mode": "upi"})
    k = row(w, "Kumar")
    assert k["promise"]["result"] == "kept" and k["promise"]["got"] == 30000 and k["state"] == "today" and k["why"] == "Paid ₹30,000, but ₹30,000 is late" and k["kept"] == 1


def test_a_broken_promise_comes_back_the_next_day(w):
    key = due(w, "Selvi", "9000011111", 40000, 60) and row(w, "Selvi")["key"]
    i = said(w, key, said="promised", promise_on=T.isoformat(), promise_amount=40000)["id"]
    assert row(w, "Selvi")["state"] == "today" and "for today" in row(w, "Selvi")["why"]
    w.run(db.due_calls.update_one({"_id": w.one("due_calls", i)["_id"]}, {"$set": {"promise_on": ago(2), "day": ago(9), "at": f"{ago(9)}T05:00:00+00:00"}}))
    s = row(w, "Selvi")
    assert s["promise"]["result"] == "broken" and "nothing came" in s["why"] and s["state"] == "today" and w.get("/accounts/collect")["rows"][0]["name"] == "Selvi" and w.get("/accounts/collect")["summary"]["not_kept"] == 1
    w.post("/accounts/receive", {"against": "credit", "id": s["bills"][0]["id"], "amount": 15000, "mode": "cash", "paid_on": ago(3)})          # typed today, came in time
    s = row(w, "Selvi")
    assert s["promise"]["result"] == "part" and "₹15,000 came" in s["why"]
    said(w, key, said="promised", promise_on=(T + timedelta(days=6)).isoformat(), promise_amount=25000)
    said(w, key, how="message", said="reminded")          # a reminder doesn't change the day they promised
    assert row(w, "Selvi")["state"] == "promised" and row(w, "Selvi")["next_on"] == (T + timedelta(days=6)).isoformat()
    said(w, key, said="later")          # a later call does
    s = row(w, "Selvi")
    assert s["state"] == "later" and s["next_on"] > T.isoformat() and s["why"].startswith("Asked for time")
    one = w.get(f"/accounts/collect/customer?key={key}")
    assert [c["said"] for c in one["calls"]] == ["later", "reminded", "promised", "promised"] and all(c["mine"] for c in one["calls"])


def test_judging(w):
    call = lambda d, on, amt: {"day": ago(d), "at": f"{ago(d)}T06:00:00+00:00", "promise_on": ago(on), "promise_amount": amt}  # noqa: E731
    pay = lambda d, amt, at=None: {"day": ago(d), "at": at or f"{ago(d)}T09:00:00+00:00", "amount": amt}  # noqa: E731
    got = lambda calls, pays: [(c["result"], c["got"]) for c in collect.judge(calls, pays, T.isoformat())]  # noqa: E731
    assert got([call(20, 10, 100)], [pay(8, 100)]) == [("late", 100)]
    assert got([call(20, 10, 100), call(15, 5, 100)], [pay(17, 40), pay(6, 100)]) == [("moved", 40), ("kept", 100)]
    assert got([call(20, 10, 100), call(9, -3, 100)], []) == [("broken", 0), ("waiting", 0)]
    assert got([call(20, 10, 100)], [pay(20, 100, f"{ago(20)}T05:00:00+00:00")]) == [("broken", 0)]          # paid before the call, the same morning
    assert got([call(20, 10, 100)], [pay(60, 100, f"{ago(15)}T05:00:00+00:00")]) == [("broken", 0)]          # an old payment typed late


def test_two_people_of_one_name_stay_two(w):
    due(w, "Ravi", "9000022222", 1000, 50)
    due(w, "Ravi", "9000033333", 2000, 50)
    due(w, "Ravi", "", 400, 50)
    rs = [r for r in w.get("/accounts/collect")["rows"] if r["name"] == "Ravi"]
    assert sorted(r["owed"] for r in rs) == [400, 1000, 2000]
    a = next(r for r in rs if r["owed"] == 1000)
    said(w, a["key"], said="no_answer")
    after = {r["owed"]: r for r in w.get("/accounts/collect")["rows"] if r["name"] == "Ravi"}
    assert after[1000]["last"] and not after[2000]["last"] and not after[400]["last"]


def test_the_reminder_and_the_bell(w):
    w.run(db.company_profiles.update_many({}, {"$set": {"bank_details": {"upi_id": "sensoper@bank", "account_number": "0011", "ifsc_code": "EXAM0001234"}}}))
    key = row(w, "Kumar")["key"]
    text = w.get(f"/accounts/collect/customer?key={key}")["reminder"]
    assert "₹30,000 is due on these bills" in text and "due since" in text and "Hello Kumar" in text
    from core import get_permissions
    w.run(db.notifications.delete_many({"kind": "collections"}))
    w.run(collect.remind(db, get_permissions))
    import follow_ups
    note = w.run(db.notifications.find_one({"kind": "collections"}))
    if w.run(follow_ups.working_days(db, T, 1))[0] == T:
        assert note and note["title"].startswith("Ask ") and "show=today" in note["link"]
        staff = str(w.run(db.users.find_one({"role": "staff", "email": {"$regex": "nomoney"}}))["_id"])
        assert not w.run(db.notifications.find_one({"kind": "collections", "user_id": staff}))


def test_who_may(w):
    key = row(w, "Priya")["key"]
    w.get("/accounts/collect", by=w.people["nomoney"], want=403)
    w.post("/accounts/collect/said", {"key": key, "said": "later"}, by=w.people["nomoney"], want=403)
    i = said(w, key, said="other", text="Will call us")["id"]
    w.post("/accounts/collect/said", {"key": key, "said": "other"}, want=400)
    assert row(w, "Priya")["why"].startswith("Will call us")
    w.delete(f"/accounts/collect/said/{i}")
    assert row(w, "Priya")["last"] is None
    w.post("/accounts/collect/said", {"key": "nobody", "said": "later"}, want=404)
    assert money.by_customer([]) == {}


def test_the_report(w):
    r = w.get("/reports/customer_credit")
    assert r["tabs"][:2] == ["ageing", "to_collect"] and r["tab"] == "ageing"
    k = next(x for x in r["rows"] if x["customer"] == "Kumar")
    assert (k["over_90_days_amount"], k["from_31_to_60_days_amount"], k["up_to_30_days_amount"], k["promise"], k["promised_amount"]) == (20000, 10000, 5000, "Kept", 30000)
    assert sum(x["total"] for x in r["rows"]) == r["summary"]["outstanding"]
    p = w.get("/reports/customer_credit?tab=promises")["rows"]
    assert {x["result"] for x in p} >= {"Kept", "Waiting"} and next(x for x in p if x["customer"] == "Kumar")["came_amount"] == 30000
    assert any(x["said"] == "Reminder sent" and x["how"] == "Message" for x in w.get("/reports/customer_credit?tab=calls")["rows"])
    assert w.get(f"/reports/customer_credit?tab=calls&date_to={ago(30)}")["rows"] == []
