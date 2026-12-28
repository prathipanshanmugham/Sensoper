"""Direct sales from billing to return: one bill per click, stock and dues that follow, refunds that leave the cash book."""
import asyncio

import pytest
from inproc import World, db

from dates import add_months, today_ist
from sales import _compute_line


@pytest.fixture(scope="module")
def w():
    with World("sale-flows") as world:
        world.run(db.account_entries.delete_many({}))
        world.post("/accounts", {"entry_type": "cash_on_hand", "entry_date": "2026-01-01", "amount": 0})
        yield world


def cash(w):
    return w.get("/accounts/cash-book")["amount"]


def due_of(w, sale_id):
    return next((r for r in w.get("/accounts/dues")["rows"] if r.get("link", "").endswith(sale_id) or r.get("from_sale") and w.one("customer_credits", r["id"])["reference_id"] == sale_id), None)


def test_no_cost_means_profit_unknown():
    ln = _compute_line({"quantity": 1, "unit_price": 1000, "gst_percentage": 18, "cost_price": 0})
    assert ln["margin_amount"] == 0 and ln["cost_known"] is False
    ln = _compute_line({"quantity": 1, "unit_price": 1000, "gst_percentage": 18, "cost_price": 1200})
    assert ln["margin_amount"] == -200 and ln["cost_known"] is True


def test_double_click_makes_one_bill(w):
    it = w.item(qty=10)
    body = {"sale_type": "counter", "customer": {"name": "Twice", "phone": "9000000001", "state": "Tamil Nadu"}, "lines": [w.line(it, 1)]}

    async def both():
        return await asyncio.gather(w.admin.post("/api/sales", json=body), w.admin.post("/api/sales", json=body))
    codes = sorted(r.status_code for r in w.run(both()))
    assert codes == [200, 409] and w.stock(it) == 9
    w.post("/sales", {**body, "customer": {"name": "Someone else", "phone": "9000000002"}})      # the next customer isn't held up


def test_part_paid_sale_and_its_due_move_together(w):
    it = w.item(qty=10, cost=1000)
    c = cash(w)
    s = w.sale([w.line(it, 2, 1500)], payments=[{"mode": "cash", "amount": 1000}])
    assert cash(w) == c + 1000 and due_of(w, s["id"])["balance"] == 3540 - 1000
    w.post(f"/sales/{s['id']}/payment", {"mode": "cash", "amount": 540})
    assert due_of(w, s["id"])["balance"] == 2000 and cash(w) == c + 1540
    doc = w.one("sales", s["id"])
    assert doc["amount_paid"] == 1540 and doc["balance_due"] == 2000 and doc["payment_status"] == "partial"
    # taking a payment back puts both back
    w.post("/accounts/receipts/void", {"kind": "sale", "id": s["id"], "item": 1, "reason": "Typed wrong"})
    assert due_of(w, s["id"])["balance"] == 2540 and cash(w) == c + 1000


def test_editing_a_paid_bill_upwards_leaves_a_due(w):
    it = w.item(qty=10)
    s = w.sale([w.line(it, 1, 1000)], payments=[{"mode": "upi", "amount": 1180}])
    assert due_of(w, s["id"]) is None
    w.put(f"/sales/{s['id']}/edit", {"lines": [w.line(it, 2, 1000)]})
    assert due_of(w, s["id"])["balance"] == 1180 and w.stock(it) == 8
    r = w.put(f"/sales/{s['id']}/edit", {"lines": [w.line(it, 1, 500)]}, want=400)
    assert "use Return" in r["detail"] and w.stock(it) == 8


def test_full_return_gives_back_what_was_paid_not_the_bill(w):
    it = w.item(qty=5)
    c = cash(w)
    s = w.sale([w.line(it, 2, 1000)], payments=[{"mode": "cash", "amount": 500}])
    w.post(f"/sales/{s['id']}/return", {"reason": "Wrong size", "refund_amount": 2360}, want=400)       # only ₹500 was ever paid
    out = w.post(f"/sales/{s['id']}/return", {"reason": "Wrong size"})
    assert out["refund"] == 500 and w.stock(it) == 5 and cash(w) == c and due_of(w, s["id"]) is None
    w.post(f"/sales/{s['id']}/return", {"reason": "Again"}, want=400)
    assert w.stock(it) == 5
    assert any(r["kind"] == "refund" and r["amount"] == 500 for r in w.get("/accounts/money-out")["rows"])


def test_part_return(w):
    a, b = w.item("Cable", qty=100, cost=50), w.item("Panel", qty=10, cost=1000)
    c = cash(w)
    s = w.sale([w.line(a, 10, 100), w.line(b, 2, 2000, discount_pct=10)], discount_amount=460, payments=[{"mode": "cash", "amount": 4885.2}])
    full = w.one("sales", s["id"])
    assert full["grand_total"] == round((1000 + 3600 - 460) * 1.18, 2)
    out = w.post(f"/sales/{s['id']}/return", {"reason": "One panel cracked", "lines": [{"line_index": 1, "quantity": 1}]})
    kept = w.one("sales", s["id"])
    # one of two panels: half its price, half its discounts
    assert out["grand_total"] == kept["grand_total"] == round((1000 + 1800) * 0.9 * 1.18, 2)
    assert kept["status"] == "confirmed" and [ln["quantity"] for ln in kept["lines"]] == [10, 1]
    assert out["refund"] == round(4885.2 - kept["grand_total"], 2) and cash(w) == round(c + kept["grand_total"], 2)
    assert w.stock(b) == 9 and w.stock(a) == 90 and due_of(w, s["id"]) is None
    w.post(f"/sales/{s['id']}/return", {"reason": "x", "lines": [{"line_index": 1, "quantity": 2}]}, want=400)


