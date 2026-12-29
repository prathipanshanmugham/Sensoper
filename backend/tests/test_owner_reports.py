"""Every record has a branch, each branch's profit, what each person did, and the summary of the day."""
from datetime import timedelta

import pytest
from bson import ObjectId
from inproc import World, db

import agent_rules
import daily_jobs
import daily_summary
import locations
from dates import today_ist

T = today_ist()
ago = lambda n: (T - timedelta(days=n)).isoformat()  # noqa: E731
EXTRA = ("daily_summaries", "daily_summary_settings", "daily_reports", "attendance", "internal_teams", "site_diaries", "employee_scores", "notifications", "partner_payments", "data_check_ok", "daily_jobs", "role_permissions")


@pytest.fixture(scope="module")
def w():
    with World("owner") as world:
        world.empty()
        for c in EXTRA:
            world.run(db[c].delete_many({}))
        b = lambda name, **x: world.add("locations", name=name, active=True, **{"type": "branch", **x})  # noqa: E731
        world.erode, world.salem, world.karur = b("Sensoper_Erode", type="head_office", district="Erode"), b("Sensoper_Salem"), b("Sensoper Karur")
        world.panel = world.item("Panel", qty=100, cost=1000)
        yield world
        for c in EXTRA:
            world.run(db[c].delete_many({}))


def uid(w, name):
    return str(w.run(db.users.find_one({"email": {"$regex": f"^{name}.owner"}}))["_id"])


# ───────────── branches ─────────────
def test_new_records_get_a_branch(w):
    assert [(b["short"]) for b in w.run(locations.all_branches(db))] == ["Karur", "Erode", "Salem"] and [x["short"] for x in w.get("/locations")] == ["Karur", "Erode", "Salem"]
    seller, boss = w.person("seller", "manager", w.salem), w.admin
    assert w.get("/auth/me")["branch_id"] == w.erode and w.get("/auth/me", by=seller)["branch_id"] == w.salem          # an admin with no branch: the head office
    a, b = w.sale([w.line(w.panel, 1, 1500)])["id"], w.sale([w.line(w.panel, 2, 1500)], by=seller)["id"]
    assert w.one("sales", a)["location_id"] == w.erode and w.one("sales", b)["location_id"] == w.salem and boss
    e = lambda want=200, **x: w.post("/accounts", {"entry_type": "operational_expense", "entry_date": T.isoformat(), "amount": 100, "paid_by": "cash", "anyway": True, **x}, want=want)  # noqa: E731
    one = w.one("account_entries", e(description="Petrol")["id"])
    shared = w.one("account_entries", e(description="Software", location_id="all", amount=400)["id"])
    salem = e(description="Rent Salem", location_id=w.salem, amount=250)["id"]
    e(400, description="x", location_id="6a908f584664c558319dc6ff")
    assert one["location_id"] == w.erode and shared["location_id"] is None and w.one("account_entries", salem)["location_id"] == w.salem
    w.put(f"/accounts/{salem}", {"location_id": w.karur}); w.put(f"/accounts/{salem}", {"amount": 260})
    assert w.one("account_entries", salem)["location_id"] == w.karur
    w.put(f"/accounts/{salem}", {"location_id": w.salem, "amount": 250})


