"""The overdraft is its own account: the limit, what is used and what is left to use, never mixed with the bank balance."""
from datetime import timedelta

import pytest

from inproc import World, db
from dates import today_ist

TODAY = today_ist()
DAY = lambda n: (TODAY - timedelta(days=n)).isoformat()  # noqa: E731


@pytest.fixture(scope="module")
def w():
    with World("overdraft") as world:
        world.empty()
        yield world


def _od(w, **more):
    r = w.run(w.admin.post("/api/loans", json={"lender": "Example Bank", "loan_type": "od_cc", "principal": 4500000, "disbursed_amount": 4500000, "disbursal_date": DAY(60), "interest_rate": 12, **more}))
    assert r.status_code == 200, r.text
    return r.json()


def _overview(w):
    r = w.run(w.admin.get("/api/accounts/overview"))
    assert r.status_code == 200, r.text
    return r.json()


def test_no_overdraft_nothing_offered(w):
    assert w.run(w.admin.get("/api/accounts/ways")).json() == {"overdraft": False}
    r = w.run(w.admin.post("/api/accounts", json={"entry_type": "operational_expense", "entry_date": DAY(0), "amount": 100, "description": "Tea", "paid_by": "od"}))
    assert r.status_code == 400 and "Loans page" in r.json()["detail"]
    assert _overview(w)["overdrafts"] == []


def test_limit_used_and_available(w):
    od = _od(w)
    assert w.run(w.admin.get("/api/accounts/ways")).json() == {"overdraft": True}
    v = _overview(w)["overdrafts"][0]
    assert (v["limit"], v["entered"]) == (4500000, False)          # the limit typed as "used" isn't a balance
    # what the bank statement says
    r = w.run(w.admin.post(f"/api/loans/{od['id']}/payments", json={"kind": "balance", "amount": 3888223, "date": DAY(10)}))
    assert r.status_code == 200, r.text
    v = _overview(w)["overdrafts"][0]
    assert (v["limit"], v["used"], v["available"], v["used_pct"], v["entered"], v["as_of"]) == (4500000, 3888223, 611777, 86.4, True, DAY(10))
    assert v["interest_month"] == round(3888223 * 12 / 1200, 2)

    # a supplier paid from the overdraft raises what is used, and leaves the bank balance alone
    w.run(w.admin.post("/api/accounts", json={"entry_type": "account_balance", "entry_date": DAY(10), "amount": 300000}))
    w.run(w.admin.post("/api/accounts", json={"entry_type": "vendor_payment", "entry_date": DAY(5), "amount": 100000, "vendor_name": "Example Panels", "paid_by": "od"}))
    o = _overview(w)
    assert (o["overdrafts"][0]["used"], o["overdrafts"][0]["available"], o["bank"]["amount"]) == (3988223, 511777, 300000)
    # a customer's money that went into it lowers it
    c = w.run(w.admin.post("/api/credits", json={"customer_name": "Example Mills", "customer_phone": "9000000001", "total_amount": 50000})).json()["id"]
    assert w.run(w.admin.post("/api/accounts/receive", json={"against": "credit", "id": c, "amount": 50000, "mode": "od"})).status_code == 200
    assert _overview(w)["overdrafts"][0]["used"] == 3938223


