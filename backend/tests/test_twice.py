"""The same purchase, payment or bill entered twice: asked about before it is saved, and found afterwards in Data check."""
from datetime import timedelta

import pytest

from dates import today_ist
from inproc import World, db
import twice


@pytest.fixture(scope="module")
def w():
    with World("twice") as world:
        world.empty()
        yield world


def day(n=0):
    return (today_ist() - timedelta(days=n)).isoformat()


def asked(r):
    assert r["code"] == "looks_repeated" and r["same"] and r["title"] and r["send"], r
    return r["same"]


def test_numbers_are_compared_however_they_were_typed():
    assert twice.bill_key("INV-26-27/0034") == twice.bill_key("inv 26-27/34") == twice.bill_key("INV26/27-034")
    assert twice.bill_key("INV-26-27/0034") != twice.bill_key("INV-26-27/0035") and twice.bill_key("") == ""
    assert twice.ref_key("UPI ref no. 4123-4567 8901") == twice.ref_key("412345678901") == "412345678901" and twice.ref_key("paid by gpay") == ""
    assert twice.same_name("Ravi Kumar", "ravikumar") and not twice.same_name("Customer", "Customer")


def test_a_payment_with_the_same_upi_number_is_asked_about_wherever_it_is_entered(w):
    p = w.project(200000, customer={"name": "Twice One", "phone": "9000000001"})
    body = {"project_id": p, "amount": 50000, "payment_method": "upi", "reference": "412345678901", "paid_on": day(20)}
    w.post("/payments", body)
    q = w.project(90000, customer={"name": "Somebody Else", "phone": "9000000002"})
    same = asked(w.post("/payments", {"project_id": q, "amount": 30000, "payment_method": "upi", "reference": "UPI 4123-4567-8901"}, want=409))
    assert "50,000" in same[0]["title"] and same[0]["link"].endswith(p)
    assert w.run(db.payments.count_documents({"project_id": q})) == 0
    # the same person paying the same amount again a day later: asked; and saved when they say it is another one
    again = {"project_id": p, "amount": 50000, "payment_method": "cash", "paid_on": day(19)}
    asked(w.post("/payments", again, want=409))
    w.post("/payments", {**again, "anyway": True})
    assert w.run(db.payments.count_documents({"project_id": p})) == 2
    # a week later nobody is asked
    w.post("/payments", {"project_id": p, "amount": 50000, "payment_method": "cash", "paid_on": day(5)})


def test_accounts_asks_about_receipts_and_expenses(w):
    w.post("/accounts/receive", {"against": "other", "category": "scrap", "amount": 1234, "mode": "cash", "notes": "Old structure sold"})
    asked(w.post("/accounts", {"entry_type": "money_in", "category": "scrap", "entry_date": day(1), "amount": 1234, "description": "Old structure sold", "paid_by": "cash"}, want=409))

    spend = {"entry_type": "operational_expense", "entry_date": day(2), "amount": 1800, "description": "Transport for Murugan site", "paid_by": "cash"}
    w.post("/accounts", spend)
    asked(w.post("/accounts", {**spend, "entry_date": day(1), "description": "Murugan transport charges"}, want=409))
    w.post("/accounts", {**spend, "entry_date": day(1), "description": "Labour for Selvi house"})          # another thing that cost the same
    w.post("/accounts", {**spend, "entry_date": day(1), "description": "Murugan transport charges", "anyway": True})

    pay = {"entry_type": "vendor_payment", "vendor_name": "Example Panels", "entry_date": day(20), "amount": 75000, "paid_by": "bank"}
    w.post("/accounts", pay)
    asked(w.post("/accounts", {**pay, "vendor_name": "EXAMPLE PANELS", "entry_date": day(1)}, want=409))
    w.post("/accounts", {**pay, "vendor_name": "Other Panels Co", "entry_date": day(1)})


def test_a_sale_and_a_due(w):
    item = w.item("Twice cable", cost=100, qty=500)
    line = w.line(item, 10, 150)
    ravi = {"name": "Ravi Twice", "phone": "9000012345"}
    first = w.post("/sales", {"customer": ravi, "lines": [line]})
    r = w.post("/sales", {"customer": {"name": "R. Twice", "phone": "+91 90000 12345"}, "lines": [line]}, want=409)
    same = asked(r)
    assert first["id"] in same[0]["link"]
    assert w.stock(item) == 490                                       # nothing left the store for the one that wasn't saved
    w.post("/sales", {"customer": ravi, "lines": [line], "anyway": True})
    # counter customers have no name, and two of them can buy the same thing
    for _ in range(2):
        w.run(db.recent_saves.delete_many({}))
        w.post("/sales", {"customer": {"name": "Cash customer"}, "lines": [line], "payments": [{"mode": "cash", "amount": 1770}], "anyway": False})

    asked(w.post("/credits", {"customer_name": "Ravi Twice", "customer_phone": "9000012345", "total_amount": 1770}, want=409))
    w.post("/credits", {"customer_name": "Ravi Twice", "customer_phone": "9000012345", "total_amount": 9999})