def test_the_branch_in_an_address(w):
    bs = w.run(locations.all_branches(db))
    assert locations.branch_at(bs, "12 Main Road, Salem") == w.salem and locations.branch_at(bs, "ERODE") == w.erode and locations.branch_at(bs, "Karur road, Erode") is None and locations.branch_at(bs, "", None) is None
    base = {"customer": {"name": "Mani", "phone": "9000000001", "address": "x"}, "location": {"district": "Karur", "address": "x"}, "electrical": {"sanction_load_kw": 1, "connected_load_kw": 1, "monthly_consumption_units": 1, "eb_tariff": 1}, "solar_system": {"system_type": "on-grid", "battery_required": False},
            "mounting": {"roof_type": "RCC", "tilt_angle": 1, "structure_type": "x"}, "additional": {"cable_length_meters": 0, "inverter_to_panel_distance": 0, "installation_complexity": "simple"}}
    p = w.post("/projects", base)
    pid = p.get("id") or p["project"]["id"]
    assert w.one("projects", pid)["location_id"] == w.karur
    mine = w.post("/projects", base, by=w.people["seller"])          # somebody of Salem only: it stays theirs
    assert w.one("projects", mine.get("id") or mine["project"]["id"])["location_id"] == w.salem
    w.put(f"/projects/{pid}", {"location_id": w.erode})
    assert w.one("projects", pid)["location_id"] == w.erode
    w.put(f"/projects/{pid}", {"location_id": w.karur}, by=w.person("clerk"), want=403)
    w.run(db.projects.delete_many({}))


def test_branch_profit(w):
    old = w.add("sales", grand_total=1180, taxable_value=1000, gst_total=180, sale_date=T.isoformat(), status="confirmed", customer={"name": "Old", "address": "Gandhi Road, Salem"}, lines=[], amount_paid=0, balance_due=0)
    pid = w.project(customer={"name": "Site"}, approved_at=f"{T.isoformat()}T05:00:00+00:00", location_id=w.salem, created_by=uid(w, "seller"), created_by_name="Seller owner",
                    cost_estimation={"gross_total": 59000, "payable_total": 59000, "total_gst": 9000, "taxable_total": 50000, "total_cost": 59000, "system_cost": 0, "manual_costs": [],
                                     "items_breakdown": [{"line_id": "l1", "name": "Mounting structure", "category": "mounting_structures", "quantity": 1, "unit_price": 30000, "amount": 30000, "margin_amount": 20000, "margin_percentage": 66.67, "gst_amount": 9000}]})
    w.post("/accounts", {"entry_type": "operational_expense", "entry_date": T.isoformat(), "amount": 700, "description": "Lorry", "paid_by": "cash", "project_id": pid, "cost_type": "transport"})
    staff = uid(w, "clerk")
    w.run(db.users.update_one({"_id": ObjectId(staff)}, {"$set": {"location_ids": [w.karur]}}))
    w.add("payroll_runs", month=T.isoformat()[:7], status="paid", paid_on=T.isoformat(), paid_mode="bank", totals={"net": 3000}, lines=[{"user_id": staff, "net": 1000, "pay_mode": "bank"}, {"user_id": uid(w, "seller"), "net": 2000, "pay_mode": "bank"}])
    d = w.get("/branch-profit?period=this_month")
    b = {x["name"]: x for x in d["branches"]}
    assert (b["Erode"]["net"], b["Erode"]["gross"], b["Erode"]["costs"], b["Erode"]["result"]) == (1500, 500, 100, 400)
    assert b["Karur"]["costs"] == 1000 and b["Karur"]["result"] == -1000 and b["Karur"]["count"] == 0          # the salary of who works there
    salem = b["Salem"]
    assert salem["projects"] == 1 and salem["costs"] == 2250 and {k["key"]: k["value"] for k in salem["kinds"]} == {"salary": 2000, "operational_expense": 250}          # the lorry is in the project's own cost
    real = w.get(f"/projects/{pid}/actual-cost")["profit"]
    assert real == 50000 - 700 - 30000 and abs(salem["gross"] - (1000 + real)) < 0.01 and d["none"]["costs"] == 400 and d["none"]["count"] == 1 and d["none"]["unknown"] == 1000
    assert round(sum(x["share"] for x in d["branches"]), 0) == 400 and abs(d["total"]["result"] - sum(x["result"] for x in [*d["branches"], d["none"]])) < 0.01
    spent = sum(r["amount"] for r in w.get(f"/accounts/money-out?date_from={ago(0)}&date_to={ago(0)}")["rows"] if r["cost"])
    assert spent == d["total"]["costs"] + 700
    assert [x["name"] for x in w.get("/branch-profit?period=this_month", by=w.people["seller"])["branches"]] == ["Salem"]
    r = w.get("/reports/branch_profit")
    assert {x["branch"] for x in r["rows"]} == {"Erode", "Salem", "Karur", "No branch"} and r["summary"]["without_a_branch_value"] == 1180
    assert [x["branch"] for x in w.get(f"/reports/branch_profit?location_id={w.karur}")["rows"]] == ["Karur"]
    lost = w.project(customer={"name": "Far"}, approved_at=f"{T.isoformat()}T05:00:00+00:00", location={"address": "Salem", "district": "Karur"})
    contract = w.add("amc_contracts", customer_name="Hotel", annual_value=5000, start_date=ago(3), district="Salem", status="active")
    rows = next(c for c in w.get("/data-check")["checks"] if c["key"] == "no_branch")["rows"]
    assert {r["id"]: r["options"][0]["label"] for r in rows if r["id"][:3] in ("pro", "amc")} == {f"projects:{lost}": "Karur", f"amc_contracts:{contract}": "Salem"}          # the district says more than the address
    w.run(db.projects.delete_one({"_id": ObjectId(lost)})); w.run(db.amc_contracts.delete_many({}))
    assert [x["id"] for x in rows if x["id"].startswith("sales")] == [f"sales:{old}"] and next(x for x in rows if x["id"] == f"sales:{old}")["options"][0]["label"] == "Salem"
    w.post("/data-check/no_branch/fix", {"ids": [f"sales:{old}"]})
    assert w.one("sales", old)["location_id"] == w.salem and w.get("/branch-profit?period=this_month")["none"]["count"] == 0
    w.pid = pid


