"""Money in and out: every receipt once, dues that go down when paid, and cash and bank balances that follow by themselves."""
from datetime import timedelta

import pytest
from inproc import World, db

import money
from dates import today_ist

TODAY = today_ist().isoformat()


def ago(n):
    return (today_ist() - timedelta(days=n)).isoformat()


@pytest.fixture(scope="module")
def w():
    with World("money-moves") as world:
        world.run(db.account_entries.delete_many({}))
        world.post("/accounts", {"entry_type": "cash_on_hand", "entry_date": ago(20), "amount": 10000})
        world.post("/accounts", {"entry_type": "account_balance", "entry_date": ago(20), "amount": 50000})
        yield world


def cash(w):
    return w.get("/accounts/cash-book")["amount"]


def bank(w):
    return w.get("/accounts/cash-book", wallet="bank")["amount"]


def owed(w):
    return w.get("/accounts/dues")["summary"]["total"]


def test_ways_of_paying_are_one_word_each():
    assert [money.mode_of(x) for x in ("bank_transfer", "NEFT", "Bank Transfer", "GPay", "cash", "", None, "barter")] == ["bank", "bank", "bank", "upi", "cash", "other", "other", "other"]


def test_expense_and_receipt_move_the_right_balance(w):
    c, b = cash(w), bank(w)
    w.post("/accounts", {"entry_type": "operational_expense", "entry_date": TODAY, "amount": 300, "description": "Auto", "paid_by": "cash"})
    w.post("/accounts", {"entry_type": "vendor_payment", "entry_date": TODAY, "amount": 20000, "vendor_name": "Blue Sky Traders", "paid_by": "bank"})
    w.post("/accounts/receive", {"against": "other", "amount": 22000, "mode": "upi", "category": "interest", "notes": "Interest"})
    w.post("/accounts", {"entry_type": "transfer", "entry_date": TODAY, "amount": 2000, "direction": "cash_to_bank"})
    assert cash(w) == c - 300 - 2000
    assert bank(w) == b - 20000 + 22000 + 2000
    out = w.get("/accounts/money-out")
    assert out["costs"] < out["total"]          # paying a supplier isn't a running cost


def test_a_wrong_entry_is_refused(w):
    for bad in ({"entry_type": "operational_expense", "entry_date": TODAY, "amount": -5}, {"entry_type": "operational_expense", "entry_date": "tomorrow", "amount": 5},
                {"entry_type": "cash_on_hand", "entry_date": (today_ist() + timedelta(days=1)).isoformat(), "amount": 5}, {"entry_type": "cash_on_hand", "entry_date": TODAY, "amount": -1},
                {"entry_type": "gold", "entry_date": TODAY, "amount": 5}, {"entry_type": "operational_expense", "entry_date": TODAY, "amount": 5, "paid_by": "barter"}):
        w.post("/accounts", bad, want=400)


def test_due_paid_in_parts_then_undone(w):
    due = w.post("/credits", {"customer_name": "Prabhu", "customer_phone": "98765 00000", "total_amount": 10000, "bill_date": ago(60)})["id"]
    row = next(r for r in w.get("/credits") if r["id"] == due)
    assert row["status"] == "overdue" and row["days_overdue"] == 30        # no date agreed: 30 days after the bill
    o, c = owed(w), cash(w)
    w.post(f"/credits/{due}/pay", {"credit_id": due, "amount": 4000, "payment_method": "cash", "paid_on": ago(1)})
    w.post(f"/credits/{due}/pay", {"credit_id": due, "amount": 4000, "payment_method": "cash", "paid_on": ago(1)}, want=409)      # the same click twice
    w.post(f"/credits/{due}/pay", {"credit_id": due, "amount": 7000, "payment_method": "cash"}, want=400)                         # more than is due
    assert owed(w) == o - 4000 and cash(w) == c + 4000
    w.delete(f"/credits/{due}", want=400)                                   # the money received would vanish from the cash book
    p = w.get(f"/credits/{due}/payments")[0]
    w.post("/accounts/receipts/void", {"kind": "credit", "id": p["id"], "reason": ""}, want=400)
    w.post("/accounts/receipts/void", {"kind": "credit", "id": p["id"], "reason": "Typed twice"})
    assert owed(w) == o and cash(w) == c
    assert w.get(f"/credits/{due}/payments")[0]["voided"] is True
    w.post(f"/credits/{due}/pay", {"credit_id": due, "amount": 10000, "payment_method": "neft"})
    assert next(r for r in w.get("/credits", status="closed") if r["id"] == due)["balance"] == 0


