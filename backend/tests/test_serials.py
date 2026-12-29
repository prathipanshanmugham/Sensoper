"""Serial numbers: in with the purchase, out with the delivery or the sale, back when that is undone, and warranty claims."""
import pytest
from inproc import World, db

import serials
from dates import today_ist

TODAY = today_ist().isoformat()


@pytest.fixture(scope="module")
def w():
    with World("serials") as world:
        world.empty()
        world.panel = world.item("Waaree 540 W DCR", qty=0, cost=9000, gst=5, category="solar_panels", specs={"wattage": 540, "warranty_years": 12})
        world.ndcr = world.item("Adani 550 W NDCR", qty=20, cost=8000, gst=5, category="solar_panels", specs={"wattage": 550})
        world.inv = world.item("Growatt 3 kW inverter", qty=3, cost=20000, gst=5, category="inverters", specs={"rated_kw": 3, "warranty_years": 5})
        world.cable = world.item("4 sq mm cable", qty=500, cost=50, category="cables_accessories")
        yield world


def numbers(prefix, a, b):
    return "\n".join(f"{prefix}{n:04d}" for n in range(a, b + 1))


def states(w, **q):
    return {s["serial"]: s["at"] for s in w.run(db.serials.find(q).to_list(None))}


def test_reading_what_was_typed():
    good, bad, twice = serials.clean(" wsmd-1001, WSMD1001\nwsmd 1002;;abc\n12")
    assert good == ["WSMD-1001"] and twice == 1 and [b["serial"] for b in bad] == ["WSMD", "1002", "ABC", "12"]          # four letters and four digits apart aren't one number
    assert serials.dcr_of({"name": "Avada 720 W Non DCR"}) is False and serials.dcr_of({"name": "Avada DCR 540"}) is True and serials.dcr_of({"name": "Avada 540"}) is None and serials.dcr_of({"name": "Avada DCR", "specs": {"is_dcr": False}}) is False


def test_from_the_purchase_to_the_roof(w):
    v = w.post("/vendors", {"name": "Sun Distributors", "phone": "9000033221"})["id"]
    po = w.post("/purchase-orders", {"vendor_id": v, "skip_reason": "t", "items": [{"inventory_item_id": w.panel, "name": "Panel", "qty": 10, "unit_price": 9000, "gst_pct": 5}, {"inventory_item_id": w.cable, "name": "Cable", "qty": 100, "unit_price": 50, "gst_pct": 18}]})["id"]
    w.put(f"/purchase-orders/{po}/approve")
    assert not w.get(f"/serials/at/po/{po}")["lines"]                      # nothing came in yet
    w.put(f"/purchase-orders/{po}/inbound", {"storage_location": {"zone": "A"}})
    at = w.get(f"/serials/at/po/{po}")
    assert [(x["name"], x["kind"], x["dcr"], x["qty"], x["have"]) for x in at["lines"]] == [("Waaree 540 W DCR serials", "panel", True, 10, 0)]          # the cable has none
    assert w.get("/serials/missing")["rows"][0]["need"] == 10
    w.post("/serials", {"place": "po", "ref": po, "item_id": w.panel, "serials": numbers("WS", 1, 11)}, want=400)          # 11 for 10 panels
    out = w.post("/serials", {"place": "po", "ref": po, "item_id": w.panel, "serials": numbers("WS", 1, 10) + "\nWS0001 xx"})
    assert (out["saved"], out["twice"], [p["serial"] for p in out["problems"]]) == (10, 1, ["XX"]) and not w.get("/serials/missing")["rows"]
    assert w.post("/serials", {"place": "po", "ref": po, "item_id": w.panel, "serials": "WS0001"})["same"] == 1

    p = w.project(price=200000, subsidy=78000)
    d = w.post("/deliveries", {"project_id": p, "customer_name": "Kavitha", "items": [{"inventory_item_id": w.panel, "name": "Panel", "qty": 6}, {"inventory_item_id": w.inv, "name": "Inverter", "qty": 1}]})["id"]
    at = w.get(f"/serials/at/delivery/{d}")
    assert len(at["store"][w.panel]) == 10 and [x["qty"] for x in at["lines"]] == [6, 1]
    out = w.post("/serials", {"place": "delivery", "ref": d, "item_id": w.panel, "serials": at["store"][w.panel][:6]})
    assert out["moved"] == 6 and not out["warnings"]
    assert w.post("/serials", {"place": "delivery", "ref": d, "item_id": w.inv, "serials": "GW3K00991"})["saved"] == 1          # one that was never entered in the store
    here = w.get(f"/serials/at/project/{p}")
    assert len(here["rows"]) == 7 and {r["state"] for r in here["rows"]} == {"At the site"} and here["needs_dcr"]
    assert w.post("/serials", {"place": "store", "item_id": w.panel, "serials": "WS0001"})["problems"][0]["why"].startswith("is already at the site: Proj serials, SCR-")

    w.run(db.projects.update_one({"_id": w.one("projects", p)["_id"]}, {"$set": {"status": "completed", "commissioning_date": TODAY}}))
    r = next(r for r in w.get(f"/serials/at/project/{p}")["rows"] if r["serial"] == "WS0001")
    assert r["state"] == "Installed" and r["warranty"]["from"] == TODAY and r["warranty"]["until"][:4] == str(int(TODAY[:4]) + 12 - (TODAY[5:] == "01-01"))
    found = w.get("/serials", q="ws0001")
    assert found["total"] == 1 and found["counts"]["project"] == 7 and found["counts"]["store_items"][0] == {"item_id": w.panel, "name": "Waaree 540 W DCR serials", "kind": "panel", "dcr": True, "numbers": 4, "in_stock": 4}
    assert w.get("/serials", q="Proj serials")["total"] == 7
    w.site, w.delivery, w.po = p, d, po


