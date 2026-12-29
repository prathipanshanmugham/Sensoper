"""Every report, the investor view, customer cost by channel, commission, loans and readings on the shared figures."""
from datetime import date, timedelta

import pytest
from bson import ObjectId
from inproc import World, db

import channels
import report_book
from dates import add_months, today_ist
from live_sync import areas, topic_for
from loans import apply_payments, next_due

T = today_ist()
TODAY = T.isoformat()


def ago(n):
    return (T - timedelta(days=n)).isoformat()


@pytest.fixture(scope="module")
def w():
    with World("books") as world:
        world.empty()
        for c in ("material_usage_logs", "website_leads", "commission_rules", "commission_links", "pay_extras", "readings", "audits", "assets", "support_tickets"):
            world.run(db[c].delete_many({}))
        world.person("selvi", "staff")
        world.selvi = str(world.run(db.users.find_one({"email": {"$regex": "^selvi"}}))["_id"])
        # won: ₹2,00,000 incl. ₹10,000 GST with a ₹78,000 subsidy the customer gets
        world.won = world.project(200000, 10000, 78000, approved_at=f"{ago(3)}T05:00:00+00:00", created_by=world.selvi, created_by_name="Selvi books", customer={"name": "Ravi", "phone": "98765 11111"})
        world.project(90000, 4500, status="rejected", rejected_at=f"{ago(2)}T05:00:00+00:00", approved_at=None, created_by_name="SELVI BOOKS")
        world.project(70000, 3500, status="draft", approved_at=None, created_by_name="Selvi Books")
        world.add("website_leads", name="Ravi", phone="+91 98765 11111", channel="meta_ads", status="won", value=200000, created_at=f"{ago(20)}T05:00:00+00:00")
        world.add("website_leads", name="Mani", phone="9876522222", channel="walk_in", status="lost", created_at=f"{ago(10)}T05:00:00+00:00")
        world.panel, world.wire = world.item("Panel", qty=20, cost=1000, reorder_level=5), world.item("Wire", qty=2, cost=0, reorder_level=5)
        world.good = world.sale([world.line(world.panel, 2, 1500)], payments=[{"mode": "cash", "amount": 3540}], customer={"name": "Sale One", "phone": "9876533333"}, lead_source="exhibitions")
        world.thin = world.sale([world.line(world.panel, 1, 1010)])
        world.blind = world.sale([world.line(world.wire, 1, 500)])
        world.post("/accounts", {"entry_type": "marketing_expense", "entry_date": ago(5), "amount": 5000, "marketing_channel": "meta", "paid_by": "bank"})
        world.post("/accounts", {"entry_type": "operational_expense", "entry_date": ago(4), "amount": 700, "description": "Fuel", "paid_by": "cash"})
        yield world


def rep(w, kind, **q):
    return w.get(f"/reports/{kind}", **q)


SALES = 200000 + 3540 + 1191.8 + 590


def test_every_report_opens_with_and_without_data(w):
    for kind in report_book.REPORTS:
        for q in ({}, {"date_from": "2019-01-01", "date_to": "2019-01-31"}):
            r = rep(w, kind, **q)
            assert r["title"] and isinstance(r["summary"], dict) and isinstance(r["rows"], list), kind
            assert all(isinstance(c["value"], (int, float)) for c in r["chart_data"]), kind
            for t in r["tabs"]:
                assert rep(w, kind, tab=t, **q)["tab"] == t
        assert rep(w, kind, date_from="2019-01-01", date_to="2019-01-31")["rows"] == [] or kind in ("inventory_material", "assets", "tools", "reading_analysis", "employee_performance", "subsidy_papers", "serial_numbers", "customer_credit"), kind          # these show how things stand today
    rep_ = w.get("/reports/nonsense", want=404)
    assert "Unknown" in rep_["detail"]
    w.get("/reports/inbound", want=400, date_from="last week")
    w.get("/reports/inbound", want=400, date_from=TODAY, date_to=ago(5))


def test_sales_report_is_the_ceo_report(w):
    r = rep(w, "sales_revenue", date_from=ago(30), date_to=TODAY)
    ceo = w.get("/reports/ceo", period="custom", start=ago(30), end=TODAY)
    assert r["summary"]["revenue"] == round(ceo["headline"]["revenue"]["value"]) == round(SALES)
    assert r["summary"]["win_rate_pct"] == 50.0                                              # 1 won, 1 rejected; the draft isn't decided
    src = {x["source"]: x for x in rep(w, "sales_revenue", tab="lead_sources")["rows"]}
    assert src["Facebook / Instagram ads"]["revenue"] == 200000 and src["Exhibition / event"]["revenue"] == 3540
    assert [p["person"] for p in rep(w, "sales_revenue", tab="by_person")["rows"]].count("Selvi books") == 1


