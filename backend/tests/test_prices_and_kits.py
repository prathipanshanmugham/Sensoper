"""Price list, package rates, work rates and kits."""
import pytest
from bson import ObjectId
from inproc import World, db


@pytest.fixture(scope="module")
def w():
    with World("pricekit") as world:
        world.empty()
        for c in ("material_kits", "pricing_slabs", "service_rates", "price_history"):
            world.run(db[c].delete_many({}))
        yield world


def row(w, item):
    return next(r for r in w.get("/pricelist")["items"] if r["id"] == item)


def test_a_price_can_be_set_and_emptied_again(w):
    i = w.item("Inverter", 3, 10000, 5)
    assert row(w, i)["margin_missing"]
    r = w.put(f"/pricelist/items/{i}", {"margin_pct": 20, "gst_percentage": 18, "hsn_code": "8504"})
    assert (r["selling_price"], r["price_incl_gst"], r["hsn_code"]) == (12000, 14160, "8504")
    before = w.run(db.price_history.count_documents({"product_id": i}))
    w.put(f"/pricelist/items/{i}", {"margin_pct": 20})                                 # the same again is no change
    assert w.run(db.price_history.count_documents({"product_id": i})) == before
    assert w.put(f"/pricelist/items/{i}", {"margin_pct": None})["margin_missing"]
    w.put(f"/pricelist/items/{i}", {"gst_percentage": 99}, want=400)
    w.put(f"/pricelist/items/{i}", {"margin_pct": 4000}, want=400)
    w.put("/pricelist/items/nonsense", {"margin_pct": 4}, want=404)


def test_a_change_of_many_items_is_all_or_nothing(w):
    a, b, c = w.item("A", 1, 100, 5, margin_pct=10), w.item("B", 1, 100, 5, margin_pct=295), w.item("C", 1, 100, 5)
    e = w.post("/pricelist/bulk", {"item_ids": [a, b, c], "action": "adjust_margin_pts", "value": 10}, want=400)
    assert "Nothing was changed" in e["detail"] and w.one("inventory_items", a)["margin_pct"] == 10
    r = w.post("/pricelist/bulk", {"item_ids": [a, c], "action": "adjust_margin_pts", "value": 10})
    assert (r["updated"], r["skipped"]) == (1, 1) and w.one("inventory_items", a)["margin_pct"] == 20            # C has no margin to change


def test_another_branch_s_items_are_not_on_the_list(w):
    north, south = w.post("/locations", {"name": "North pricekit", "type": "branch"})["id"], w.post("/locations", {"name": "South pricekit", "type": "branch"})["id"]
    mgr = w.person("nira", "manager", north)
    allowed = w.get("/permissions/manager")["permissions"]
    allowed["module_pricelist"] = {**(allowed.get("module_pricelist") or {}), "view": True, "edit": True}
    w.put("/permissions/manager", {"permissions": allowed})
    here, there = w.item("Here", 1, 100, 5, location_id=north), w.item("There", 1, 100, 5, location_id=south)
    seen = {r["id"] for r in w.get("/pricelist", by=mgr)["items"]}
    assert here in seen and there not in seen
    r = w.post("/pricelist/bulk", {"item_ids": [here, there], "action": "set_gst", "value": 18}, by=mgr)
    assert r["updated"] == 1 and w.one("inventory_items", there)["gst_percentage"] == 5


def test_work_rates_are_checked_and_removed_ones_leave_the_list(w):
    r = w.post("/catalogue/products/service", {"name": " Fixing ", "unit": "per_kw", "rate": 3000, "margin_pct": 10, "gst_pct": 18})
    assert r["name"] == "Fixing"
    w.put(f"/catalogue/products/service/{r['id']}", {"rate": "a lot"}, want=400)
    w.put(f"/catalogue/products/service/{r['id']}", {"gst_pct": 118}, want=400)
    assert w.put(f"/catalogue/products/service/{r['id']}", {"rate": 3500})["rate"] == 3500
    assert w.one("service_rates", r["id"])["margin_pct"] == 10
    w.delete(f"/catalogue/products/service/{r['id']}")
    assert not w.get("/catalogue/products/service")