def test_ndcr_panels_on_a_subsidy_project_are_pointed_out(w):
    p = w.project(price=150000, subsidy=60000)
    out = w.post("/serials", {"place": "project", "ref": p, "item_id": w.ndcr, "serials": numbers("AD", 1, 4)})
    assert out["saved"] == 4 and "NDCR" in out["warnings"][0]
    assert {r["needs_dcr"] for r in w.get(f"/serials/at/project/{p}")["rows"]} == {True}
    assert [str(x["project"]["_id"]) for x in w.run(serials.ndcr_on_subsidy(db))] == [p]
    first = w.get(f"/serials/at/project/{p}")["rows"][0]
    w.put(f"/serials/{first['id']}", {"dcr": True})
    assert not next(r for r in w.get(f"/serials/at/project/{p}")["rows"] if r["id"] == first["id"])["needs_dcr"]
    q = w.project(price=150000)
    assert not w.post("/serials", {"place": "project", "ref": q, "item_id": w.ndcr, "serials": numbers("AD", 11, 12)})["warnings"]          # no subsidy there


def test_undoing_a_delivery_or_a_sale_brings_them_back(w):
    p = w.project()
    d = w.post("/deliveries", {"project_id": p, "customer_name": "Ravi", "items": [{"inventory_item_id": w.panel, "name": "Panel", "qty": 2}]})["id"]
    w.post("/serials", {"place": "delivery", "ref": d, "item_id": w.panel, "serials": "WS0007 WS0008"})
    w.delete(f"/deliveries/{d}")
    assert states(w, item_id=w.panel, at="store") == {f"WS{n:04d}": "store" for n in (7, 8, 9, 10)}
    s = w.sale([w.line(w.panel, 2, 11000), w.line(w.inv, 1, 25000)])["id"]
    w.post("/serials", {"place": "sale", "ref": s, "item_id": w.panel, "serials": ["WS0007", "WS0008"]})
    w.post("/serials", {"place": "sale", "ref": s, "item_id": w.inv, "serials": "GW3K00992"})
    row = w.get("/serials", q="ws0007")["rows"][0]
    assert row["state"] == "Sold" and row["warranty"]["from"] == TODAY and row["link"].endswith(s)
    w.post(f"/sales/{s}/return", {"reason": "Wrong size", "lines": [{"line_index": 0, "quantity": 1}]})
    assert states(w, sale_id=s) == {"WS0007": "sale", "WS0008": "sale", "GW3K00992": "sale"}          # one of two came back: a person says which
    w.put(f"/serials/{row['id']}", {"to": "store"})
    w.run(db.recent_saves.delete_many({}))          # the second one isn't a double click
    w.post(f"/sales/{s}/return", {"reason": "Everything", "refund_amount": 0})
    assert not states(w, sale_id=s) and states(w, key="GW3K00992") == {"GW3K00992": "store"}


