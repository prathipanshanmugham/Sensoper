"""What a project really cost: goods sent to the site, subcontractors, money spent for it, against what the quotation had."""
from datetime import timedelta

import pytest

from dates import today_ist
from inproc import World, db
import project_costs


@pytest.fixture(scope="module")
def w():
    with World("site-costs") as world:
        world.empty()
        world.panel = world.item("Panel", qty=50, cost=10000, category="solar_panels")
        world.inv = world.item("Inverter", qty=5, cost=30000, category="inverters")
        world.vendor = world.post("/vendors", {"name": "Example Works", "phone": "9000077701"})["id"]
        yield world


def day(n=0):
    return (today_ist() - timedelta(days=n)).isoformat()


def job(w, status="approved", **extra):
    """₹2,10,000 incl. GST, ₹2,00,000 before: panels 1,00,000 (cost), inverter 30,000, structure 12,000, installation 15,000, lorry 3,000."""
    line = lambda cost, sell: {"amount": sell, "cost": cost, "gst_pct": 5, "gst_amount": sell * 0.05}
    ce = {"gross_total": 210000, "payable_total": 210000, "total_gst": 10000, "taxable_total": 200000, "subsidy": 0, "total_cost": 210000, "system_cost": 196000, "system_package": None, "items_breakdown": [],
          "system_lines": {"panels": line(100000, 120000), "inverter": line(30000, 38000), "structure": line(12000, 16000), "installation": line(15000, 22000)},
          "manual_costs": [{"description": "Lorry to the site", "amount": 3000, "margin_amount": 1000, "margin_pct": 33.33, "gst_pct": 5, "gst_amount": 200}]}
    return w.project(210000, 10000, status=status, cost_estimation=ce, customer={"name": "Kumaran Rice Mill", "phone": "9000077700"}, custom_fields={"proposed_solution": {"panel_count": 10, "panel_item_id": w.panel, "inverter_item_id": w.inv}}, **extra)


def send(w, pid, items, **x):
    return w.post("/deliveries", {"project_id": pid, "customer_name": "Kumaran Rice Mill", "items": items, **x})


def part(d, k):
    return next(p for p in d["parts"] if p["key"] == k)


def test_the_words_say_what_it_was():
    for words, kind in (("Lorry to Kumaran site", "transport"), ("Diesel for van", "transport"), ("Labour advance", "labour"), ("TNEB net meter fees", "fees"), ("Lunch for the team", "food_stay"), ("Crane 2 hours", "hire"), ("2 bags cement", "material"), ("Gift", "other")):
        assert project_costs.guess_type(words) == kind, words


def test_quoted_against_real_part_by_part(w):
    pid = job(w)
    d = w.get(f"/projects/{pid}/actual-cost")
    assert d["price"] == 200000 and d["quoted_cost"] == 160000 and d["quoted_profit"] == 40000 and d["actual_cost"] == 0
    assert d["profit"] == 40000 and d["missing_cost"] == 160000 and not d["complete"]                # nothing entered: all of it counts as quoted

    send(w, pid, [{"inventory_item_id": w.panel, "name": "Panel", "qty": 11}, {"inventory_item_id": w.inv, "name": "Inverter", "qty": 1}])
    w.run(db.inventory_items.update_one({"_id": w.one("inventory_items", w.panel)["_id"]}, {"$set": {"unit_price": 14000}}))          # a later price doesn't change what these cost
    d = w.get(f"/projects/{pid}/actual-cost")
    assert part(d, "material")["actual"] == 140000 and part(d, "material")["missing"] == 12000 and [m["what"] for m in d["missing"]] == ["Mounting Structure", "Installation & Commissioning", "Lorry to the site"]
    assert d["profit"] == 200000 - 140000 - 12000 - 15000 - 3000

    # money spent for the site, typed in Accounts
    w.post("/accounts", {"entry_type": "operational_expense", "entry_date": day(1), "amount": 4500, "description": "Lorry from store", "paid_by": "cash", "project_id": pid})
    w.post("/accounts", {"entry_type": "operational_expense", "entry_date": day(1), "amount": 1200, "description": "Net meter application", "paid_by": "upi", "project_id": pid})
    w.post("/accounts", {"entry_type": "operational_expense", "entry_date": day(1), "amount": 800, "description": "Welding of the structure", "paid_by": "cash", "project_id": pid, "cost_type": "material"})
    e = w.run(db.account_entries.find_one({"description": "Lorry from store"}))
    assert e["cost_type"] == "transport" and e["project_id"] == pid
    # a subcontractor's job counts whole, its payment doesn't count again
    sub = w.post("/partners", {"partner_type": "external_subcontractor", "name": "Selvam Works", "phone": "9000077702", "rate_card": [{"activity": "Installation", "unit": "job", "rate": 18000, "effective_from": "2026-01-01"}]})["id"]
    a = w.post(f"/partners/{sub}/assignments", {"project_id": pid, "activities": [{"activity": "Installation", "quantity": 1, "rate": 18000, "unit": "job"}], "retention_pct": 0})
    w.post(f"/partners/{sub}/payments", {"assignment_id": a["id"], "amount": 5000, "mode": "cash", "type": "advance"})
    d = w.get(f"/projects/{pid}/actual-cost")
    assert {k: part(d, k)["actual"] for k in ("material", "labour", "transport", "other")} == {"material": 140800, "labour": 18000, "transport": 4500, "other": 1200}
    assert d["complete"] and d["actual_cost"] == 164500 and d["profit"] == 35500 and d["margin_pct"] == 17.8 and any("Selvam Works" in x["what"] for x in d["lines"])
    # taken off the project again
    w.put(f"/accounts/{e['_id']}", {"project_id": ""})
    assert part(w.get(f"/projects/{pid}/actual-cost"), "transport")["actual"] == 0


