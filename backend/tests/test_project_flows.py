"""A solar project from draft to GST invoice: the full price, one live invoice, dates that don't move, and nothing lost on the way."""
import pytest
from inproc import World, db

import project_numbers as pn
from dates import today_ist

SYS = {"panels": {"amount": 60000, "margin_pct": 20, "gst_pct": 5, "gst_amount": 3000}, "inverter": {"amount": 30000, "margin_pct": 20, "gst_pct": 5, "gst_amount": 1500},
       "structure": {"amount": 10000, "cost": 8000, "gst_pct": 5, "gst_amount": 500}, "installation": {"amount": 20000, "cost": 15000, "gst_pct": 18, "gst_amount": 3600}}


@pytest.fixture(scope="module")
def w():
    with World("project-flows") as world:
        world.mgr = world.person("mgr", "manager")
        world.staff = world.person("stf", "staff")
        yield world


def body(kw=3, lines=None, subsidy=78000, total=None, **quick):
    lines = lines or SYS
    cost = total if total is not None else sum(x["amount"] for x in lines.values())
    return {"customer": {"name": "Muthukumar", "phone": "9442900000", "address": "Perundurai", "email": ""}, "location": {"address": "Perundurai", "state": "Tamil Nadu"}, "electrical": {"sanction_load_kw": 3, "connected_load_kw": 3, "monthly_consumption_units": 300, "eb_tariff": 6},
            "solar_system": {}, "mounting": {"roof_type": "RCC", "tilt_angle": 11, "structure_type": "GI"}, "additional": {"cable_length_meters": 20, "inverter_to_panel_distance": 5}, "selected_items": [], "manual_costs": [],
            "custom_fields": {"proposed_solution": {"total_cost": cost, "subsidy": subsidy, "system_size_kw": kw, "system_type": "on-grid",
                                                    "_quick": {"total_gst": sum(x.get("gst_amount", 0) for x in lines.values()), "lines": lines, **quick}}}}


def make(w, by=None, **kw):
    return w.post("/projects", body(**kw), by=by)["id"]


def approved(w, **kw):
    pid = make(w, **kw)
    w.post(f"/projects/{pid}/submit")
    w.post(f"/projects/{pid}/approve")
    return pid


def test_subsidy_is_not_taken_off_the_price_or_the_invoice(w):
    pid = approved(w)
    p = w.get(f"/projects/{pid}")
    assert p["price"] == 128600 and p["net_cost"] == 128600 - 78000 and p["subsidy_paid_to"] == "customer"
    inv = w.post(f"/projects/{pid}/invoice", {})
    assert inv["grand_total"] == 128600 and "bank account" in inv["subsidy_note"] and len(inv["line_items"]) == 4
    assert round(inv["total_taxable_value"] + inv["total_cgst"] + inv["total_sgst"] + inv["round_off"], 2) == 128600
    assert w.get("/projects")[0]["price"] == 128600


def test_package_price_is_billed_as_one_line(w):
    pid = approved(w, total=200000, pricing_source="slab", slab={"gst_pct": 8.9, "rate_per_unit": 66666.67, "unit": "kw", "value": 200000}, total_gst=17800)
    p = w.get(f"/projects/{pid}")
    inv = w.post(f"/projects/{pid}/invoice", {})
    assert inv["grand_total"] == p["price"] == 217800 and len(inv["line_items"]) == 1 and inv["line_items"][0]["gst_pct"] == 8.9
    card = w.get(f"/projects/{pid}/profit")
    assert card["package"] and card["gross_profit"] == round(200000 - (50000 + 25000 + 8000 + 15000), 2)


def test_no_price_or_no_gst_is_not_approved(w):
    empty = make(w, total=0, lines={"panels": {"amount": 0}})
    w.post(f"/projects/{empty}/submit")
    assert "no price" in w.post(f"/projects/{empty}/approve", want=400)["detail"]
    lines = {"panels": {"amount": 50000, "margin_pct": 10, "gst_pct": None}}
    pid = make(w, lines=lines)
    w.post(f"/projects/{pid}/submit")
    assert "GST % is not set for panels" in w.post(f"/projects/{pid}/approve", by=w.mgr, want=400)["detail"]
    w.put(f"/projects/{pid}/status", {"status": "approved"}, by=w.mgr, want=400)
    w.post(f"/projects/{pid}/approve", {"anyway": True}, by=w.mgr, want=400)
    w.post(f"/projects/{pid}/approve", {"anyway": True})                                     # an admin can, and it is noted
    assert w.one("projects", pid)["status_history"][-1]["approved_anyway"]
    w.post(f"/projects/{pid}/invoice", {}, want=400)                                         # but it can't be invoiced without GST


