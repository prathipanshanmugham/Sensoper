"""Marketplace orders: the import keeps every item, one bad order doesn't stop the rest, and the profit is after GST and commission."""
import pytest
from inproc import World, db

from dates import today_ist
from ecommerce import _number, _order_day

TODAY = today_ist().isoformat()


@pytest.fixture(scope="module")
def w():
    with World("online") as world:
        world.empty()
        world.shop = world.add("ecommerce_platforms", name="Amazon", commission_pct=10)
        world.panel, world.wire = world.item("Panel", qty=5, cost=1000, sku_code="PNL-1"), world.item("Wire", qty=50, cost=10, sku_code="WIR-1")
        yield world
        world.run(db.ecommerce_platforms.delete_many({"name": "Amazon"}))


def upload(w, text):
    r = w.run(w.admin.post(f"/api/ecommerce/orders/import-preview?platform_id={w.shop}", files={"file": ("orders.csv", text.encode(), "text/csv")}))
    assert r.status_code == 200, r.text
    return r.json()


def test_dates_and_numbers_as_the_marketplaces_write_them():
    assert {_order_day(v) for v in ("2026-12-05T10:11:12+00:00", "05-12-2026", "05/12/2026", "5 Dec 2026", "Dec 5, 2026", "2026-12-05")} == {"2026-12-05"}
    assert _order_day("soon") == "" and _number("₹1,250.50") == 1250.5 and _number("") is None and _number("n/a") is None


def test_an_order_with_two_items_keeps_both(w):
    csv = ("Order ID,Order Date,SKU,Quantity,Unit Price,Buyer Name\n"
           f"A-1,{TODAY},PNL-1,2,1770,Ravi\nA-1,{TODAY},WIR-1,10,23.6,Ravi\n"
           f"A-2,{TODAY},PNL-1,9,1770,Too many\nA-3,{TODAY},PNL-1,1,1770,Kumar\nA-4,{TODAY},NO-SKU,1,5,Nobody\nA-5,{TODAY},WIR-1,x,5,Typo\n")
    p = upload(w, csv)
    assert [r["problem"] for r in p["rows"]] == [None, None, None, None, "No item with this SKU", "The quantity can't be read"] and p["order_count"] == 3
    out = w.post("/ecommerce/orders/import-commit", {"platform_id": w.shop, "rows": [r for r in p["rows"] if r["matched"]]})
    assert out["created"] == 2 and out["failed"][0]["platform_order_id"] == "A-2" and "Insufficient stock" in out["failed"][0]["reason"]
    one = next(o for o in w.get("/ecommerce/orders") if o["platform_order_id"] == "A-1")
    assert len(one["lines"]) == 2 and one["order_total"] == 3776 and w.stock(w.panel) == 2 and w.stock(w.wire) == 40
    again = upload(w, csv)
    assert [r["problem"] for r in again["rows"]][:2] == ["Already recorded"] * 2


def test_amazon_report_price_is_for_the_whole_row(w):
    p = upload(w, "amazon-order-id\tpurchase-date\tsku\tquantity\titem-price\torder-status\nB-1\t" + TODAY + "T05:00:00+00:00\tWIR-1\t4\t94.40\tShipped\nB-2\t" + TODAY + "T05:00:00+00:00\tWIR-1\t0\t0\tCancelled\n")
    assert p["rows"][0]["sold_price"] == 23.6 and p["rows"][1]["problem"] == "Cancelled on the platform"


def test_profit_after_gst_and_commission(w):
    """2 panels at ₹1,770 incl. 18% GST: ₹3,000 before GST − ₹354 commission − ₹2,000 cost; 10 wires: 200 − 23.6 − 100."""
    r = w.get("/reports/ecommerce")
    panel = next(x for x in r["rows"] if x["item"].startswith("Panel"))
    assert panel["net_margin"] == round((3000 - 354 - 2000) * 1.5, 2) and r["summary"]["total_revenue"] == 3776 + 1770
    row = w.get("/reports/sales_revenue")["rows"][0]
    assert row["type"] == "Online order" and row["total"] > row["before_gst"]


def test_returned_order_puts_goods_back_once_and_is_not_a_sale(w):
    o = next(o for o in w.get("/ecommerce/orders") if o["platform_order_id"] == "A-3")
    w.put(f"/ecommerce/orders/{o['id']}", {"order_status": "returned"})
    w.put(f"/ecommerce/orders/{o['id']}", {"order_status": "returned"})
    assert w.stock(w.panel) == 3
    r = w.get("/reports/ecommerce")["summary"]
    assert r["total_revenue"] == 3776 and r["return_rate_pct"] == 50


def test_order_entered_once(w):
    order = {"platform_id": w.shop, "platform_order_id": " C-1 ", "order_date": TODAY, "lines": [{"inventory_item_id": w.wire, "quantity": 1, "sold_price": 30}]}
    w.post("/ecommerce/orders", order)
    w.post("/ecommerce/orders", {**order, "platform_order_id": "C-1"}, want=409)
    w.run(db.recent_saves.delete_many({}))
    w.post("/ecommerce/orders", {**order, "platform_order_id": "C-1"}, want=400)
    w.post("/ecommerce/orders", {**order, "platform_order_id": "C-2", "order_date": "2099-01-01"}, want=400)


def test_products_show_what_is_left_of_a_sale(w):
    pid = w.post("/ecommerce/platforms", {"name": "Shop A online", "commission_pct": 10})["id"]
    w.post("/ecommerce/platforms", {"name": " shop a ONLINE "}, want=400)                    # the same platform twice
    w.post("/ecommerce/platforms", {"name": "B", "commission_pct": 400}, want=400)
    i = w.item("Light", 5, 1000, 18)
    w.post("/ecommerce/products", {"inventory_item_id": i, "platforms": [{"platform_id": pid, "listed_price": 1770, "platform_commission_pct": 20, "status": "live"}]})
    row = next(r for r in w.get("/ecommerce/products")["rows"] if r["inventory_item_id"] == i)
    assert row["cost_price"] == 1000 and row["listings"][pid]["keep"] == round(1500 - 354 - 1000, 2)
    # the listing's own fee is used, whether or not the form names the listing
    o = w.post("/ecommerce/orders", {"platform_id": pid, "platform_order_id": "OD-77", "order_date": "2026-12-01", "lines": [{"inventory_item_id": i, "quantity": 1, "sold_price": 1770}]})
    assert o["commission_total"] == 354
    assert w.get("/ecommerce/reconciliation", platform_id=pid)["to_come"] == 1770 - 354
    w.put(f"/ecommerce/orders/{o['id']}", {"order_status": "lost in the post"}, want=400)
    w.put(f"/ecommerce/orders/{o['id']}", {"payment_status": "settled", "settlement_date": "2999-01-01"}, want=400)
    w.put(f"/ecommerce/orders/{o['id']}", {"order_status": "returned"})
    r = w.get("/ecommerce/reconciliation", platform_id=pid)
    assert r["to_come"] == 0 and not r["rows"]                                                 # a returned order brings no money
    w.post("/ecommerce/orders", {"platform_id": "x", "platform_order_id": "1", "order_date": "2026-12-01", "lines": [{"inventory_item_id": i, "quantity": 1, "sold_price": 1}]}, want=404)