def test_profit_report_separates_what_has_no_cost(w):
    r = rep(w, "profit_leakage")
    rows = {x["ref"]: x for x in r["rows"]}
    assert rows[w.good["invoice_number"]]["profit"] == 1000 and rows[w.good["invoice_number"]]["gst"] == 540          # GST used to show as 0
    assert rows[w.thin["invoice_number"]]["check"] == "Below 8%" and rows[w.blind["invoice_number"]]["check"] == "Cost missing"
    assert rows[w.blind["invoice_number"]]["profit"] is None


def test_credit_report_lists_dues_not_quotations(w):
    r = rep(w, "customer_credit", tab="to_collect")
    assert {x["ref"] for x in r["rows"]} == {w.thin["invoice_number"], w.blind["invoice_number"]}
    assert rep(w, "customer_credit", tab="running_projects")["rows"][0]["balance"] == 200000
    assert r["summary"]["outstanding"] == round(w.get("/accounts/dues")["summary"]["total"])


def test_tax_report_has_only_bills(w):
    r = rep(w, "compliance_tax")
    assert r["summary"]["tax_invoices_count"] == 3 and r["summary"]["gst_on_sales_amount"] == round(540 + 181.8 + 90)


def test_stock_report_counts_what_was_sold(w):
    r = rep(w, "inventory_material", tab="movement")
    panel = next(x for x in r["rows"] if x["product"].startswith("Panel"))
    assert (panel["times_out"], panel["quantity_out"]) == (2, 3) and r["summary"]["low_stock_count"] == 1             # sales never showed as movement before
    assert rep(w, "inventory_material", tab="movement", movement_type="slow")["rows"]


def test_customer_cost_by_channel(w):
    assert [channels.channel(x) for x in ("meta", "Meta_Ads", "exhibitions", "organic", "", "word of mouth")] == ["meta_ads", "meta_ads", "exhibition", "website", None, "other"]
    r = w.get("/reports/cac")
    meta = next(c for c in r["channels"] if c["channel"] == "meta_ads")
    assert (meta["spend"], meta["customers"], meta["revenue"], meta["cac"]) == (5000, 1, 200000, 5000)                # the spend and its customer used to be on two rows
    assert r["total_customers"] == 4 and r["blended_cac"] == 1250
    assert w.get("/reports/cac", start=TODAY)["total_customers"] == 3                                                 # Ravi first bought three days ago


def test_investors_see_the_same_figures(w):
    from investors import business_snapshot
    s = w.run(business_snapshot(db, 12))
    assert s["kpis"]["revenue"] == round(SALES) and s["kpis"]["collected"] == 3540 and s["kpis"]["margin_pct"] is not None
    assert s["cash"] == {"billed": 200000, "collected": 0, "to_collect": 200000, "collected_pct": 0.0, "credit_outstanding": round(1191.8 + 590)}
    assert len(s["growth"]) == 12 and s["growth"][-1]["direct_sales"] + sum(m["direct_sales"] for m in s["growth"][:-1]) == round(3540 + 1191.8 + 590)


def test_commission_is_on_the_full_price_and_paid_once(w):
    """₹50,000 of a ₹2,00,000 order: a quarter of it, not ₹50,000 of the ₹1,22,000 left after the subsidy."""
    w.add("commission_rules", active=True, name="1%", mode="percent", percent=1, base="before_gst", user_ids=[])
    pay = w.post("/payments", {"project_id": w.won, "amount": 50000, "payment_method": "bank", "paid_on": ago(1)})["id"]
    gone = w.post("/payments", {"project_id": w.won, "amount": 10000, "payment_method": "bank", "paid_on": ago(1)})["id"]
    w.post(f"/payments/{gone}/void", {"reason": "Typed twice"})
    month = ago(1)[:7]
    me = w.get("/payroll/commission", month=month)["people"][0]
    assert (me["collected"], me["base"], me["amount"]) == (50000, 47500, 475)
    w.post("/payroll/commission/approve", {"month": month})
    w.post("/payroll/commission/approve", {"month": month}, want=409)
    assert w.run(db.pay_extras.count_documents({"source": "commission"})) == 1 and w.get("/payroll/commission", month=month)["people"] == []
    w.post(f"/payments/{pay}/void", {"reason": "Wrong"}, want=400)                           # its commission is already approved
    assert w.get(f"/projects/{w.won}/report")["balance"] == 150000