# ───────────── people ─────────────
def test_what_each_person_did(w):
    seller, clerk = uid(w, "seller"), uid(w, "clerk")
    crew = w.add("internal_teams", name="Crew", member_user_ids=[clerk], status="active")
    w.run(db.projects.update_one({"_id": ObjectId(w.pid)}, {"$set": {"status": "completed", "completed_at": f"{T.isoformat()}T06:00:00+00:00", "commissioning_date": T.isoformat(), "team_ids": [crew], "created_at": f"{ago(40)}T05:00:00+00:00"}}))
    lead = w.post("/crm/leads", {"phone": "9000000002", "name": "Asks"}, by=w.people["seller"])["lead"]["id"]
    w.post(f"/crm/leads/{lead}/activity", {"type": "call", "outcome": "answered", "follow_up_on": T.isoformat()}, by=w.people["seller"])
    w.post(f"/crm/leads/{lead}/activity", {"type": "visit", "follow_up_on": T.isoformat()}, by=w.people["seller"])
    w.add("daily_reports", user_id=clerk, date=T.isoformat(), status="submitted", site_work=[])
    w.post("/employee-scores", {"user_id": clerk, "period": T.isoformat()[:7], "score": 4})
    d = w.get("/performance?period=this_month")
    p = {x["id"]: x for x in d["rows"]}
    s, c = p[seller], p[clerk]
    assert s["sales"] == 2 and s["installs"] == 1 and s["installs_sold"] == 1 and (s["calls"], s["lead_visits"], s["visits"], s["leads"]) == (1, 1, 1, 1)
    assert c["installs"] == 1 and c["installs_sold"] == 0 and c["reports"] == 1 and c["mark"]["score"] == 4 and d["total"]["installs"] == 1          # one installation, two people
    assert "user" not in s and "list" not in s and d["rows"][0]["id"] == seller
    w.run(db.website_leads.update_many({}, {"$set": {"location_id": None}}))          # a lead without a branch: the calls count where the person works
    at = lambda b: {x["id"]: x["calls"] + x["visits"] for x in w.get(f"/performance?period=this_month&location_id={b}")["rows"]}  # noqa: E731
    assert at(w.salem)[seller] == 2 and seller not in at(w.karur) and clerk in at(w.karur)
    one = w.get(f"/performance/{seller}?period=this_month")
    assert {x["kind"] for x in one["list"]} == {"sale", "install", "call", "visit"} and one["months"][-1]["installs"] == 1 and one["months"][-1]["sales_value"] == s["sales_value"]
    assert w.get(f"/performance/{clerk}", by=w.people["clerk"])["installs"] == 1 and w.get(f"/performance/{seller}", by=w.people["clerk"], want=403) and w.get("/performance", by=w.people["clerk"], want=403)
    row = lambda q="": next(x for x in w.get(f"/reports/team_performance{q}")["rows"] if x["staff"].startswith("Seller"))  # noqa: E731
    assert row(f"?date_from={ago(5)}&date_to={ago(0)}")["visits"] == 1 and row()["visits"] == 2          # with the site visit 40 days ago
    assert w.get("/reports/employee_performance")["summary"]["scored_staff_count"] == 1


