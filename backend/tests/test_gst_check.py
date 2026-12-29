"""Missing or impossible GST set-up is found, and put right with one tap."""
import pytest
from inproc import World, db

import gst_check as g
from dates import today_ist

GOOD, WRONG = "33ABCDE1234F1Z7", "33ABCDE1234F1Z5"          # the last character is worked out from the others


@pytest.fixture(scope="module")
def w():
    with World("gstcheck") as world:
        world.empty()
        for c in ("odoo_bills", "data_check_ok", "project_invoices", "vendors"):
            world.run(db[c].delete_many({}))
        yield world


def rows(w, key):
    return {r["title"].replace(" gstcheck", ""): r for r in next(c for c in w.get("/data-check")["checks"] if c["key"] == key)["rows"]}


def fix(w, key, ids, value=None):
    return w.post(f"/data-check/{key}/fix", {"ids": ids, "value": value})


def test_what_is_usual():
    assert g.gstin_problem("27ABCDE1234F1Z0") is None and g.gstin_problem(GOOD) is None and "wrong" in g.gstin_problem(WRONG) and "15" in g.gstin_problem("33ABCDE1234") and g.gstin_problem("") is None
    assert g.odd_rate(None) and "ended" in g.odd_rate(12) and "ended" in g.odd_rate(28) and "isn’t" in g.odd_rate(15) and not g.odd_rate(5) and not g.odd_rate(8.9) and not g.odd_rate(0)
    assert [g.suggest_hsn(x) for x in ({"name": "Waaree 540", "category": "solar_panels"}, {"name": "4 sq mm cable", "category": "cables_accessories"}, {"name": "MC4 connector", "category": "cables_accessories"}, {"name": "Aluminium rail", "category": "mounting_structures"},
                                       {"name": "Installation", "category": "services", "is_service": True}, {"name": "Panel cleaning kit", "category": "other"}, {"name": "ACDB 1 phase", "category": "bos"})] == ["8541", "8544", "8536", "7610", "995461", None, "8537"]
    assert g.rates_for({"hsn_code": "85044090"})[0] == (5, 18) and g.rates_for({"name": "x", "category": "batteries"})[0] == (18,) and g.hsn_problem("85414300") is None and g.hsn_problem("85 4") and g.hsn_problem("ABCD")


def test_items(w):
    a = w.item("Panel A", category="solar_panels", gst=None, hsn_code="8541")
    b = w.item("Panel B", category="solar_panels", gst=12, hsn_code="8541")
    c = w.item("Battery", category="batteries", gst=5, hsn_code="8507")
    d = w.item("Inverter", category="inverters", gst=18, hsn_code="")
    w.item("Right", category="solar_panels", gst=5, hsn_code="85414300")
    assert rows(w, "gst_item_rate")["Panel A"]["options"][0]["id"] == "5" and "ended" in rows(w, "gst_item_old")["Panel B"]["detail"]
    assert list(rows(w, "gst_item_code")) == ["Battery"] and rows(w, "gst_item_hsn")["Inverter"]["options"] == [{"id": "8504", "label": "8504, inverters"}]
    assert w.get("/accounts/gst")["to_fix"] >= 4
    fix(w, "gst_item_rate", [a]); fix(w, "gst_item_old", [b], "5"); fix(w, "gst_item_code", [c], "18"); fix(w, "gst_item_hsn", [d])
    assert [w.one("inventory_items", x)["gst_percentage"] for x in (a, b, c)] == [5, 5, 18] and w.one("inventory_items", d)["hsn_code"] == "8504"
    w.item("Discount", category="services", gst=None, qty=0, cost=0)          # Odoo's own till item: never on a bill
    assert not any(rows(w, k) for k in ("gst_item_rate", "gst_item_old", "gst_item_code", "gst_item_hsn"))
    w.panel = a


def test_purchases_and_suppliers(w):
    v = w.post("/vendors", {"name": "Sun Distributors", "phone": "9000033221"})["id"]
    po = w.post("/purchase-orders", {"vendor_id": v, "skip_reason": "t", "items": [{"inventory_item_id": w.panel, "name": "Panel", "qty": 2, "unit_price": 9000}]})["id"]
    assert not rows(w, "gst_purchases")          # not approved yet
    w.put(f"/purchase-orders/{po}/approve")
    r = next(iter(rows(w, "gst_purchases").values()))
    assert "No GST rate on Panel" in r["detail"] and "₹18,000" in r["detail"]
    w.run(db.purchase_orders.update_one({"_id": w.one("purchase_orders", po)["_id"]}, {"$set": {"items.0.gst_pct": 5, "gst_total": 900}}))
    assert not rows(w, "gst_purchases") and "₹900 of GST" in rows(w, "gst_numbers")["Sun Distributors"]["detail"]
    w.run(db.vendors.update_one({"_id": w.one("vendors", v)["_id"]}, {"$set": {"gstin": WRONG}}))
    assert "characters is wrong" in rows(w, "gst_numbers")["Sun Distributors"]["detail"]
    w.run(db.vendors.update_one({"_id": w.one("vendors", v)["_id"]}, {"$set": {"gstin": GOOD}}))
    assert "Sun Distributors" not in rows(w, "gst_numbers")


def test_bills(w):
    ok = w.sale([w.line(w.panel, 1, 11000, gst_percentage=5)])["id"]
    bad = w.sale([w.line(w.panel, 1, 11000, gst_percentage=12), {"name": "Transport", "quantity": 1, "unit_price": 500, "gst_percentage": 0}], customer={"name": "Kerala Homes", "state": "Kerala"})["id"]
    got = {r["id"]: r["detail"] for r in rows(w, "gst_bills").values()}
    assert ok not in got and got[bad].startswith("No GST on Transport") and "12% ended" in got[bad]
    w.run(db.sales.update_one({"_id": w.one("sales", bad)["_id"]}, {"$set": {"igst": 0, "cgst": 660, "sgst": 660}}))
    assert "should be IGST" in {r["id"]: r["detail"] for r in rows(w, "gst_bills").values()}[bad]
    w.post("/data-check/gst_bills/ok", {"ids": [bad]})
    assert not rows(w, "gst_bills")


def test_bills_in_odoo(w):
    ln = {"name": "Panel", "gst_pct": 0, "net": 100}
    bill = lambda n, kind, **x: {"odoo": {"id": n}, "number": f"B{n}", "partner": "P", "state": "posted", "day": today_ist().isoformat(), "kind": kind, "lines": [ln], "gstin": GOOD, "gst_treatment": "regular", **x}  # noqa: E731
    w.run(db.odoo_bills.insert_many([bill(1, "invoice"), bill(2, "bill"), bill(3, "bill", gst_treatment="composition"), bill(4, "bill", gstin=""), bill(5, "bill", lines=[{**ln, "gst_pct": 5}]), bill(6, "bill", lines=[{**ln, "gst_pct": 28}]), bill(7, "invoice", state="draft")]))
    assert sorted(rows(w, "gst_odoo")) == ["B1, P", "B2, P", "B6, P"]
    w.run(db.odoo_bills.delete_many({}))