def test_what_came_back_and_what_was_billed_apart_dont_count(w):
    pid = job(w, status="completed", completed_at=f"{day(3)}T05:00:00+00:00")
    send(w, pid, [{"inventory_item_id": w.inv, "name": "Inverter", "qty": 2}])
    send(w, pid, [{"inventory_item_id": w.panel, "name": "Panel", "qty": 3}], take_stock=False)          # sold on its own bill
    lines = w.get(f"/material-reconciliation/{pid}")["lines"]
    for ln in lines:
        ln.update({"qty_consumed": 1, "qty_returned": 1} if ln["name"].startswith("Inverter") else {"qty_consumed": ln["qty_issued"]})
    w.put(f"/material-reconciliation/{pid}", {"lines": lines, "status": "verified"})
    d = w.get(f"/projects/{pid}/actual-cost")
    assert part(d, "material")["actual"] == 30000 and [x["qty"] for x in d["lines"]] == [1] and d["finished"]


def test_services_on_an_order_and_our_own_days(w):
    pid = job(w)
    po = w.post("/purchase-orders", {"vendor_id": w.vendor, "project_id": pid, "skip_reason": "test", "items": [{"name": "Structure fabrication", "qty": 1, "unit_price": 11800, "gst_pct": 18, "price_includes_gst": True, "service": True},
                                                                                                                {"inventory_item_id": w.panel, "name": "Panel", "qty": 1, "unit_price": 9000, "gst_pct": 5}]})["id"]
    assert part(w.get(f"/projects/{pid}/actual-cost"), "material")["actual"] == 0          # not approved yet
    w.put(f"/purchase-orders/{po}/approve")
    d = w.get(f"/projects/{pid}/actual-cost")
    assert part(d, "material")["actual"] == 10000 and "Mounting Structure" not in [m["what"] for m in d["missing"]]          # the panel counts when it is sent

    w.add("site_diaries", project_id=pid, date=day(2), crew=[{"name": "Ravi", "count": 1}, {"role": "Helper", "count": 2}, {"name": "Selvam's team", "count": 4, "partner_id": "x"}])
    assert w.get(f"/projects/{pid}/actual-cost")["own_days"] == 3
    w.put("/project-costs/settings", {"own_day_cost": 700})
    d = w.get(f"/projects/{pid}/actual-cost")
    assert part(d, "labour")["actual"] == 2100 and d["own_day_cost"] == 700
    w.put("/project-costs/settings", {"own_day_cost": 0})


def test_an_item_without_a_cost_makes_the_profit_unknown(w):
    pid = job(w)
    free = w.item("Earthing kit", qty=5, cost=0, category="bos")
    send(w, pid, [{"inventory_item_id": free, "name": "Earthing kit", "qty": 1}])
    d = w.get(f"/projects/{pid}/actual-cost")
    assert d["not_known"] == [w.one("inventory_items", free)["name"]] and not d["complete"]


def test_who_sees_what(w):
    pid = job(w)
    w.post("/accounts", {"entry_type": "operational_expense", "entry_date": day(), "amount": 650, "description": "Auto to the site", "paid_by": "cash", "project_id": pid})
    mgr, staff = w.person("mgr", role="manager"), w.person("helper")
    w.get(f"/projects/{pid}/actual-cost", by=mgr, want=403)
    assert w.get(f"/projects/{pid}/site-costs", by=mgr)["total"] == 650
    w.get(f"/projects/{pid}/site-costs", by=staff, want=403)
    w.put("/project-costs/settings", {"own_day_cost": 5}, by=mgr, want=403)
    row = next(r for r in w.get("/accounts/money-out")["rows"] if r["what"] == "Auto to the site")
    assert row["project"].startswith("Kumaran Rice Mill, ")


def test_the_report_and_the_data_check(w):
    w.empty()
    done, running = job(w, status="completed", completed_at=f"{day(3)}T05:00:00+00:00"), job(w)
    w.add("account_entries", entry_type="operational_expense", entry_date=day(5), amount=2500, description="Kumaran transport", paid_by="cash", created_at=f"{day(5)}T05:00:00+00:00")
    r = w.get("/reports/project_costs")
    assert [x["project_id"] for x in r["rows"]] == [done] and r["tabs"] == ["finished", "running_projects"] and r["rows"][0]["not_entered_yet"] and r["rows"][0]["profit"] is not None
    assert [x["project_id"] for x in w.get("/reports/project_costs", tab="running_projects")["rows"]] == [running]
    c = next(c for c in w.get("/data-check")["checks"] if c["key"] == "site_costs")
    assert len(c["rows"]) == 1 and {o["id"] for o in c["rows"][0]["options"]} == {done, running}
    w.post("/data-check/site_costs/fix", {"ids": [c["rows"][0]["id"]], "value": done})
    assert part(w.get(f"/projects/{done}/actual-cost"), "transport")["actual"] == 2500
    assert not next(c for c in w.get("/data-check")["checks"] if c["key"] == "site_costs")["rows"]
