"""Goods in and out: purchases with GST, part deliveries, cost of stock, dispatch to site, brand returns, and who may approve."""
import asyncio
from datetime import timedelta

import pytest
from bson import ObjectId
from inproc import World, db

import buying
from dates import today_ist

TODAY = today_ist().isoformat()
SHELF = {"storage_location": {"zone": "A", "bin": "1"}}


@pytest.fixture(scope="module")
def w():
    with World("goods-flows") as world:
        world.vendor = world.add("vendors", name="Blue Sky Traders", active=True)
        world.north = world.add("locations", name="North", code="NOR", active=True)
        world.mgr = world.person("mgr", "manager")
        yield world


def po(w, lines, **extra):
    return w.post("/purchase-orders", {"vendor_id": w.vendor, "items": lines, "skip_reason": "test", **extra})["id"]


def ready(w, pid):
    for step in ("approve", "arrival", "qc"):
        w.put(f"/purchase-orders/{pid}/{step}", {})


def one_po(w, pid):
    return next(p for p in w.get("/purchase-orders") if p["id"] == pid)


# ───────────── amounts ─────────────
def test_price_typed_with_gst_is_split_back():
    line = {"qty": 1, "unit_price": 11025, "gst_pct": 5, "price_includes_gst": True}       # how staff type it from the bill
    assert buying.line_amounts(line) == {"net": 10500.0, "gst": 525.0, "total": 11025.0} and buying.unit_cost(line) == 10500.0
    line = {"qty": 2, "unit_price": 100, "gst_pct": 18}
    assert buying.line_amounts(line) == {"net": 200, "gst": 36, "total": 236}
    assert buying.line_amounts({"qty": 2, "unit_price": 100}) == {"net": 200, "gst": 0, "total": 200}        # an older order: no rate known


def test_order_totals_and_the_cost_it_leaves_on_the_item(w):
    it = w.item("Panel 545W", qty=2, cost=9000, gst=5)
    pid = po(w, [{"name": "Panel 545W", "qty": 10, "unit_price": 11025, "gst_pct": 5, "price_includes_gst": True, "inventory_item_id": it}])
    row = one_po(w, pid)
    assert (row["net"], row["gst"], row["total"]) == (105000.0, 5250.0, 110250.0)
    ready(w, pid)
    out = w.put(f"/purchase-orders/{pid}/inbound", SHELF)
    assert out["status"] == "completed" and out["cost_changes"][0]["to"] == 10500.0
    item = w.one("inventory_items", it)
    assert item["quantity"] == 12 and item["unit_price"] == 10500.0                    # before GST: quotations add GST once
    assert w.run(db.price_history.find_one({"product_id": it}))["note"] == row["po_number"]


def test_unknown_gst_leaves_the_cost_alone(w):
    it = w.item("Lug", qty=0, cost=30)
    pid = po(w, [{"name": "Lug", "qty": 5, "unit_price": 35.4, "inventory_item_id": it}])
    ready(w, pid)
    w.put(f"/purchase-orders/{pid}/inbound", SHELF)
    assert w.one("inventory_items", it)["unit_price"] == 30 and w.stock(it) == 5


def test_part_receipt_keeps_the_order_open(w):
    a, b = w.item("Rail", qty=0), w.item("Clamp", qty=0)
    pid = po(w, [{"name": "Rail", "qty": 10, "unit_price": 100, "gst_pct": 18, "inventory_item_id": a}, {"name": "Clamp", "qty": 50, "unit_price": 5, "gst_pct": 18, "inventory_item_id": b},
                 {"name": "Freight", "qty": 1, "unit_price": 300, "gst_pct": 0, "service": True}])
    ready(w, pid)
    out = w.put(f"/purchase-orders/{pid}/inbound", {**SHELF, "received": [{"line": 0, "qty": 4}, {"line": 1, "qty": 50}]})
    assert out["status"] == "part_received" and out["still_to_come"] == [{"name": w.one("inventory_items", a)["name"], "qty": 6}]
    w.put(f"/purchase-orders/{pid}/inbound", {**SHELF, "received": [{"line": 0, "qty": 7}]}, want=400)
    w.put(f"/purchase-orders/{pid}/arrival", {})
    assert w.put(f"/purchase-orders/{pid}/inbound", {**SHELF, "received": [{"line": 0, "qty": 5}]})["status"] == "part_received"
    assert w.stock(a) == 9 and w.stock(b) == 50
    # the last one isn't coming
    w.put(f"/purchase-orders/{pid}/close", {"reason": "Supplier is out of stock"})
    row = one_po(w, pid)
    assert row["status"] == "completed" and row["net"] == 9 * 100 + 50 * 5 + 300
    w.delete(f"/purchase-orders/{pid}/inbound")
    assert w.stock(a) == 0 and w.stock(b) == 0