def test_won_day_stays_with_the_first_approval(w):
    pid = approved(w)
    w.run(db.projects.update_one({"reference_number": w.get(f"/projects/{pid}")["reference_number"]}, {"$set": {"won_at": "2026-10-05T06:00:00+00:00", "approved_at": "2026-10-05T06:00:00+00:00"}}))
    w.put(f"/projects/{pid}/status", {"status": "submitted", "reason": "Check the inverter"})
    w.post(f"/projects/{pid}/approve")
    p = w.one("projects", pid)
    assert pn.won_day(p) == "2026-10-05" and p["approved_at"][:10] != "2026-10-05"
    w.put(f"/projects/{pid}/status", {"status": "completed"})
    assert w.get(f"/projects/{pid}")["completed_at"]
    w.put(f"/projects/{pid}/status", {"status": "approved"})
    assert not w.one("projects", pid).get("completed_at") and pn.won_day(w.one("projects", pid)) == "2026-10-05"


def test_edits_that_need_a_fresh_yes(w):
    pid = approved(w)
    b = body()
    # a phone number isn't a reason to approve again
    r = w.put(f"/projects/{pid}", {"customer": {**b["customer"], "phone": "9442911111"}})
    assert r["status"] == "approved" and not r["changes"]
    dearer = body(lines={**SYS, "panels": {**SYS["panels"], "amount": 72000, "gst_amount": 3600}})["custom_fields"]
    r = w.put(f"/projects/{pid}", {"custom_fields": dearer}, by=w.mgr)
    assert r["status"] == "approved" and r["changes"] == ["price ₹1,28,600 → ₹1,41,200"]     # a manager may approve, so it stands (and is noted)
    # someone who may not approve sends it back
    import core
    perms = w.run(core.get_permissions("manager"))
    w.run(db.role_permissions.update_one({"role_name": "manager"}, {"$set": {"permissions": {**perms, "can_approve_quotation": False}}}, upsert=True))
    core._PERM_CACHE.clear()
    try:
        assert w.put(f"/projects/{pid}", {"custom_fields": b["custom_fields"]}, by=w.mgr)["status"] == "submitted"
        assert "price ₹1,41,200 → ₹1,28,600" in w.get(f"/projects/{pid}")["reapproval_reason"]
    finally:
        w.run(db.role_permissions.update_one({"role_name": "manager"}, {"$set": {"permissions": perms}}))
        core._PERM_CACHE.clear()


def test_rejected_quotation_can_be_corrected(w):
    pid = make(w, by=w.staff)
    w.post(f"/projects/{pid}/submit", by=w.staff)
    w.put(f"/projects/{pid}", {"custom_fields": body(kw=4)["custom_fields"]}, by=w.staff, want=400)
    w.post(f"/projects/{pid}/reject", {"reason": "Wrong inverter"})
    assert w.put(f"/projects/{pid}", {"custom_fields": body(kw=4)["custom_fields"]}, by=w.staff)["status"] == "draft"
    w.post(f"/projects/{pid}/submit", by=w.staff)
    assert w.get(f"/projects/{pid}")["rejection_reason"] is None


def test_invoice_guards_the_price_and_can_be_cancelled(w):
    pid = approved(w)
    first = w.post(f"/projects/{pid}/invoice", {})["invoice_number"]
    w.put(f"/projects/{pid}", {"custom_fields": body(lines={**SYS, "panels": {**SYS["panels"], "amount": 90000}})["custom_fields"]}, want=400)
    w.put(f"/projects/{pid}/status", {"status": "draft"}, want=400)
    w.post(f"/projects/{pid}/invoice/cancel", {"reason": ""}, want=400)
    w.post(f"/projects/{pid}/invoice/cancel", {"reason": "Wrong GSTIN"})
    w.get(f"/projects/{pid}/invoice", want=404)
    second = w.post(f"/projects/{pid}/invoice", {})["invoice_number"]
    assert second != first
    assert [c["invoice_number"] for c in w.get(f"/projects/{pid}/invoice")["cancelled_invoices"]] == [first]
    used = int(second.split("-")[-1])
    w.put("/invoice-settings", {"next_number": used}, want=400)                              # a used number can't come up again
    w.put("/invoice-settings", {"next_number": used + 5})


def test_deleting_keeps_the_order_until_someone_agrees(w):
    pid = approved(w)
    other = w.person("mgr2", "manager")
    w.post(f"/projects/{pid}/request-deletion", {"reason": "Entered twice"}, by=w.mgr)
    assert w.one("projects", pid)["status"] == "approved" and w.get(f"/projects/{pid}")["deletion_request"]
    req = next(r for r in w.get("/deletion-requests", status="pending") if r["project_id"] == pid)["id"]
    w.post(f"/deletion-requests/{req}/approve", by=w.mgr, want=403)
    w.post(f"/deletion-requests/{req}/reject", by=other)
    assert w.one("projects", pid)["status"] == "approved"                                    # it used to come back as a draft
    w.post("/payments", {"project_id": pid, "amount": 5000, "payment_method": "cash"})
    w.post(f"/projects/{pid}/request-deletion", {"reason": "Entered twice"}, by=w.mgr, want=400)
    assert "received" in w._send("delete", f"/projects/{pid}/force", want=400)["detail"]
    w.put(f"/projects/{pid}/status", {"status": "rejected", "reason": "x"}, want=400)