def kit(**x):
    return {"name": "3 kW home", "category": "on-grid", "capacity_kw": 3, "lines": [], **x}


def test_a_kit_shows_today_s_cost_and_how_many_can_be_made(w):
    panel, inv = w.item("Panel 540", 13, 10000, 5, margin_pct=10), w.item("Inverter 3", 2, 20000, 5, margin_pct=10)
    lines = [{"inventory_item_id": panel, "name": "old name", "quantity": 6}, {"inventory_item_id": inv, "name": "Inv", "quantity": 1}]
    w.post("/material-kits", kit(lines=[]), want=400)
    w.post("/material-kits", kit(lines=[{"name": "X", "quantity": 0}]), want=422)
    k = w.post("/material-kits", kit(lines=lines))["id"]
    r = w.get(f"/material-kits/{k}")
    assert (r["cost"], r["price"], r["price_with_gst"], r["can_make"], r["without_price"]) == (80000, 88000, 92400, 2, 0)
    assert r["lines"][0]["name"] == "Panel 540 pricekit"
    w.run(db.inventory_items.update_one({"_id": ObjectId(panel)}, {"$set": {"unit_price": 11000, "active": False}}))
    r = w.get(f"/material-kits/{k}")
    assert r["lines"][0]["gone"] and r["without_price"] == 1 and r["cost"] == 20000
    assert "a kit" in w.delete(f"/inventory/items/{inv}", want=400)["detail"]                    # a part of a kit isn't deleted from stock


def test_a_range_can_be_emptied_and_a_kit_switched_off(w):
    k = w.post("/material-kits", kit(name="5 kW", capacity_kw=5, capacity_min_kw=4, capacity_max_kw=6, lines=[{"name": "Labour", "quantity": 1}]))["id"]
    w.put(f"/material-kits/{k}", {"capacity_min_kw": None, "capacity_max_kw": None})
    r = w.get(f"/material-kits/{k}")
    assert r["capacity_min_kw"] is None and r["capacity_max_kw"] is None
    w.put(f"/material-kits/{k}", {"active": False})
    assert k not in {x["id"] for x in w.get("/material-kits")} and k in {x["id"] for x in w.get("/material-kits", include_off="true")}
    w.get("/material-kits/nonsense", want=404)


def test_a_small_kit_is_not_offered_for_a_big_plant(w):
    w.post("/material-kits", kit(name="10 kW", capacity_kw=10, lines=[{"name": "Labour", "quantity": 1}]))
    m = lambda kw: (w.get("/material-kits/match", system_type="on-grid", capacity_kw=kw)["match"] or {}).get("name")  # noqa: E731
    assert (m(9), m(12), m(100)) == ("10 kW", "10 kW", None)


def test_a_pump_kit_is_priced_by_its_hp(w):
    w.post("/pricing-slabs", {"category": "solar-pump", "unit": "hp", "gst_pct": 5, "slabs": [{"from_value": 1, "to_value": 10, "rate_per_unit": 50000, "effective_from": "2026-01-01"}]})
    k = w.post("/material-kits", kit(name="5 HP pump", category="solar-pump", capacity_kw=4.8, lines=[{"name": "Pump", "quantity": 1}]))["id"]
    assert w.get(f"/material-kits/{k}")["slab_price"] is None                       # 4.8 kW x a rate per HP is no price
    w.put(f"/material-kits/{k}", {"size_value": 5})
    assert w.get(f"/material-kits/{k}")["slab_price"]["total"] == 250000


def test_a_rupee_is_no_price(w):
    """Odoo gives ₹1 to whatever nobody has priced; it went on the customers' price list. Its own entries for tips and gift cards aren't goods."""
    w.item("Nobody priced it", 0, 1, 18, margin_pct=0)
    w.item("Real thing", 5, 500, 18, margin_pct=10)
    w.item("Tips", 0, 0, None, margin_pct=None, is_service=True)
    rows = {r["name"].split(" pricekit")[0].strip(): r for r in w.get("/pricelist")["items"]}
    assert rows["Nobody priced it"]["gaps"] == ["cost"] and rows["Real thing"]["gaps"] == [] and rows["Tips"]["gaps"] == []
