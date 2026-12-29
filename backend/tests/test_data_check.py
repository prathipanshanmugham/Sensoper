"""The data check finds what makes the figures wrong, and each fix changes only what it says."""
from datetime import timedelta

import pytest
from inproc import World, db

from dates import today_ist

T = today_ist()


def ago(n):
    return (T - timedelta(days=n)).isoformat()


@pytest.fixture(scope="module")
def w():
    with World("tidy-up") as world:
        world.empty()
        for c in ("data_check_ok", "daily_reports", "price_history"):
            world.run(db[c].delete_many({}))
        world.person("meera", "manager")
        yield world


def rows(w, key):
    return next(c for c in w.get("/data-check")["checks"] if c["key"] == key)["rows"]


def test_only_admins(w):
    w.get("/data-check", by=w.people["meera"], want=403)
    w.post("/data-check/category/fix", {"ids": ["x"]}, by=w.people["meera"], want=403)
    assert w.get("/data-check/count")["count"] == w.get("/data-check")["total"]


def test_receipt_typed_as_a_balance(w):
    due = w.post("/credits", {"customer_name": "Kumar Traders", "total_amount": 110000, "bill_date": ago(60)})["id"]
    w.post("/accounts", {"entry_type": "account_balance", "entry_date": ago(20), "amount": 300000, "description": "Bank balance today"})
    wrong = w.post("/accounts", {"entry_type": "account_balance", "entry_date": ago(10), "amount": 50000, "description": "Kumar balance amount"})["id"]
    assert w.get("/accounts/cash-book", wallet="bank")["amount"] == 50000                    # the receipt had replaced the balance
    r = rows(w, "old_receipts")
    assert len(r) == 1 and r[0]["suggest"][0]["id"] == due
    w.post(f"/accounts/{wrong}/to-receipt", {"against": "credit", "id": due, "mode": "bank"})
    assert rows(w, "old_receipts") == [] and w.get("/accounts/cash-book", wallet="bank")["amount"] == 350000
    assert w.get("/accounts/dues")["summary"]["total"] == 60000


def test_payments_without_a_way_of_paying(w):
    ids = [w.add("account_entries", entry_type="operational_expense", entry_date=ago(3), amount=a, description="Petrol") for a in (100, 250)]
    w.post("/accounts", {"entry_type": "cash_on_hand", "entry_date": ago(5), "amount": 1000})
    assert {r["id"] for r in rows(w, "no_mode")} == set(ids) and w.get("/accounts/cash-book")["amount"] == 1000
    w.post("/data-check/no_mode/fix", {"ids": ids, "value": "barter"}, want=400)
    assert w.post("/data-check/no_mode/fix", {"ids": ids, "value": "cash"})["corrected"] == 2
    assert w.get("/accounts/cash-book")["amount"] == 650


def test_gst_is_taken_off_a_cost_and_the_selling_price_stays(w):
    """₹11,025 typed from the bill is ₹10,500 + 5% GST. Sold at ₹12,000: a profit of ₹1,500, not ₹975."""
    i = w.item("Panel 720", qty=40, cost=11025, gst=5, margin_pct=10)
    s = w.sale([{**w.line(i, 1, 12000), "gst_percentage": 5}])
    w.add("purchase_orders", po_number="PO-HO-0901", status="completed", supplier_name="North Star Power", created_at=f"{ago(40)}T05:00:00+00:00", items=[{"name": "Panel 720", "qty": 30, "unit_price": 11025, "inventory_item_id": i}],
          total_amount=330750)
    w.add("purchase_orders", po_number="P00901", status="completed", source="odoo", odoo={"id": 901, "state": "purchase"}, supplier_name="NORTH STAR POWER SYSTEMS", order_date=ago(43), total_amount=315000.0, grand_total=330750.0,
          items=[{"name": "Panel 720 W", "qty": 30, "unit_price": 10500, "subtotal": 315000.0, "line_total": 330750.0}])
    r = rows(w, "cost_gst")[0]
    assert r["sure"] and r["new_cost"] == 10500 and r["sells_at"] == 12127.5
    assert w.one("sales", s["id"])["lines"][0]["margin_amount"] == pytest.approx(975)
    w.post("/data-check/cost_gst/fix", {"ids": [i]})
    item = w.one("inventory_items", i)
    assert item["unit_price"] == 10500 and round(item["unit_price"] * (1 + item["margin_pct"] / 100), 2) == 12127.5
    assert w.one("sales", s["id"])["lines"][0]["margin_amount"] == 1500 and rows(w, "cost_gst") == []
    # the same purchase in Odoo: confirmed, it leaves the list and still counts once
    pair = rows(w, "same_purchase")[0]
    w.post("/data-check/same_purchase/fix", {"ids": [pair["id"]]})
    assert rows(w, "same_purchase") == [] and w.get("/reports/inbound")["summary"]["orders_count"] == 1