def test_overdraft_balance_and_next_emi():
    od = {"principal": 4500000, "disbursed_amount": 0, "interest_rate": 10, "loan_type": "od_cc"}
    assert apply_payments(od, [])["balance"] == 0                                             # nothing used: it used to count the whole limit as owed
    assert apply_payments(od, [{"kind": "drawdown", "amount": 100, "date": "2026-10-01"}, {"kind": "balance", "amount": 3888000, "date": "2026-12-01"}])["balance"] == 3888000
    term = {"first_emi_date": "2026-01-10", "emi_day": 10}
    assert next_due(term, date(2026, 12, 9)) == date(2026, 12, 10)
    assert next_due(term, date(2026, 12, 9), [{"kind": "emi", "date": "2026-12-08"}]) == date(2027, 1, 10)      # paid ahead of its day


def test_overdraft_interest_is_in_the_twelve_months(w):
    w.post("/loans", {"lender": "Canara Bank", "loan_type": "od_cc", "principal": 4500000, "disbursal_date": ago(60), "interest_rate": 12}, want=400)       # how much is used?
    lid = w.post("/loans", {"lender": "Canara Bank", "loan_type": "od_cc", "principal": 4500000, "disbursed_amount": 0, "disbursal_date": ago(60), "interest_rate": 12})["id"]
    out = w.get("/accounts/money-out")["total"]
    w.post(f"/loans/{lid}/payments", {"date": TODAY, "amount": 1200000, "kind": "balance"})
    r = w.get("/loans")
    assert r["totals"]["outstanding"] == 1200000 and {m["interest"] for m in r["next_12_months"]} == {12000}
    assert w.get("/accounts/money-out")["total"] == out                                      # a statement balance moves no money
    w.delete(f"/loans/{lid}")


def test_a_month_read_twice_is_corrected_not_added(w):
    r = w.post("/readings", {"site_name": "Site A", "start_date": ago(90), "days": 365, "estimated_monthly_kwh": 400})["id"]
    m1, m2 = (add_months(T, -n).isoformat()[:7] for n in (2, 1))
    for month, kwh in ((m1, 300), (m1, 420), (m2, 380)):
        w.post(f"/readings/{r}/generation", {"date": month, "kwh": kwh})
    w.post(f"/readings/{r}/generation", {"date": "soon", "kwh": 5}, want=400)
    w.post(f"/readings/{r}/generation", {"date": m1, "kwh": -5}, want=400)
    s = rep(w, "reading_analysis")
    assert s["summary"]["units_made_kwh"] == 800 and s["summary"]["units_expected_kwh"] == 800 and s["rows"][0]["status"] == "As expected"


def test_subsidy_reasons_are_counted_together(w):
    for n, why in enumerate(("Bank name mismatch", "bank  name mismatch", "No roof rights")):
        w.post("/subsidy/tracking", {"project_id": w.project(1000 + n, 0), "status": "rejected", "rejection_reason": why, "eligible_amount": 78000})
    w.post("/subsidy/tracking", {"project_id": w.won, "status": "applied", "application_date": ago(70), "claimed_amount": 78000, "eligible_amount": -5}, want=400)
    w.post("/subsidy/tracking", {"project_id": w.won, "status": "applied", "application_date": ago(70), "claimed_amount": 78000})
    r = w.get("/subsidy/analytics")
    assert r["rejection_reasons"][0] == {"reason": "Bank name mismatch", "count": 2} and r["stuck_applications"][0]["days"] == 70
    w.run(db.subsidy_tracking.delete_many({"project_id": {"$in": [str(p["_id"]) for p in w.run(db.projects.find({}, {"_id": 1}).to_list(None))]}}))


def test_a_payment_refreshes_every_screen_that_shows_it():
    assert set(areas(topic_for("POST", "/api/accounts/receive"))) >= {"accounts", "money", "sales", "projects", "credits"}
    assert "inventory" in areas(topic_for("POST", "/api/sales")) and areas(None) == ()


def test_crew_figures_are_from_won_work_at_the_full_price(w):
    from internal_teams import compute_team_performance
    p = w.one("projects", w.won)
    done = {**p, "status": "completed", "installation_date": ago(1), "completed_at": f"{ago(1)}T05:00:00+00:00"}
    r = compute_team_performance([p, done, {**p, "status": "draft"}])
    assert (r["projects_handled"], r["projects_completed"], r["on_time_pct"], r["revenue_handled"]) == (2, 1, 100.0, 400000)
    assert ObjectId.is_valid(w.won)