def test_goods_go_to_their_own_place_and_an_unknown_line_is_matched_at_the_door(w):
    kept, new = w.item("Meter", qty=1, zone="B", bin_location="7"), w.item("Earth rod", qty=0)
    pid = po(w, [{"name": "Meter", "qty": 2, "unit_price": 900, "gst_pct": 18, "inventory_item_id": kept}, {"name": "earthing rod 3m", "qty": 4, "unit_price": 600, "gst_pct": 18},
                 {"name": "Unloading", "qty": 1, "unit_price": 500}])
    ready(w, pid)
    w.put(f"/purchase-orders/{pid}/inbound", SHELF, want=400)                          # two lines nobody can place
    got = [{"line": 0, "qty": 2}, {"line": 1, "qty": 4, "inventory_item_id": new}, {"line": 2, "service": True}]
    w.put(f"/purchase-orders/{pid}/inbound", {"received": got}, want=400)              # the earth rod has no place yet
    out = w.put(f"/purchase-orders/{pid}/inbound", {**SHELF, "place_new_only": True, "received": got})
    assert out["status"] == "completed" and w.stock(new) == 4 and w.stock(kept) == 3
    assert (w.one("inventory_items", kept)["zone"], w.one("inventory_items", new)["zone"]) == ("B", "A")      # the meter wasn't moved
    pid = po(w, [{"name": "Meter", "qty": 1, "unit_price": 900, "gst_pct": 18, "inventory_item_id": kept}])
    ready(w, pid)
    assert w.put(f"/purchase-orders/{pid}/inbound", {})["status"] == "completed" and w.one("inventory_items", kept)["bin_location"] == "7"


def test_failed_check_needs_the_accepted_quantity(w):
    it = w.item("Inverter", qty=0)
    pid = po(w, [{"name": "Inverter", "qty": 3, "unit_price": 20000, "gst_pct": 5, "inventory_item_id": it}])
    w.put(f"/purchase-orders/{pid}/approve")
    w.put(f"/purchase-orders/{pid}/arrival", {})
    w.put(f"/purchase-orders/{pid}/qc", {"damage_check": "fail", "overall": "fail"}, want=400)
    w.put(f"/purchase-orders/{pid}/qc", {"damage_check": "fail", "overall": "fail", "notes": "One broken display"})
    w.put(f"/purchase-orders/{pid}/inbound", SHELF, want=400)
    assert w.put(f"/purchase-orders/{pid}/inbound", {**SHELF, "received": [{"line": 0, "qty": 2}]})["status"] == "part_received"
    assert w.stock(it) == 2


def test_two_clicks_receive_once(w):
    it = w.item("Cable", qty=0)
    pid = po(w, [{"name": "Cable", "qty": 7, "unit_price": 10, "gst_pct": 18, "inventory_item_id": it}])
    ready(w, pid)

    async def both():
        return await asyncio.gather(*(w.admin.put(f"/api/purchase-orders/{pid}/inbound", json=SHELF) for _ in range(2)))
    assert sorted(r.status_code for r in w.run(both())) == [200, 400] and w.stock(it) == 7


def test_numbers_have_no_gaps_and_no_repeats(w):
    line = [{"name": "x", "qty": 1, "unit_price": 1}]
    first = w.get("/purchase-orders/next-number")["po_number"]
    w.post("/purchase-orders", {"vendor_id": w.vendor, "items": line, "po_number": "BILL-77", "skip_reason": "t"})
    assert w.get("/purchase-orders/next-number")["po_number"] == first                 # a number typed by hand doesn't use one up
    w.post("/purchase-orders", {"vendor_id": w.vendor, "items": [{**line[0], "unit_price": 2}], "po_number": first, "skip_reason": "t", "anyway": True})
    nxt = w.get("/purchase-orders/next-number")["po_number"]
    assert nxt != first
    assert w.post("/purchase-orders", {"vendor_id": w.vendor, "items": [{**line[0], "unit_price": 3}], "skip_reason": "t", "anyway": True})["po_number"] == nxt