def test_moving_money_between_our_accounts(w):
    od = w.run(w.admin.get("/api/loans")).json()["rows"][0]
    before = _overview(w)
    send = lambda d, amt: w.run(w.admin.post("/api/accounts", json={"entry_type": "transfer", "entry_date": DAY(1), "amount": amt, "direction": d}))  # noqa: E731
    assert send("od_to_bank", 40000).status_code == 200
    o = _overview(w)
    assert o["overdrafts"][0]["used"] == before["overdrafts"][0]["used"] + 40000 and o["bank"]["amount"] == before["bank"]["amount"] + 40000
    assert send("bank_to_od", 15000).status_code == 200
    assert send("cash_to_od", 500).status_code == 200
    o = _overview(w)
    assert o["overdrafts"][0]["used"] == before["overdrafts"][0]["used"] + 24500 and o["bank"]["amount"] == before["bank"]["amount"] + 25000
    assert o["cash"]["amount"] == before["cash"]["amount"] - 500
    # neither a cost nor income
    assert o["month"]["costs"] == before["month"]["costs"]
    r = send("od_to_bank", 5000000)
    assert r.status_code == 400 and "left to use" in r.json()["detail"]
    assert send("bank_to_bank", 5).status_code == 400
    # the loan's own page tells the same story, with the payments made on other pages
    l = w.run(w.admin.get(f"/api/loans/{od['id']}")).json()
    assert (l["outstanding"], l["available"], l["limit"]) == (o["overdrafts"][0]["used"], o["overdrafts"][0]["available"], 4500000)
    assert any(p["kind"] == "spent" and p["auto"] and "Example Panels" in p["what"] for p in l["payments"])


def test_interest_is_taken_from_the_overdraft_itself(w):
    od = w.run(w.admin.get("/api/loans")).json()["rows"][0]
    before = _overview(w)
    assert w.run(w.admin.post(f"/api/loans/{od['id']}/payments", json={"kind": "interest", "amount": 35000, "date": DAY(0)})).status_code == 200
    o = _overview(w)
    assert o["overdrafts"][0]["used"] == before["overdrafts"][0]["used"] + 35000 and o["bank"]["amount"] == before["bank"]["amount"]
    assert o["month"]["costs"] == before["month"]["costs"] + 35000
    # a new statement wins over the arithmetic
    w.run(w.admin.post(f"/api/loans/{od['id']}/payments", json={"kind": "balance", "amount": 4000000, "date": DAY(0)}))
    assert _overview(w)["overdrafts"][0]["used"] == 4000000
    # our own money in the account: more is left than the limit
    w.run(w.admin.post(f"/api/loans/{od['id']}/payments", json={"kind": "balance", "amount": -2500, "date": DAY(0)}))
    v = _overview(w)["overdrafts"][0]
    assert (v["used"], v["available"], v["interest_month"]) == (-2500, 4502500, 0)


def test_the_ceo_report_keeps_them_apart(w):
    r = w.run(w.admin.get("/api/reports/ceo")).json()["headline"]
    assert r["overdraft"]["limit"] == 4500000 and r["overdraft"]["available"] == 4502500 and r["bank"]["value"] != r["overdraft"]["available"]


def test_who_sees_the_figures(w):
    m = w.person("mona", "manager")
    r = w.run(m.get("/api/accounts/overview"))
    assert r.status_code == 200 and r.json()["overdrafts"] == []           # loans are for admins unless Permissions says otherwise
    assert w.run(m.get("/api/accounts/ways")).json() == {"overdraft": True}
    s = w.person("sam")
    assert w.run(s.get("/api/accounts/ways")).status_code == 200


def test_emi_loans_are_as_before(w):
    r = w.run(w.admin.post("/api/loans", json={"lender": "Van Finance", "loan_type": "vehicle", "principal": 100000, "disbursal_date": DAY(40), "interest_rate": 12, "tenure_months": 12})).json()
    assert "limit" not in r and r["outstanding"] == 100000
    assert w.run(w.admin.post(f"/api/loans/{r['id']}/payments", json={"kind": "repayment", "amount": 10, "date": DAY(0)})).status_code == 400
    p = w.run(w.admin.post(f"/api/loans/{r['id']}/payments", json={"kind": "emi", "amount": r["emi_amount"], "date": DAY(5)})).json()
    assert p["outstanding"] < 100000 and p["payments"][0]["interest_part"] == 1000
    assert w.run(w.admin.post(f"/api/loans/{r['id']}/payments", json={"kind": "interest", "amount": 10, "via": "od", "date": DAY(0)})).status_code == 400
