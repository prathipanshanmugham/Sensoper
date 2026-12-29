"""Odoo's products and our items: several products with one code stay apart, ours are recognised, and one that is here twice is made one."""
import os

import httpx
import pytest

import odoo_items
import odoo_sync
from fake_odoo import KEY, LOGIN, FakeOdoo
from inproc import World, db
from test_odoo_books import sync, wipe


def product(name, code, cost=0.0, **x):
    return {"name": name, "display_name": f"[{code}] {name}" if code else name, "default_code": code or False, "list_price": cost * 1.2, "lst_price": cost * 1.2, "standard_price": cost, "categ_id": [6, "All / Inverters"], "l10n_in_hsn_code": "85044010", "taxes_id": [4],
            "qty_available": 0, "type": "consu", "active": True, "x_warranty_years": 5, "write_date": "2026-12-01 05:00:00", "create_date": "2026-11-01 05:00:00", **x}


@pytest.fixture(scope="module")
def w():
    with World("odoo-items") as world:
        wipe(world)
        was = os.environ.get("ODOO_ALLOW_PRIVATE")
        os.environ["ODOO_ALLOW_PRIVATE"] = "1"
        fake = world.fake = FakeOdoo()
        odoo_sync.TRANSPORT = httpx.ASGITransport(app=fake.app)
        fake.data["product.product"].update({900: product("BRANDPOWER NOVA-30", "brn", 3000), 901: product("BRANDPOWER NOVA-50", "brn", 5000), 902: product("BRANDPOWER HELIOS-50", "brn", 7000),
                                             903: product("BRANDPOWER SOLAR MPPT PCU : ROVER 10120 - 120V", "", 0.0)})
        line = next(k for k, v in fake.data["sale.order.line"].items() if v["order_id"][0] == 300 and v.get("product_id"))
        fake.data["sale.order.line"][line]["product_id"] = [903, "Rover"]
        fake.touch("sale.order", 300, state="sale")
        ours = lambda name, code, qty, cost: world.add("inventory_items", name=name, sku_code=code, category="inverters", quantity=qty, unit_price=cost, margin_pct=10, gst_percentage=18, hsn_code="", active=True, reorder_level=0)  # noqa: E731
        world.nova, world.rover = ours("Brand Power Nova 30", "BR-NO-30", 5, 3100), ours("BRAND POWER ROVER 10120 COPPER INVENTER", "INV-10KW", 2, 40000)
        world.put("/odoo/connection", {"url": "https://fake.odoo.test", "database": "sensoper-test", "login": LOGIN, "api_key": KEY})
        for s in ("contacts", "products", "orders", "purchases"):
            world.put(f"/odoo/syncs/{s}", {"enabled": True})
        sync(world)
        yield world
        odoo_sync.TRANSPORT = None
        wipe(world)
        os.environ.pop("ODOO_ALLOW_PRIVATE") if was is None else os.environ.update(ODOO_ALLOW_PRIVATE=was)


def items(w):
    async def go():
        return {i["odoo"]["id"]: i async for i in db.inventory_items.find({"odoo.model": "product.product"})}
    return w.run(go())


def full(w):
    w.run(db.odoo_settings.update_one({"_id": "main"}, {"$set": {f"syncs.{s}.cursor": None for s in ("products", "orders", "purchases")}}))
    return sync(w)


def test_one_code_on_three_products(w):
    a = items(w)
    assert {i: (a[i]["name"], a[i]["sku_code"]) for i in (900, 901, 902)} == {900: ("Brand Power Nova 30", "BR-NO-30"), 901: ("BRANDPOWER NOVA-50", "brn"), 902: ("BRANDPOWER HELIOS-50", "brn-902")}
    assert str(a[900]["_id"]) == w.nova and a[900]["quantity"] == 5 and a[900]["unit_price"] == 3100          # ours keeps its name, code, stock and cost
    before = {i: (str(x["_id"]), x["name"], x["sku_code"], x["unit_price"]) for i, x in a.items()}
    full(w)
    assert {i: (str(x["_id"]), x["name"], x["sku_code"], x["unit_price"]) for i, x in items(w).items()} == before          # nothing jumps from one to the other
    w.fake.touch("product.product", 902, default_code="CTL-BR-50A")
    sync(w)
    assert items(w)[902]["sku_code"] == "CTL-BR-50A" and items(w)[901]["sku_code"] == "brn"


def test_names(w):
    like = odoo_items.likeness
    assert like("BRANDPOWER NOVA-30", "Brand Power Nova 30") == 1 and like("NEON-50", "NEON-70") == 0 and like("SOLAR PANEL DCR", "Make 585W Topcon DCR Panel") == 0
    assert like("DRAIN CLIP SS-304 30MM", "30 MM drain clip") > 0.6 and like("DRAIN CLIP SS-304 30MM", "35MM drain clip") == 0 and like("ALUMINIUM RAIL", "Aluminium rails") >= 0.9 and like("", "x") == 0


def test_the_same_item_here_twice(w):
    row = lambda: next((c["rows"] for c in w.get("/data-check")["checks"] if c["key"] == "same_item"), [])  # noqa: E731
    theirs = str(items(w)[903]["_id"])
    r = row()
    assert [x["id"] for x in r] == [theirs] and r[0]["options"][0]["id"] == w.rover and "2 in stock" in r[0]["detail"]
    sale = w.run(db.sales.find_one({"source": "odoo"}))
    at = next(n for n, x in enumerate(sale["lines"]) if x["inventory_item_id"] == theirs)
    assert not sale["lines"][at]["cost_price"]
    w.post("/data-check/same_item/fix", {"ids": [theirs]})
    a = items(w)[903]
    assert str(a["_id"]) == w.rover and a["quantity"] == 2 and a["unit_price"] == 40000 and a["hsn_code"] == "85044010" and w.one("inventory_items", theirs) is None and row() == []
    sale = w.run(db.sales.find_one({"source": "odoo"}))
    assert sale["lines"][at]["inventory_item_id"] == w.rover and sale["lines"][at]["cost_price"] == 40000          # its profit can be worked out now
    full(w)
    assert str(items(w)[903]["_id"]) == w.rover and w.run(db.inventory_items.count_documents({"name": {"$regex": "10120"}})) == 1


def test_one_that_is_in_use_is_left_to_a_person(w):
    w.fake.data["product.product"][904] = product("BRANDPOWER NEON-70 TOWER", "", 0.0, write_date="2027-01-01 05:00:00")
    w.add("inventory_items", name="Brand Power Neon 70", sku_code="BR-NE-70", category="inverters", quantity=1, unit_price=900, margin_pct=10, gst_percentage=18, active=True)
    full(w)
    theirs = str(items(w)[904]["_id"])
    w.run(db.inventory_transactions.insert_one({"item_id": theirs, "type": "purchase_in", "quantity": 3, "user_name": "Somebody"}))
    r = next(c["rows"] for c in w.get("/data-check")["checks"] if c["key"] == "same_item")
    assert r[0]["open_only"] and "by hand" in r[0]["detail"]
    w.post("/data-check/same_item/fix", {"ids": [theirs]})
    assert w.one("inventory_items", theirs)