def test_cancelled_order_and_price_correction(w):
    pid = po(w, [{"name": "Trunking", "qty": 1, "unit_price": 1180}])
    w.put(f"/purchase-orders/{pid}/approve")
    w.put(f"/purchase-orders/{pid}", {"items": [{"name": "Trunking", "qty": 1, "unit_price": 1180, "gst_pct": 18, "price_includes_gst": True}]}, by=w.mgr, want=403)
    w.put(f"/purchase-orders/{pid}", {"items": [{"name": "Trunking", "qty": 1, "unit_price": 1180, "gst_pct": 18, "price_includes_gst": True}], "reason": "Price had GST in it"})
    assert one_po(w, pid)["net"] == 1000
    w.put(f"/purchase-orders/{pid}", {"items": [{"name": "Trunking", "qty": 2, "unit_price": 1180}]}, want=400)
    w.put(f"/purchase-orders/{pid}/cancel", {}, want=400)
    w.put(f"/purchase-orders/{pid}/cancel", {"reason": "Entered twice"})
    assert not [b for b in w.run(buying.bought(db)) if b["id"] == pid]


def test_same_purchase_in_odoo_is_counted_once(w):
    pid = po(w, [{"name": "Panels", "qty": 1, "unit_price": 84000}])
    w.put(f"/purchase-orders/{pid}/approve")
    odoo = w.add("purchase_orders", po_number="P00902", supplier_name="BLUE SKY TRADERS", source="odoo", odoo={"id": 902, "state": "purchase"}, status="completed", items=[], total_amount=80000.0,
                 gst_total=4000.0, grand_total=84000.0, order_date=(today_ist() - timedelta(days=2)).isoformat(), created_at=f"{TODAY}T01:00:00+00:00", read_only=True)
    assert one_po(w, pid)["same_as"]["po_number"] == "P00902"
    rows = [b for b in w.run(buying.bought(db)) if b["id"] in (pid, odoo)]
    assert len(rows) == 1 and rows[0]["also"] == "P00902" and rows[0]["gst"] == 4000.0
    w.put(f"/purchase-orders/{pid}/same-as", {"odoo_id": odoo, "same": False})
    assert one_po(w, pid)["same_as"] is None and len([b for b in w.run(buying.bought(db)) if b["id"] in (pid, odoo)]) == 2


# ───────────── out ─────────────
def test_delivery_takes_stock_and_gives_it_back(w):
    it, p = w.item("Panel out", qty=10), w.project(price=100000)
    d = w.post("/deliveries", {"project_id": p, "customer_name": "Site", "items": [{"name": "Panel out", "qty": 6, "inventory_item_id": it}, {"name": "Sand", "qty": 2}]})
    assert d["stock_taken"] and w.stock(it) == 4
    w.post("/deliveries", {"project_id": p, "customer_name": "Site", "items": [{"name": "Panel out", "qty": 5, "inventory_item_id": it}]}, want=400)
    w.put(f"/deliveries/{d['id']}", {"items": [{"name": "Panel out", "qty": 8, "inventory_item_id": it}]})
    assert w.stock(it) == 2
    w.delete(f"/deliveries/{d['id']}")
    assert w.stock(it) == 10
    w.put(f"/deliveries/{d['id']}/complete", want=400)                                 # a cancelled delivery can't arrive
    d2 = w.post("/deliveries", {"customer_name": "Counter customer", "take_stock": False, "items": [{"name": "Panel out", "qty": 1, "inventory_item_id": it}]})
    assert not d2["stock_taken"] and w.stock(it) == 10                                 # the sale already took it
    hist = w.get(f"/inventory/items/{it}")["transactions"]
    assert [h["quantity"] for h in hist[:3]] == [8, -2, -6] and hist[0]["left"] == 10


def test_a_project_knows_what_still_has_to_be_sent(w):
    panel, inv, clamp = w.item("Panel 600W", qty=20), w.item("Inverter 3kW", qty=1), w.item("Mid clamp", qty=100)
    p = w.project(price=150000)
    names = {i: w.one("inventory_items", i)["name"] for i in (panel, inv, clamp)}
    w.run(db.projects.update_one({"_id": ObjectId(p)}, {"$set": {"custom_fields.proposed_solution": {"panel_item_id": panel, "panel_count": 5, "inverter_item_id": inv, "battery_custom": {"name": "Tall battery"}, "battery_count": 0},
                                                              "selected_items": [{"inventory_item_id": clamp, "name": names[clamp], "quantity": 24, "unit_price": 20, "category": "bos"}, {"name": "Paint", "quantity": 2, "unit_price": 300, "category": "other"}]}}))
    left = {i["name"]: i["left"] for i in w.get(f"/deliveries/for-project/{p}")["items"]}
    assert left == {names[panel]: 5, names[inv]: 1, names[clamp]: 24, "Paint": 2}
    w.post("/deliveries", {"project_id": p, "customer_name": "Site", "items": [{"name": names[panel], "qty": 5, "inventory_item_id": panel}, {"name": "paint", "qty": 1}]})
    left = {i["name"]: i["left"] for i in w.get(f"/deliveries/for-project/{p}")["items"]}
    assert left == {names[panel]: 0, names[inv]: 1, names[clamp]: 24, "Paint": 1}
    lines = {l["name"]: (l["qty_quoted"], l["qty_issued"]) for l in w.get(f"/material-reconciliation/{p}")["lines"]}       # the panels are in it too, not only the extras
    assert lines == {names[panel]: (5, 5), names[inv]: (1, 0), names[clamp]: (24, 0), "Paint": (2, 1)}