def test_a_purchase_here_and_in_odoo_is_counted_once(w):
    v = w.post("/vendors", {"name": "Example Panels", "phone": "9000054321"})["id"]
    item = w.item("Twice panel", cost=10000, qty=0)
    order = {"vendor_id": v, "items": [{"inventory_item_id": item, "name": "Twice panel", "qty": 10, "unit_price": 10000, "gst_pct": 5}], "skip_reason": "for the test"}
    w.post("/purchase-orders", order)
    assert "PO" in asked(w.post("/purchase-orders", order, want=409))[0]["title"]
    w.post("/purchase-orders", {**order, "items": [{**order["items"][0], "qty": 11}]})

    odoo = w.add("purchase_orders", po_number="P00077", supplier_name="EXAMPLE PANELS", source="odoo", read_only=True, status="approved", order_date=day(9), items=[], grand_total=231000.0, total_amount=220000.0, gst_total=11000.0,
                 created_at=day(9))
    twenty_two = {**order, "items": [{**order["items"][0], "qty": 22}]}
    r = w.post("/purchase-orders", twenty_two, want=409)
    assert "in Odoo" in asked(r)[0]["title"] and r["send"] == {"same_as": odoo} and "once" in r["save"]
    mine = w.post("/purchase-orders", {**twenty_two, **r["send"]})["id"]
    assert w.one("purchase_orders", mine)["same_as_po_id"] == odoo
    w.put(f"/purchase-orders/{mine}/approve", {})
    import buying
    counted = [str(p["_id"]) for p in w.run(buying.orders(db))]
    assert odoo not in counted and mine in counted


def test_one_supplier_bill_is_entered_once(w):
    v = w.post("/vendors", {"name": "Example Cables", "phone": "9000054322"})["id"]
    item = w.item("Twice wire", cost=50, qty=0)
    order = lambda qty, **x: {"vendor_id": v, "items": [{"inventory_item_id": item, "name": "Twice wire", "qty": qty, "unit_price": 50, "gst_pct": 18}], "skip_reason": "for the test", **x}
    w.post("/purchase-orders", order(100, bill_number="EC/26-27/0012"))
    r = w.post("/purchase-orders", order(300, bill_number="ec 26-27/12", anyway=True), want=409)
    assert "One bill is entered once" in r["detail"] and "code" not in r
    b = w.post("/purchase-orders", order(300))["id"]
    w.put(f"/purchase-orders/{b}/approve", {})
    w.put(f"/purchase-orders/{b}/arrival", {})
    w.put(f"/purchase-orders/{b}/qc", {"overall": "pass"})
    got = {"received": [{"line": 0, "qty": 300}], "storage_location": {"zone": "A", "bin": "1"}}
    w.put(f"/purchase-orders/{b}/inbound", {**got, "bill_number": "EC/26-27/12"}, want=409)
    assert w.stock(item) == 0
    w.put(f"/purchase-orders/{b}/inbound", {**got, "bill_number": "EC/26-27/13"})
    assert w.stock(item) == 300 and w.one("purchase_orders", b)["bill_number"] == "EC/26-27/13"


def test_data_check_lists_the_old_ones_and_takes_the_second_off(w):
    w.empty()
    p = w.project(100000, customer={"name": "Old Twice", "phone": "9000000003"})
    for n, by in ((10, "Anu"), (9, "Babu")):
        w.add("payments", project_id=p, amount=25000, payment_method="upi", paid_on=day(n), created_at=f"{day(n)}T10:00:00+00:00", recorded_by_name=by)
    keep = w.add("account_entries", entry_type="operational_expense", entry_date=day(4), amount=700, description="Diesel for lorry", paid_by="cash", created_at=f"{day(4)}T10:00:00+00:00")
    w.add("account_entries", entry_type="operational_expense", entry_date=day(4), amount=700, description="lorry diesel", paid_by="cash", created_at=f"{day(4)}T12:00:00+00:00")
    rows = next(c for c in w.get("/data-check")["checks"] if c["key"] == "entered_twice")["rows"]
    assert len(rows) == 2 and "Anu" in rows[0]["detail"] and "Babu" in rows[0]["detail"]
    assert w.post("/data-check/entered_twice/fix", {"ids": [r["id"] for r in rows]})["corrected"] == 2
    left = w.run(db.payments.find({"project_id": p, "voided": {"$ne": True}}).to_list(None))
    assert [x["recorded_by_name"] for x in left] == ["Anu"] and w.run(db.payments.count_documents({"project_id": p})) == 2      # the second is crossed out, not erased
    assert [str(e["_id"]) for e in w.run(db.account_entries.find({}).to_list(None))] == [keep]
    # the one that was right is left alone and not listed again
    w.add("payments", project_id=p, amount=25000, payment_method="upi", paid_on=day(9), created_at=f"{day(9)}T15:00:00+00:00", recorded_by_name="Chitra")
    row = next(c for c in w.get("/data-check")["checks"] if c["key"] == "entered_twice")["rows"][0]
    w.post("/data-check/entered_twice/ok", {"ids": [row["id"]]})
    assert not next(c for c in w.get("/data-check")["checks"] if c["key"] == "entered_twice")["rows"]