# ───────────── the day ─────────────
def test_the_summary_of_the_day(w):
    d = w.get("/daily-summary")
    spent = sum(r["amount"] for r in w.get(f"/accounts/money-out?date_from={ago(0)}&date_to={ago(0)}")["rows"] if r["cost"])
    total = w.get("/branch-profit?period=custom", start=ago(0), end=ago(0))["total"]
    assert d["today"] and d["spent"]["value"] == spent and d["profit"]["value"] == total["result"] and d["profit"]["for_sites"] == 700 and d["revenue"]["value"] == total["sales"] and d["work"]["finished"] == 1 and d["work"]["calls"] == 2
    assert d["stand"]["looks"] and all(x["link"].startswith("/dashboard/") for x in d["stand"]["looks"]) and "Profit of the day" in d["text"] and "To look at:" in d["text"] and len(d["days"]) == 14 and d["days"][-1]["spent"] == spent
    y = w.get(f"/daily-summary?date={ago(1)}")
    assert not y["today"] and y["stand"] is None and y["revenue"]["value"] == 0
    w.get(f"/daily-summary?date={(T + timedelta(days=1)).isoformat()}", want=400)
    w.get("/daily-summary", by=w.people["seller"], want=403)          # a manager of one branch


def test_it_is_kept_every_evening(w):
    from core import get_permissions
    assert w.run(daily_summary.hour(db)) == "20:30"
    s = w.put("/daily-summary/settings", {"hour": "21:15", "phones": ["94430 00000", "9443000000"]})
    assert s == {"on": True, "hour": "21:15", "phones": ["919443000000"]}
    assert "figures of the day" in agent_rules.confirm_reason("/api/daily-summary/settings", "PUT", {"phones": []})          # an AI connection needs a person's yes
    w.put("/daily-summary/settings", {"hour": "7:00"}, want=400); w.put("/daily-summary/settings", {"phones": ["12"]}, want=400)
    w.run(daily_summary.run(db, get_permissions))
    kept, note = w.run(db.daily_summaries.find_one({"_id": T.isoformat()})), w.run(db.notifications.find_one({"kind": "daily_summary"}))
    assert kept["flows"]["revenue"]["value"] > 0 and kept["stand"]["looks"] and note["title"].startswith("Today: sales") and w.run(db.notifications.count_documents({"kind": "daily_summary", "user_id": uid(w, "seller")})) == 0
    w.run(db.daily_summaries.update_one({"_id": T.isoformat()}, {"$set": {"_x": 1}}))
    w.run(db.daily_summaries.insert_one({**{k: v for k, v in kept.items() if k != "_id"}, "_id": ago(1)}))
    again = w.post(f"/daily-summary/{ago(1)}/again")
    assert again["revenue"]["value"] == 0 and again["stand"]["cash"] == kept["stand"]["cash"]          # the money of that day is worked out again; how things stood is as it was noted
    w.put("/daily-summary/settings", {"on": False})
    assert w.run(daily_summary.hour(db)) is None and w.run(daily_jobs.run_timed(db, [("day", lambda: daily_summary.hour(db), None)])) == []