def test_nobody_approves_their_own_request(w):
    other = w.person("mgr2", "manager")
    it = w.item("Fuse", qty=10)
    s = w.sale([w.line(it, 3)], by=w.mgr)
    assert w.delete(f"/sales/{s['id']}", by=w.mgr)["status"] == "pending_approval"
    req = next(r for r in w.get("/action-requests", status="pending", by=w.mgr) if r["resource_id"] == s["id"])
    assert req["mine"] is True
    w.post(f"/action-requests/{req['id']}/approve", by=w.mgr, want=403)
    assert w.stock(it) == 7
    w.post(f"/action-requests/{req['id']}/approve", by=other)
    assert w.stock(it) == 10 and w.one("sales", s["id"])["status"] == "cancelled"
    w.post(f"/action-requests/{req['id']}/approve", by=other, want=400)
    assert w.stock(it) == 10


def test_brand_return_moves_stock_and_money(w):
    it = w.item("Faulty inverter", qty=3)
    r = w.post("/returns", {"item_name": "Faulty inverter", "quantity": 1, "reason": "defect", "supplier_name": "Sky", "inventory_item_id": it, "from_stock": True})["id"]
    assert w.stock(it) == 2
    w.put(f"/returns/{r}/complete", {"outcome": "replaced"})
    assert w.stock(it) == 3
    w.put(f"/returns/{r}/complete", {"outcome": "replaced"}, want=400)
    r2 = w.post("/returns", {"item_name": "Faulty inverter", "quantity": 1, "reason": "defect", "inventory_item_id": it, "from_stock": True, "supplier_name": "Blue Sky Traders"})["id"]
    w.put(f"/returns/{r2}/complete", {"outcome": "refunded"}, want=400)
    w.put(f"/returns/{r2}/complete", {"outcome": "refunded", "amount": 18000, "mode": "bank"})
    assert w.stock(it) == 2 and any(x["category"] == "refund" and x["amount"] == 18000 for x in w.get("/accounts/money-in")["rows"] if x["kind"] == "other_in")
    w.post("/returns", {"item_name": "x", "quantity": -1, "reason": "defect"}, want=400)


def test_deleting_for_good_undoes_everything_first(w):
    i = w.item(qty=10)
    s = w.sale([w.line(i, 4)])
    w.post(f"/sales/{s['id']}/return", {"reason": "One spare", "lines": [{"line_index": 0, "quantity": 1}], "refund_mode": "cash"})
    assert w.stock(i) == 7

    def gone(kind, id_, reason="Entered twice", want=200):
        return w.delete(f"/hard-delete/{kind}/{id_}", {"reason": reason}, want=want)
    gone("sale", s["id"], reason=" ", want=400)
    gone("sale", s["id"])
    assert w.stock(i) == 10 and not w.run(db.customer_credits.find_one({"reference_id": s["id"]}))         # the 3 kept come back, not the 4 first billed
    # a cancelled sale's stock is already back
    s = w.sale([w.line(i, 2)])
    w.delete(f"/sales/{s['id']}")
    gone("sale", s["id"])
    assert w.stock(i) == 10
    # goods sent to site come back once
    d = w.post("/deliveries", {"customer_name": "Site", "items": [{"name": "Panel", "qty": 3, "inventory_item_id": i}], "take_stock": True})["id"]
    assert w.stock(i) == 7
    gone("delivery", d)
    assert w.stock(i) == 10
    # a purchase someone was paid for isn't deleted under the payment
    p = po(w, [{"name": "Panel", "qty": 5, "price": 100, "inventory_item_id": i, "gst_pct": 18}])
    number = one_po(w, p)["po_number"]
    e = w.post("/accounts", {"entry_type": "vendor_payment", "entry_date": TODAY, "amount": 500, "vendor_name": "Sky", "po_number": number, "paid_by": "bank"})
    gone("purchase-order", p, want=400)
    w.delete(f"/accounts/{e['id']}")
    gone("purchase-order", p)
    assert w.run(db.purchase_orders.count_documents({"po_number": number})) == 0