def test_cancelling_a_sale_lets_its_quotation_be_billed_again(w):
    it = w.item(qty=10)
    lead = w.add("website_leads", name="Quote cust", phone="9000000077", status="quoted", created_at="2026-12-01T00:00:00+00:00")
    q = w.post("/material-quotes", {"customer": {"name": "Quote cust", "phone": "9000000077", "state": "Tamil Nadu"}, "lead_id": lead, "store_sale": True,
                                    "lines": [{"inventory_item_id": it, "name": "Item", "quantity": 2, "unit_price": 1500, "gst_percentage": 18}]})

    async def both():
        body = {"status": "accepted", "bill": True}
        return await asyncio.gather(*(w.admin.post(f"/api/material-quotes/{q['id']}/status", json=body) for _ in range(2)))
    rs = w.run(both())
    ok = [r for r in rs if r.status_code == 200]
    assert len(ok) == 1 and w.stock(it) == 8, [r.text[:200] for r in rs]
    sale_id = ok[0].json()["sale"]["id"]
    assert w.one("website_leads", lead)["status"] == "won"
    w.delete(f"/sales/{sale_id}")
    assert w.one("material_quotes", q["id"])["status"] == "accepted" and w.one("website_leads", lead)["status"] == "quoted" and w.stock(it) == 10
    again = w.post(f"/material-quotes/{q['id']}/status", {"status": "accepted", "bill": True})
    assert again["sale"]["invoice_number"] and w.stock(it) == 8


def test_warranty_is_months_not_30_day_blocks(w):
    it = w.item(qty=1)
    s = w.sale([w.line(it, 1)], warranty_months=12)
    assert w.one("sales", s["id"])["warranty_expiry"] == add_months(today_ist(), 12).isoformat()


def test_one_customer_however_the_phone_is_typed(w):
    it = w.item(qty=5)
    a = w.sale([w.line(it, 1)], customer={"name": "Ravi", "phone": "98765 43299"})
    b = w.sale([w.line(it, 2)], customer={"name": "Ravi K", "phone": "+91-9876543299"})
    assert w.one("sales", a["id"])["customer"]["unified_customer_id"] == w.one("sales", b["id"])["customer"]["unified_customer_id"]


def test_summary_counts_profit_only_where_cost_is_known(w):
    w.run(db.sales.delete_many({}))
    it, free = w.item("Known", qty=5, cost=800), w.item("Unknown", qty=5, cost=0)
    w.sale([w.line(it, 1, 1000), w.line(free, 1, 1000)])
    s = w.get("/sales/summary")
    assert s["total_margin"] == 200 and s["margin_pct"] == 20 and s["unknown_cost_value"] == 1000


def test_blank_state_is_a_local_sale_and_the_invoice_prints_what_was_saved(w):
    """A counter sale without the customer's state is CGST + SGST, even once the company's own state is filled in."""
    c = w.run(db.company_profiles.find_one({}))
    w.run(db.company_profiles.update_one({"_id": c["_id"]}, {"$set": {"state": "Tamil Nadu"}}))
    i = w.item("Invoice inverter", qty=5, cost=9000, gst=5)
    s = w.sale([{**w.line(i, 1, 10000), "gst_percentage": 5}, {"name": "Fitting", "quantity": 1, "unit_price": 1001, "gst_percentage": 18}], customer={"name": "Blank State", "phone": "9000012345", "state": ""}, discount_amount=100)
    doc = w.one("sales", s["id"])
    assert doc["igst"] == 0 and doc["cgst"] > 0
    inv = w.get(f"/sales/{s['id']}/invoice")["invoice"]
    assert inv["place_of_supply_code"] == "33" and "unit" in inv["line_items"][0]
    assert inv["place_of_supply"] == "Tamil Nadu" and inv["grand_total"] == doc["grand_total"] and inv["balance"] == doc["balance_due"]
    assert round(sum(x["taxable_value"] for x in inv["line_items"]), 2) == inv["total_taxable_value"] == doc["taxable_value"]
    assert round(sum(x["cgst"] for x in inv["line_items"]), 2) == inv["total_cgst"] and round(sum(x["sgst"] for x in inv["line_items"]), 2) == inv["total_sgst"]
    assert round(inv["total_cgst"] + inv["total_sgst"], 2) == doc["gst_total"]
    assert "discount" in inv["line_items"][0]["description"]
    w.post("/sales", {"customer": {"name": "Bad GSTIN", "phone": "9000012346", "gstin": "33ABC"}, "lines": [w.line(i, 1, 10000)]}, want=400)
    w.run(db.company_profiles.update_one({"_id": c["_id"]}, {"$set": {"state": c.get("state")}}))
    w.delete(f"/sales/{s['id']}")
    w.get(f"/sales/{s['id']}/invoice", want=400)