def test_project_payments_reduce_what_is_owed(w):
    p = w.project(price=185000, gst=8810, subsidy=78000, status="completed", completed_at="2026-06-20T06:00:00+00:00")
    m = w.get(f"/payments/project/{p}/summary")
    assert m["price"] == 185000 and m["customer_due"] == 185000            # the ₹78,000 subsidy goes to the customer's bank, not off our bill
    o, b = owed(w), bank(w)
    pay = w.post("/payments", {"project_id": p, "amount": 100000, "payment_method": "bank_transfer", "reference": "UTR1"})["id"]
    assert owed(w) == o - 100000 and bank(w) == b + 100000
    w.post("/payments", {"project_id": p, "amount": 90000, "payment_method": "cash"}, want=400)
    w.post(f"/payments/{pay}/void", {"reason": "Wrong project"})
    assert owed(w) == o and bank(w) == b
    pump = w.project(price=300000, gst=10000, subsidy=180000, status="completed", solar_system={"system_type": "solar-pump"}, completed_at="2026-06-20T06:00:00+00:00")
    m = w.get(f"/payments/project/{pump}/summary")
    assert m["customer_total"] == 120000 and m["subsidy_total"] == 180000   # PM-KUSUM pays its share to the installer
    w.post("/payments", {"project_id": pump, "amount": 180000, "payment_method": "bank", "payer": "subsidy"})
    assert w.get(f"/payments/project/{pump}/summary")["due"] == 120000


def test_running_projects_are_not_late_bills(w):
    before = w.get("/accounts/dues")["summary"]
    w.project(price=50000, gst=2000, status="approved")
    after = w.get("/accounts/dues")["summary"]
    assert after["total"] == before["total"] and after["running"] == before["running"] + 50000


def test_amc_payment(w):
    c = w.add("amc_contracts", customer_name="AMC Cust", contract_number="AMC-T1", start_date=ago(40), duration_months=12, annual_value=10000, status="active", billing_frequency="annual")
    o = owed(w)
    row = next(r for r in w.get("/accounts/dues")["rows"] if r["id"] == c)
    assert row["total"] == 11800 and row["overdue_days"] == 10              # ₹10,000 a year + 18% GST, 30 days to pay
    out = w.post("/accounts/receive", {"against": "amc", "id": c, "amount": 11800, "mode": "upi"})
    assert out["balance"] == 0 and owed(w) == o - 11800


def test_old_balance_entry_becomes_a_receipt(w):
    due = w.post("/credits", {"customer_name": "Kumar", "total_amount": 110000, "bill_date": ago(100)})["id"]
    entry = w.post("/accounts", {"entry_type": "account_balance", "entry_date": ago(2), "amount": 50000, "description": "Kumar balance amount"})["id"]
    assert any(e["id"] == entry for e in w.get("/accounts/old-receipts"))
    o = owed(w)
    w.post(f"/accounts/{entry}/to-receipt", {"against": "credit", "id": due, "mode": "bank"})
    assert owed(w) == o - 50000 and not w.one("account_entries", entry)
    assert w.get(f"/credits/{due}/payments")[0]["paid_on"] == ago(2)