def test_a_cost_typed_later_reaches_the_older_sales(w):
    i = w.item("Drain clip", qty=14, cost=0)
    s = w.sale([w.line(i, 4, 45)])
    assert next(r for r in rows(w, "no_cost") if r["id"] == i)["detail"].startswith("10 in stock")
    w.post("/data-check/no_cost/fix", {"ids": [i], "value": 0}, want=400)
    w.post("/data-check/no_cost/fix", {"ids": [i], "value": 30})
    line = w.one("sales", s["id"])["lines"][0]
    assert (line["cost_price"], line["margin_amount"]) == (30, 60)


def test_due_that_is_the_projects_money(w):
    p = w.project(150000, 7500, customer={"name": "Prabhu", "phone": "98765 00092"})
    due = w.post("/credits", {"customer_name": "Green Lamp (Prabhu 5Kw)", "customer_phone": "9876500092", "total_amount": 150000, "bill_date": ago(9), "anyway": True})["id"]
    r = next(x for x in rows(w, "due_is_project") if x["id"] == due)
    before = w.get("/accounts/dues")["summary"]
    w.post("/data-check/due_is_project/fix", {"ids": [due], "value": r["options"][0]["id"]})
    after = w.get("/accounts/dues")["summary"]
    assert r["options"][0]["id"] == p and after["total"] == before["total"] - 150000 and after["running"] == before["running"]


def test_tidying_stock_and_leaving_a_row_as_it_is(w):
    a, b = w.item("Lithium battery 51V", qty=3, category="other", reorder_level=10), w.item("Spanner", qty=1, reorder_level=10)
    assert next(r for r in rows(w, "category") if r["id"] == a)["value"] == "batteries"
    w.post("/data-check/category/fix", {"ids": [a]})
    assert w.one("inventory_items", a)["category"] == "batteries"
    assert {a, b} <= {r["id"] for r in rows(w, "low_level")}
    w.post("/data-check/low_level/fix", {"ids": [a], "value": 2})
    w.post("/data-check/low_level/ok", {"ids": [b]})
    assert not {a, b} & {r["id"] for r in rows(w, "low_level")} and w.one("inventory_items", b)["reorder_level"] == 10


def test_finished_project_without_a_payment(w):
    p = w.project(60000, 3000, status="completed", completed_at=f"{ago(30)}T05:00:00+00:00")
    assert any(r["id"] == p for r in rows(w, "finished_unpaid"))
    w.post("/payments", {"project_id": p, "amount": 60000, "payment_method": "bank", "paid_on": ago(20)})
    assert not any(r["id"] == p for r in rows(w, "finished_unpaid"))


def test_money_written_only_in_a_daily_report(w):
    w.add("daily_reports", user_name="Ravi", date=ago(2), payments=[{"customer": "Balan", "amount": 7777, "method": "cash"}, {"customer": "Proj", "amount": 60000, "method": "cash"}])
    titles = [r["title"] for r in rows(w, "report_payments")]
    assert titles == ["₹7,777 from Balan", "₹60,000 from Proj"]          # nobody entered either near that day
    w.post("/accounts/receive", {"against": "other", "amount": 7777, "mode": "cash", "category": "other", "paid_on": ago(1)})
    assert [r["title"] for r in rows(w, "report_payments")] == ["₹60,000 from Proj"]


def test_pan_that_is_really_the_bank_code(w):
    """The company's PAN box held the bank's IFSC; the GSTIN has the right PAN inside it."""
    c = w.one("company_profiles", str(w.run(db.company_profiles.find_one({}))["_id"]))
    w.run(db.company_profiles.update_one({"_id": c["_id"]}, {"$set": {"gst_number": "33ABCDE1234F1Z5", "pan_number": "EXAM0001234"}}))
    r = rows(w, "company")[0]
    assert "isn't a PAN" in r["detail"] and r["value"] == "ABCDE1234F"
    w.put(f"/company/{c['_id']}", {"pan_number": "AAAAA1111A"}, want=400)                 # doesn't belong to the GSTIN
    w.put(f"/company/{c['_id']}", {"gst_number": "33ABCDE1234F1Z"}, want=400)
    w.post("/data-check/company/fix", {"ids": [r["id"]]})
    assert rows(w, "company") == [] and w.one("company_profiles", str(c["_id"]))["pan_number"] == "ABCDE1234F"
    w.run(db.company_profiles.update_one({"_id": c["_id"]}, {"$set": {"gst_number": c.get("gst_number"), "pan_number": c.get("pan_number")}}))