def test_completed_project_keeps_its_price(w):
    pid = approved(w)
    w.post(f"/projects/{pid}/complete", {"completion_drive_link": "https://drive.google.com/x"})
    w.put(f"/projects/{pid}", {"custom_fields": body(kw=5)["custom_fields"]}, want=400)
    w.put(f"/projects/{pid}", {"commissioning_date": today_ist().isoformat(), "notes": "Handed over"})
    assert pn.installed_day(w.one("projects", pid)) == today_ist().isoformat()


def test_the_customer_is_shown_what_they_really_owe():
    """₹2,00,000 with a ₹78,000 household subsidy: they pay us 2,00,000. A pump scheme pays us its share, so the farmer doesn't."""
    from customer_portal import build_dashboard_numbers
    ce = {"payable_total": 200000, "gross_total": 200000, "subsidy": 78000, "total_cost": 122000}
    pays = [{"amount": 50000, "paid_on": "2026-10-05"}, {"amount": 9000, "paid_on": "2026-10-06", "voided": True}, {"amount": 78000, "paid_on": "2026-11-01", "payer": "subsidy"}]
    home = build_dashboard_numbers({"cost_estimation": ce}, pays, None)["money"]
    assert (home["price"], home["paid"], home["balance"], home["net_cost"], len(home["payments"])) == (200000, 50000, 150000, 122000, 1)
    pump = build_dashboard_numbers({"cost_estimation": ce, "custom_fields": {"proposed_solution": {"system_type": "solar-pump"}}}, pays, None)["money"]
    assert (pump["price"], pump["balance"], pump["subsidy_to"]) == (122000, 72000, "company")


def test_subsidy_steps_carry_their_amount_and_date(w):
    """Marking a subsidy as paid with one tap counted as ₹0 in the reports: the step had no amount."""
    p = w.project(185000, 8809.52, subsidy=78000)
    t = w.get(f"/subsidy/tracking/{p}")
    assert t["status"] == "not_started" and t["quoted_amount"] == 78000 and t["paid_to"] == "customer"
    before = w.get("/subsidy/analytics")
    for st in ("applied", "approved", "disbursed"):
        w.post("/subsidy/tracking", {"project_id": p, "status": st})
    t = w.get(f"/subsidy/tracking/{p}")
    assert (t["eligible_amount"], t["claimed_amount"], t["approved_amount"], t["disbursed_amount"]) == (78000, 78000, 78000, 78000)
    assert t["application_date"] == t["disbursement_date"] == today_ist().isoformat() and t["days_to_disburse"] == 0
    after = w.get("/subsidy/analytics")
    assert after["total_disbursed"] - before["total_disbursed"] == 78000
    q = w.project(185000, 8809.52, subsidy=78000)
    w.post("/subsidy/tracking", {"project_id": q, "status": "approved", "approved_amount": 60000, "approval_date": "2026-11-02"})
    w.post("/subsidy/tracking", {"project_id": q, "status": "disbursed"})
    t = w.get(f"/subsidy/tracking/{q}")
    assert (t["claimed_amount"], t["approved_amount"], t["disbursed_amount"], t["approval_date"]) == (78000, 60000, 60000, "2026-11-02")


def test_gstin_stays_and_a_blank_phone_is_nobody(w):
    """The form's automatic save didn't know the GSTIN and wiped it; and two customers without a phone (saved as 0000000000)
    counted as one."""
    body = {"customer": {"name": "Lakshmi Industries", "phone": "9000000192", "address": "Saralai", "gstin": "33aabcs1234f1z5"}, "location": {"address": "Saralai"}, "electrical": {"sanction_load_kw": 0, "connected_load_kw": 0, "monthly_consumption_units": 0, "eb_tariff": 0}, "solar_system": {},
            "mounting": {"roof_type": "", "tilt_angle": 0, "structure_type": ""}, "additional": {"cable_length_meters": 0, "inverter_to_panel_distance": 0, "installation_complexity": "simple"}, "selected_items": [], "manual_costs": []}
    w.post("/projects", {**body, "customer": {**body["customer"], "gstin": "33AABCS"}}, want=400)
    p = w.post("/projects", body)["id"]
    assert w.get(f"/projects/{p}")["customer"]["gstin"] == "33AABCS1234F1Z5" and w.get(f"/projects/{p}")["mounting"]["tilt_angle"] == 0
    w.put(f"/projects/{p}", {"customer": {"name": "Lakshmi Industries", "phone": "9000000192", "address": "Saralai road"}})
    assert w.get(f"/projects/{p}")["customer"]["gstin"] == "33AABCS1234F1Z5"
    w.put(f"/projects/{p}", {"customer": {"name": "Lakshmi Industries", "phone": "", "address": "Saralai road", "gstin": ""}})
    assert not w.get(f"/projects/{p}")["customer"]["gstin"]
    w.post(f"/projects/{p}/submit", want=400)                      # no price, and no phone to call
    import money
    assert money.customer_key("Muthu", "0000000000") != money.customer_key("Balan", "0000000000")
    w.run(db.projects.delete_one({"_id": w.one("projects", p)["_id"]}))