def test_due_moves_onto_its_project(w):
    p = w.project(price=300000, gst=15000, status="completed", completed_at="2026-06-20T06:00:00+00:00")
    due = w.post("/credits", {"customer_name": "Green Lamp", "total_amount": 300000, "bill_date": ago(30)})["id"]
    w.post(f"/credits/{due}/pay", {"credit_id": due, "amount": 100000, "payment_method": "bank"})
    o, b = owed(w), bank(w)
    w.post(f"/credits/{due}/move-to-project", {"project_id": p})
    assert owed(w) == o - 300000 and bank(w) == b                            # owed once now, and the ₹1,00,000 is still in the bank
    assert w.get(f"/payments/project/{p}/summary")["due"] == 200000


def test_write_off(w):
    due = w.post("/credits", {"customer_name": "Gone", "total_amount": 700})["id"]
    o = owed(w)
    w.post(f"/credits/{due}/write-off", {"reason": ""}, want=400)
    w.post(f"/credits/{due}/write-off", {"reason": "Discount agreed"})
    assert owed(w) == o - 700


def test_staff_and_other_branches(w):
    north, south = w.add("locations", name="North", active=True), w.add("locations", name="South", active=True)
    mgr = w.person("mgr", "manager", north)
    mine = w.add("customer_credits", customer_name="N", total_amount=100, amount_paid=0, status="open", location_id=north, created_at=f"{TODAY}T05:00:00+00:00")
    other = w.add("customer_credits", customer_name="S", total_amount=100, amount_paid=0, status="open", location_id=south, created_at=f"{TODAY}T05:00:00+00:00")
    ids = {r["id"] for r in w.get("/accounts/dues", by=mgr)["rows"]}
    assert mine in ids and other not in ids
    w.post("/accounts/receive", {"against": "credit", "id": other, "amount": 10}, by=mgr, want=404)
    staff = w.person("stf", "staff", north)
    w.post("/accounts/receive", {"against": "credit", "id": mine, "amount": 10}, by=staff, want=403)
    # salaries are admin-only: a manager sees the amount leave the bank, not what it was
    w.add("payroll_runs", month="2026-11", status="paid", paid_on=TODAY, paid_mode="bank", totals={"to_pay": 45000}, updated_at=f"{TODAY}T06:00:00+00:00")
    assert any(ln["what"].startswith("Salaries") for ln in w.get("/accounts/cash-book", wallet="bank")["lines"])
    assert not any("Salaries" in ln["what"] for ln in w.get("/accounts/cash-book", by=mgr, wallet="bank")["lines"])


def test_overview_adds_up(w):
    o = w.get("/accounts/overview")
    ins, outs = w.get("/accounts/money-in"), w.get("/accounts/money-out")
    assert o["month"]["in"] == ins["total"] and o["month"]["out"] == outs["total"]
    assert o["cash"]["amount"] == cash(w) and o["bank"]["amount"] == bank(w) and o["owed"]["total"] == owed(w)


def test_loan_payment_splits_interest_and_principal(w):
    loan = w.add("loans", lender="Bank", loan_type="term", principal=100000, disbursed_amount=100000, disbursal_date=ago(30), interest_rate=12, status="active")
    w.add("loan_payments", loan_id=loan, date=TODAY, amount=10000, kind="emi", created_at=f"{TODAY}T06:30:00+00:00")
    rows = [r for r in w.get("/accounts/money-out")["rows"] if r["kind"].startswith("loan")]
    assert round(sum(r["amount"] for r in rows), 2) == 10000
    interest = next(r for r in rows if r["kind"] == "loan_interest")
    assert interest["cost"] is True and 900 < interest["amount"] < 1100
    assert next(r for r in rows if r["kind"] == "loan_principal")["cost"] is False


def test_gst_month(w):
    it = w.item(qty=10, cost=1000)
    before = w.get("/accounts/gst")["months"][0]
    w.sale([w.line(it, 1, 10000)])
    w.add("purchase_orders", po_number="P1", status="completed", supplier_name="V", items=[{"name": "x", "qty": 1, "unit_price": 5000, "gst_pct": 18}], created_at=f"{TODAY}T06:00:00+00:00")
    after = w.get("/accounts/gst")["months"][0]
    assert after["output"] == before["output"] + 1800 and after["input"] == before["input"] + 900 and after["net"] == before["net"] + 900