def test_a_warranty_claim(w):
    s = next(r for r in w.get(f"/serials/at/project/{w.site}")["rows"] if r["kind"] == "inverter")
    out = w.post(f"/serials/{s['id']}/claim", {"problem": "No display", "supplier_name": "Growatt", "claim_no": "C-77"})
    w.post(f"/serials/{s['id']}/claim", {"problem": "Again"}, want=409)
    ret = next(r for r in w.get("/returns") if r["id"] == out["return_id"])
    assert (ret["serial"], ret["claim_no"], ret["reason"], ret["stock_taken"]) == ("GW3K00991", "C-77", "warranty", False)
    assert w.get("/serials", claim=True)["total"] == 1
    w.put(f"/returns/{ret['id']}/complete", {"outcome": "replaced", "new_serial": "WS0009"}, want=409)          # that one is a panel in the store
    w.put(f"/returns/{ret['id']}/complete", {"outcome": "replaced", "new_serial": "GW3K05555"})
    rows = {r["serial"]: r for r in w.get(f"/serials/at/project/{w.site}")["rows"]}
    assert "GW3K00991" not in rows and rows["GW3K05555"]["replaces"] == "GW3K00991" and rows["GW3K05555"]["warranty"]["until"] == s["warranty"]["until"]
    old = w.get("/serials", q="GW3K00991")["rows"][0]
    assert old["state"] == "Replaced" and old["replaced_by"] == "GW3K05555" and old["claim"] is None
    story = [h["what"] for h in w.get(f"/serials/{old['id']}")["history"]]
    assert story[0].startswith("Sent to Kavitha") and story[-1] == "Replaced by the brand with GW3K05555"


def test_corrections(w):
    a = w.get("/serials", q="WS0009")["rows"][0]
    w.put(f"/serials/{a['id']}", {"serial": "WS0010"}, want=409)
    w.put(f"/serials/{a['id']}", {"serial": "WS9999"})
    w.put(f"/serials/{a['id']}", {"to": "gone"}, want=400)
    w.put(f"/serials/{a['id']}", {"to": "gone", "note": "Cracked while unloading"})
    assert w.get("/serials", at="gone")["rows"][0]["serial"] == "WS9999"
    b = w.post("/serials", {"place": "store", "name": "Old battery", "kind": "battery", "serials": "BT123456"})
    assert b["saved"] == 1
    w.delete(f"/serials/{w.get('/serials', q='BT123456')['rows'][0]['id']}")
    w.post("/serials", {"place": "store", "serials": "BT123456"}, want=400)
    w.post("/serials/skip", {"place": "delivery", "ref": w.delivery})


def test_who_may(w):
    staff, mgr = w.person("staff"), w.person("mgr", role="manager")
    w.get("/serials", by=staff, want=403)
    w.post("/serials", {"place": "store", "item_id": w.panel, "serials": "WS7000"}, by=staff, want=403)
    assert w.get("/serials", by=mgr)["total"] > 5
    w.post("/serials", {"place": "store", "item_id": w.panel, "serials": "WS7000"}, by=mgr)
