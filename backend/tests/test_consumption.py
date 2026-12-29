"""Material: what the quotation allowed against what the job took."""
import pytest
from inproc import World, db

import consumption


@pytest.fixture(scope="module")
def w():
    with World("used") as world:
        world.empty()
        for c in ("material_reconciliation", "material_usage_logs", "site_diaries"):
            world.run(db[c].delete_many({}))
        world.panel = world.item("Panel 540", qty=100, cost=9000, gst=5, category="solar_panels")
        world.cable = world.item("4 sq mm wire", qty=500, cost=50, category="cables_accessories")
        world.rail = world.item("Rail", qty=100, cost=400, category="mounting_structures")
        world.meter = world.item("Meter box", qty=20, cost=1500, category="bos")
        yield world


def job(w, status="approved", **x):
    lines = {"panels": {"amount": 60000, "cost": 54000}, "structure": {"amount": 11000, "cost": 10000}, "cabling": {"amount": 4400, "cost": 4000}}
    p = w.project(200000, 9000, status=status, custom_fields={"proposed_solution": {"system_type": "on-grid", "system_size_kw": 3, "panel_item_id": w.panel, "panel_count": 6}}, selected_items=[{"inventory_item_id": w.meter, "name": "Meter box", "quantity": 1, "unit_price": 1500}], **x)
    w.run(db.projects.update_one({"_id": w.one("projects", p)["_id"]}, {"$set": {"cost_estimation.system_lines": lines}}))
    return p


def send(w, p, *items):
    return w.post("/deliveries", {"project_id": p, "customer_name": "X", "items": [{"inventory_item_id": i, "name": n, "qty": q} for i, n, q in items]})["id"]


def by(got):
    return {r["name"].split(" used")[0]: r for r in got["rows"]}


def test_numbers_against_numbers_and_rupees_against_rupees(w):
    p = w.site = job(w)
    got = w.get(f"/projects/{p}/material-use")
    assert got["state"] == "none" and [r["name"] for r in got["rows"]] == ["Panel 540 used", "Meter box used"] and got["over"] == 0
    send(w, p, (w.panel, "Panel", 6), (w.cable, "Wire", 100))
    got = w.get(f"/projects/{p}/material-use")
    r = by(got)
    assert (r["Panel 540"]["quoted"], r["Panel 540"]["actual"], r["Panel 540"]["over_value"]) == (6, 6, 0)
    assert (r["Cables and electrical"]["quoted_value"], r["Cables and electrical"]["actual_value"], r["Cables and electrical"]["over_pct"]) == (4000, 5000, 25.0)
    assert not r["Structure"]["started"] and not r["Meter box"]["started"] and got["over"] == 1000          # what still has to go isn't a saving
    send(w, p, (w.rail, "Rail", 20), (w.panel, "Panel", 1))
    got = w.get(f"/projects/{p}/material-use")
    assert by(got)["Panel 540"]["diff"] == 1 and by(got)["Structure"]["over_value"] == -2000 and got["over"] == 10000
    a = [x for x in w.get(f"/alerts/project/{p}")["alerts"] if x["type"] == "material_variance"]
    assert [(x["message"], x["impact"]) for x in a] == [("Panel 540 used: 16.7% more than estimated, 7 against 6 quoted", 9000), ("Cables and electrical: 25.0% more than estimated, ₹5,000 against ₹4,000 allowed", 1000)]


def test_the_material_check_says_where_it_went(w):
    p = w.site
    w.run(db.projects.update_one({"_id": w.one("projects", p)["_id"]}, {"$set": {"status": "completed", "completed_at": "2026-12-20T06:00:00+00:00"}}))
    d = w.get(f"/material-reconciliation/{p}")
    use = {w.panel: (6, 0, 1, 0), w.cable: (70, 20, 0, 5), w.rail: (20, 0, 0, 0)}
    for ln in d["lines"]:
        a, b, c, e = use.get(ln["inventory_item_id"], (0, 0, 0, 0))
        ln.update({"qty_consumed": a, "qty_returned": b, "qty_damaged": c, "qty_at_site": e})
    w.put(f"/material-reconciliation/{p}", {"status": "verified", "lines": d["lines"]})
    got = w.get(f"/projects/{p}/material-use")
    r = by(got)
    wire = r["Cables and electrical"]["items"][0]
    assert got["state"] == "checked" and (wire["sent"], wire["back"], wire["at_site"], wire["actual"], wire["used"], wire["missing"]) == (100, 20, 5, 75, 70, 5)
    assert (r["Panel 540"]["actual"], r["Panel 540"]["damaged"]) == (7, 1) and got["damaged"] == 9000 and got["missing"] == 250 and got["at_site"] == 250
    assert got["over"] == 9000 - 2000 - 250 - 1500          # finished: what took less counts too, and the meter box that never went
    rep = w.get("/reports/excess_material")
    assert rep["summary"]["more_than_quoted_value"] == got["over"] and rep["rows"][0]["checked"] == "Yes"
    kw = {x["material"]: (x["quotations_allow_per_kw_amount"], x["jobs_took_per_kw_amount"]) for x in w.get("/reports/excess_material", tab="per_kw")["rows"]}
    assert kw == {"Structure": (3333, 2667), "Cables and electrical": (1333, 1250)}


def test_costs_are_hidden_from_who_may_not_see_them(w):
    mgr = w.person("mgr", role="manager")
    got = w.get(f"/projects/{w.site}/material-use", by=mgr)
    assert got["hidden"] and "over" not in got and not any("value" in k or k == "unit_cost" for r in got["rows"] for k in [*r, *(r.get("items") or [{}])[0]])


def test_old_usage_notes_are_still_read(w):
    p = w.project(100000, 5000, selected_items=[{"name": "Pipe", "quantity": 10, "unit_price": 100}])
    w.post("/material-usage", {"project_id": p, "item_name": "Pipe", "estimated_qty": 10, "actual_qty": 14, "wastage": 2})
    r = w.get(f"/projects/{p}/material-use")["rows"][0]
    assert (r["quoted"], r["actual"], r["damaged"], r["over_value"]) == (10, 14, 2, 400)
    assert consumption.beyond({"rows": [r]}, 15)[0]["pct"] == 40.0
