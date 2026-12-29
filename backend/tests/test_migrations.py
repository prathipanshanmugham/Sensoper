"""The one-time corrections that run when the new version starts."""
import pytest
from inproc import World, db

import migrations
import project_numbers as pn


@pytest.fixture(scope="module")
def w():
    with World("migrations") as world:
        yield world


def again(w, key):
    w.run(db.migrations.delete_one({"_id": key}))
    return w.run(migrations.run(db)).get(key)


def test_won_date_comes_from_the_activity_log_not_the_last_edit(w):
    p = w.add("projects", status="completed", updated_at="2026-12-20T00:00:00+00:00", created_at="2026-05-01T00:00:00+00:00", cost_estimation={"total_cost": 5})
    q = w.add("projects", status="approved", approved_at="2026-11-02T00:00:00+00:00", created_at="2026-05-01T00:00:00+00:00")
    for at, et, kind, new in (("2026-05-10T07:00:00+00:00", "project_status", "update", '{"status": "approved"}'), ("2026-06-01T07:00:00+00:00", "project_status", "update", '{"status": "completed"}')):
        w.add("audit_logs", entity_id=p, entity_type=et, action_type=kind, new_data=new, timestamp=at)
    w.add("audit_logs", entity_id=q, entity_type="project", action_type="approve", new_data=None, timestamp="2026-10-15T07:00:00+00:00")       # approved again in November
    assert again(w, "won_dates_v1")["projects"] == 2
    assert pn.won_day(w.one("projects", p)) == "2026-05-10" and pn.installed_day(w.one("projects", p)) == "2026-06-01"
    assert pn.won_day(w.one("projects", q)) == "2026-10-15"
    assert w.run(migrations.run(db)) == {}                                    # once


def test_old_estimates_get_their_full_price(w):
    p = w.add("projects", status="approved", cost_estimation={"total_cost": 107000, "subsidy": 78000, "gross_total": 185000, "total_gst": 8810, "system_cost": 176190, "system_lines": {}})
    assert again(w, "ce_numbers_v2")["projects"] >= 1
    ce = w.one("projects", p)["cost_estimation"]
    assert ce["payable_total"] == 185000 and ce["taxable_total"] == 176190 and pn.project_price(w.one("projects", p)) == 185000


def test_words_flags_and_categories(w):
    c = w.add("customer_credits", status="outstanding", total_amount=100, paid_amount=40)
    d = w.add("projects", status="deletion_requested", approved_at="2026-11-02T00:00:00+00:00")
    i = [w.item("a", category="solar_panel"), w.item("b", category="lithium_battery"), w.item("c", category="mppt_charge_controller")]
    for k in ("due_words_v1", "deletion_flag_v1", "categories_v1"):
        assert again(w, k)
    assert w.one("customer_credits", c)["status"] == "open" and w.one("customer_credits", c)["amount_paid"] == 40
    assert w.one("projects", d)["status"] == "approved" and w.one("projects", d)["deletion_requested"]
    assert [w.one("inventory_items", x)["category"] for x in i] == ["solar_panels", "batteries", "mppt_charge_controller"]


def test_the_subsidy_table_is_a_list_again(w):
    before = w.run(db.calc_config.find_one({"_id": "singleton"}))
    row = lambda kw, amt: {"upto_kw": kw, "amount": amt}       # noqa: E731
    out = w.put("/calculate/config", {"pm_surya_ghar": {"cap": 78000, "slabs": {"0": row(1, 30000), "1": row(2, 60000), "2": row(3, 78000)}}, "battery_unit_kwh": ""})
    assert out["pm_surya_ghar"]["slabs"] == [row(1, 30000), row(2, 60000), row(3, 78000)] and out.get("battery_unit_kwh") != ""
    assert out["cost_per_kwp"]                                                      # what wasn't sent is still there
    w.put("/calculate/config", {"cost_per_kwp": {"on-grid": -5}}, want=400)
    w.run(db.calc_config.update_one({"_id": "singleton"}, {"$set": {"pm_surya_ghar.slabs": {"0": row(1, 30000), "1": row(2, 60000)}}}))
    assert w.run(migrations._calc_table(db)) == {"settings": 1}
    assert w.get("/calculate/config")["pm_surya_ghar"]["slabs"] == [row(1, 30000), row(2, 60000)]
    w.run(db.calc_config.replace_one({"_id": "singleton"}, before)) if before else w.run(db.calc_config.delete_one({"_id": "singleton"}))
