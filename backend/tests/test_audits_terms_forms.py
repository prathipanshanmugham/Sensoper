"""Weekly audits, terms on papers, the form's steps, the activity log and the jobs of the day."""
from datetime import datetime, timedelta, timezone

import pytest
from inproc import PW, World, db

import activity
import daily_jobs
from routes import form_tabs

TODAY = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


@pytest.fixture(scope="module")
def w():
    with World("papers") as world:
        def clean():
            world.empty()
            for c in ("audits", "terms_conditions", "form_tabs", "daily_jobs", "calendar_events", "notifications", "log_archives"):
                world.run(db[c].delete_many({}))
        clean()
        world.person("mary", "manager")
        world.person("nithin", "staff")
        yield world
        clean()


def uid(w, name):
    return str(w.run(db.users.find_one({"email": f"{name}.{w.tag}@example.com"}))["_id"])


# ── weekly audits ──
def test_looking_at_the_page_starts_no_audit(w):
    assert w.get("/audits") == [] and w.run(db.audits.count_documents({})) == 0


def test_a_point_starts_the_week_and_tells_its_owner(w):
    a = w.post("/audits/points", {"description": "Harness missing on site", "severity": "high", "owner_id": uid(w, "nithin"), "fix_deadline": (TODAY + timedelta(days=3)).isoformat()}, by=w.people["mary"])
    assert a["this_week"] and a["open"] == 1 and not a["done"] and a["issues"][0]["owner_name"].startswith("Nithin")
    notes = w.run(db.notifications.find({"kind": "audit_point", "user_id": uid(w, "nithin")}).to_list(10))
    assert {n["tag"] for n in notes} == {"given", "due"}
    w.post("/audits/points", {"description": "   ", "severity": "high"}, want=400)
    w.post("/audits/points", {"description": "x", "severity": "very"}, want=400)
    w.post("/audits/this-week/nothing-wrong", {}, want=400)


def test_an_audit_is_done_when_its_points_are_fixed(w):
    a = w.get("/audits")[0]
    r = w.put(f"/audits/{a['id']}/issue/0/status", {"status": "resolved"})
    assert r["done"] and w.get("/audits")[0]["done"] and [x["id"] for x in w.get("/audits", status="completed")] == [a["id"]]
    assert w.run(db.notifications.count_documents({"kind": "audit_point", "status": "pending"})) == 0          # nobody is reminded of what is fixed
    rep = w.get("/reports/audit", start=(TODAY - timedelta(days=5)).isoformat(), end=TODAY.isoformat())
    assert "Done" in str(rep)
    assert not w.put(f"/audits/{a['id']}/issue/0/status", {"status": "open"})["done"]
    w.put(f"/audits/{a['id']}", {"status": "completed"}, want=400)


def test_a_week_with_nothing_wrong(w):
    w.run(db.audits.delete_many({}))
    a = w.post("/audits/this-week/nothing-wrong", {}, by=w.people["mary"])
    assert a["done"] and a["issues"] == []


# ── terms ──
def test_a_bill_never_carries_the_quotation_s_standard_terms(w):
    """“This quotation is valid for 30 days” and “50% advance” stood on every GST invoice."""
    assert "This quotation" in w.get("/terms/active")["content"] and w.get("/terms/active", category="invoice")["content"] == ""


def test_the_first_terms_are_in_use_and_old_ones_without_a_kind_count(w):
    w.add("terms_conditions", title="Old ones", content="<li>Old</li>", version=1, language="en", is_active=True, created_at="2026-01-01")
    assert w.get("/terms/active", category="quotation")["title"] == "Old ones"          # they were never found: a standard text was printed
    a = w.post("/terms", {"title": "Invoice terms", "content": "<ol><li>Pay in 7 days</li></ol>", "category": "invoice"})
    assert a["version"] == 1 and w.get("/terms/active", category="invoice")["title"] == "Invoice terms"
    b = w.post("/terms", {"title": "New ones", "content": "<ol><li>New</li></ol>", "category": "quotation"})
    assert b["version"] == 2 and w.get("/terms/active")["title"] == "Old ones"


def test_a_quotation_keeps_the_terms_it_was_given_with(w):
    old = w.get("/terms/active")["id"]
    p = w.project(200000, 5000, status="draft", customer={"name": "Someone", "phone": "9000000001"})
    w.post(f"/projects/{p}/submit", {})
    assert w.one("projects", p)["terms_id"] == old
    r = w.put(f"/terms/{old}", {"content": "<ol><li>Changed</li></ol>"})
    assert r["id"] != old and r["version"] == 3
    assert "Old" in w.get(f"/terms/{old}")["content"] and "Changed" in w.get("/terms/active")["content"]
    assert w.one("projects", p)["terms_id"] == old
    w.delete(f"/terms/{old}", want=409)          # still on a customer's quotation
    w.delete(f"/terms/{r['id']}", want=409)      # in use


# ── the form's steps ──
def test_renaming_a_step_keeps_its_answers(w):
    s = w.post("/form-tabs", {"name": "Bank loan", "fields": [{"name": "", "label": "Which bank?", "type": "text"}, {"name": "", "label": "Which bank?", "type": "select", "options": ["SBI", "HDFC"]}]})
    step = [t for t in w.get("/form-tabs") if t["id"] == s["id"]][0]
    assert step["slug"] == "bank_loan" and [f["name"] for f in step["fields"]] == ["which_bank", "which_bank_2"]
    fields = [{**step["fields"][0], "label": "Name of the bank"}, step["fields"][1]]
    w.put(f"/form-tabs/{s['id']}", {"name": "Loan from a bank", "fields": fields})
    step = [t for t in w.get("/form-tabs") if t["id"] == s["id"]][0]
    assert (step["name"], step["slug"], step["fields"][0]["name"]) == ("Loan from a bank", "bank_loan", "which_bank")
    w.project(100000, 5000, custom_fields={"bank_loan": {"which_bank": "SBI"}})
    e = w.delete(f"/form-tabs/{s['id']}", want=409)
    assert "1 project has answers" in e["detail"]
    w.put(f"/form-tabs/{s['id']}", {"active": False})
    assert s["id"] not in [t["id"] for t in w.get("/form-tabs", by=w.people["nithin"])]
    assert s["id"] in [t["id"] for t in w.get("/form-tabs", by=w.people["nithin"], all="true")]          # its answers can still be read


def test_steps_are_checked(w):
    w.post("/form-tabs", {"name": "!!", "fields": [{"name": "", "label": "x", "type": "text"}]}, want=400)
    w.post("/form-tabs", {"name": "Proposed solution", "fields": [{"name": "", "label": "x", "type": "text"}]}, want=400)
    w.post("/form-tabs", {"name": "Pick", "fields": [{"name": "", "label": "x", "type": "select", "options": ["only one"]}]}, want=400)
    w.post("/form-tabs", {"name": "Nobody", "fields": [{"name": "", "label": "x", "type": "text"}], "roles_visible": []}, want=400)


def test_the_forms_own_steps_stay_in_order():
    tabs = [{"_id": n, "slug": s, "order": n} for n, s in enumerate(["site_docs", "b", "materials", "a", "customer", "location", "site_electrical"])]
    assert [t["slug"] for t in form_tabs.in_order(tabs, ["3", "1"])] == ["customer", "location", "site_electrical", "materials", "a", "b", "site_docs"]


# ── the activity log ──
def test_the_log_says_what_changed(w):
    w.run(db.audit_logs.delete_many({}))
    w.item("Panel 540 W", 5, 9000, 5)
    p = w.project(100000, 5000, status="draft", customer={"name": "Someone Else", "phone": "9000000002"})
    w.post(f"/projects/{p}/submit", {})
    rows = w.get("/audit-logs")
    line = next(r for r in rows if r["entity_type"].startswith("project"))
    assert line["area"] == "projects" and line["thing"] == "Project" and line["did"]
    assert w.get("/audit-logs", area="people", start=TODAY.isoformat()) == []
    assert w.get("/audit-logs", end=(TODAY - timedelta(days=1)).isoformat()) == []
    w.get(f"/audit-logs/entry/{line['id']}")
    w.get("/audit-logs", by=w.people["nithin"], want=403)
    w.get("/audit-logs", by=w.people["mary"], want=403)
    given = w.get("/permissions/manager").get("permissions", {})
    w.put("/permissions/manager", {"permissions": {**given, "module_audit_logs": {"view": True, "export": True}}})
    w.add("audit_logs", timestamp=datetime.now(timezone.utc).isoformat(), user_id="x", user_name="Boss", action_type="salary_set", entity_type="user", entity_id="1")
    rows = w.get("/audit-logs", by=w.people["mary"])
    assert rows and all(r["area"] == "projects" for r in rows)          # pay and logins are for admins
    w.put("/permissions/manager", {"permissions": given})


def test_no_password_is_shown_in_the_log():
    log = {"_id": "1", "entity_type": "user", "action_type": "update", "old_data": '{"name": "A", "password_hash": "xyz", "pay": 10}', "new_data": '{"name": "B", "api_key": "k", "pay": 12, "same": 1}'}
    assert activity.changes(log) == [{"field": "Name", "before": "A", "after": "B"}, {"field": "Pay", "before": "10", "after": "12"}, {"field": "Same", "before": None, "after": "1"}]


# ── the jobs of the day ──
def test_a_day_runs_once_and_one_failure_stops_nothing(w):
    ran = []

    async def good():
        ran.append("good")

    async def bad():
        raise RuntimeError("no")
    assert w.run(daily_jobs.run_today(db, [("bad", bad), ("good", good)])) is True
    assert w.run(daily_jobs.run_today(db, [("good", good)])) is False and ran == ["good"]
    assert "failed" in w.run(db.daily_jobs.find_one({}))["jobs"]["bad"]


def test_a_weekly_meeting_keeps_reminding(w):
    e = w.post("/calendar/events", {"title": "Monday meeting", "date": TODAY.isoformat(), "repeat": "weekly"})
    q = {"source_type": "event", "source_id": e["event_id"], "user_id": uid(w, "mary")}
    assert w.run(db.notifications.count_documents(q)) == 3
    w.run(db.notifications.delete_many({**q, "tag": TODAY.isoformat()}))          # that day went by
    from core import features
    w.run(features.calendar.remind_repeating())
    w.run(features.calendar.remind_repeating())
    assert w.run(db.notifications.count_documents(q)) == 3


def test_a_company_holiday_is_not_for_everyone_to_set(w):
    h = {"title": "Pongal", "type": "holiday", "date": (TODAY + timedelta(days=20)).isoformat()}
    w.put("/permissions/staff", {"permissions": {**w.get("/permissions/staff").get("permissions", {}), "module_calendar": {"view": True, "create": True, "edit": False, "delete": False}}})
    w.post("/calendar/events", h, by=w.people["nithin"], want=403)
    w.post("/calendar/events", {**h, "audience": "people", "attendee_ids": [uid(w, "nithin")]}, by=w.people["nithin"])
    e = w.post("/calendar/events", h)
    w.delete(f"/calendar/events/{e['event_id']}", by=w.people["nithin"], want=403)


# ── files of the log ──
def test_a_quarter_filed_too_early_is_filed_again(w):
    from core import features
    lab = features.log_archive
    label = "2025-Q1"
    w.run(db.audit_logs.insert_one({"timestamp": "2025-02-01T00:00:00+00:00", "user_name": "A", "action_type": "delete", "entity_type": "project", "entity_id": "1", "old_data": '{"name": "Kept"}', "new_data": None, "details": "why"}))
    first = w.post("/audit-logs/archives/run?quarter=" + label, {})
    if first["status"] != "archived":
        pytest.skip("no file storage in this environment")
    w.run(db.audit_logs.insert_one({"timestamp": "2025-03-01T00:00:00+00:00", "user_name": "B", "action_type": "update", "entity_type": "project", "entity_id": "1"}))
    w.post(f"/audit-logs/archives/{label}/purge", {}, want=409)
    assert w.post("/audit-logs/archives/run?quarter=" + label, {})["row_count"] == 2
    assert w.post(f"/audit-logs/archives/{label}/purge", {})["purged_rows"] == 2
    w.post("/audit-logs/archives/run?quarter=" + label, {}, want=409)
    assert lab is not None


# ── leads and what becomes of them ──
def lead(w, **extra):
    r = w.post("/crm/leads", {"name": "Lead person", "phone": extra.pop("phone", "9000000011"), "value": 100, "allow_duplicate": True, **extra})
    return r["lead"]["id"]


def test_a_lead_follows_its_project(w):
    lid = lead(w)
    p = w.project(300000, 5000, status="draft", customer={"name": "Lead person", "phone": "9000000011"})
    assert w.put(f"/crm/leads/{lid}", {"project_id": p})["status"] == "site_visit"
    w.post(f"/projects/{p}/submit", {})
    assert w.get(f"/crm/leads/{lid}")["status"] == "quoted"
    w.post(f"/projects/{p}/approve", {})
    won = w.get(f"/crm/leads/{lid}")
    assert won["status"] == "won" and won["closed_at"] and won["value"] > 100000          # what it was sold for
    from bson import ObjectId
    import project_status
    w.run(project_status.move(db, {"id": "x", "name": "Boss", "role": "admin"}, w.run(db.projects.find_one({"_id": ObjectId(p)})), "draft"))
    assert w.get(f"/crm/leads/{lid}")["status"] == "quoted"


def test_leads_of_someone_who_left_need_a_new_owner(w):
    c = w.person("leaver", "manager")
    lid = lead(w, phone="9000000012", assigned_to=uid(w, "leaver"), follow_up_on=(TODAY + timedelta(days=2)).isoformat())
    assert c is not None and w.get(f"/crm/leads/{lid}")["assigned_to"]
    w.put(f"/users/{uid(w, 'leaver')}", {"active": False})
    l = w.get(f"/crm/leads/{lid}")
    assert l["assigned_to"] is None and l["needs_attention"]
    assert w.run(db.notifications.count_documents({"kind": "leads_without_owner"})) >= 1


def test_an_old_overdue_lead_is_still_first(w):
    w.run(db.website_leads.delete_many({}))
    old = lead(w, phone="9000000013")
    from bson import ObjectId
    w.run(db.website_leads.update_one({"_id": ObjectId(old)}, {"$set": {"follow_up_on": (TODAY - timedelta(days=9)).isoformat(), "updated_at": "2026-01-01T00:00:00+00:00"}}))
    for n in range(4):
        lead(w, phone=f"90000001{n:02d}")
    r = w.get("/crm/leads", limit=2)
    assert r["items"][0]["id"] == old and len(r["items"]) == 2 and r["more"] == 3


def test_a_line_without_a_cost_is_no_profit(w):
    it = w.item("Inverter", 5, 1000, 18, margin_pct=20)
    q = w.post("/material-quotes", {"customer": {"name": "Quote person", "phone": "9000000014"}, "lines": [
        {"inventory_item_id": it, "name": "Inverter", "quantity": 1, "unit_price": 1200, "gst_percentage": 18}, {"name": "Typed by hand", "quantity": 1, "unit_price": 5000, "gst_percentage": 18}]})
    assert q["margin_amount"] == 200 and q["margin_pct"] == pytest.approx(16.67, abs=0.01) and q["cost_unknown_lines"] == ["Typed by hand"]


# ── sessions ──
def test_a_new_password_ends_the_other_sessions(w):
    w.run(db.login_attempts.delete_many({}))
    here = w.person("sessions", "staff")
    there = w.run(w.login(f"sessions.{w.tag}@example.com", PW))
    w.get("/auth/me", by=here)
    w.get("/auth/me", by=there)
    w.post("/auth/change-password", {"current_password": "not it", "new_password": "another-one-9"}, by=here, want=400)
    w.post("/auth/change-password", {"current_password": PW, "new_password": "another-one-9"}, by=here)
    w.get("/auth/me", by=here)                      # the screen it was changed on stays signed in
    w.get("/auth/me", by=there, want=401)           # the other phone doesn't
    w.post("/auth/refresh", {}, by=there, want=401)
    w.put(f"/users/{uid(w, 'sessions')}", {"password": "set-by-the-admin-1"})
    w.get("/auth/me", by=here, want=401)


def test_a_stranger_cannot_lock_somebody_out(w):
    """Behind our web server everybody seems to come from one address, so five wrong passwords by anybody shut the owner out for a quarter of an hour."""
    w.run(db.login_attempts.delete_many({}))
    w.person("lockme", "staff")

    def sign_in(password, place):
        c = w.admin.__class__(transport=w.admin._transport, base_url=str(w.admin.base_url), headers={"x-forwarded-for": f"9.9.9.9, {place}"})
        return w.run(c.post("/api/auth/login", json={"email": f"lockme.{w.tag}@example.com", "password": password})).status_code
    assert [sign_in("wrong", "5.5.5.5") for _ in range(6)] == [401] * 5 + [429]
    assert sign_in(PW, "5.5.5.5") == 429 and sign_in(PW, "6.6.6.6") == 200
    w.run(db.login_attempts.update_many({}, {"$set": {"locked_until": "2026-01-01T00:00:00+00:00"}}))          # a quarter of an hour later
    assert sign_in("wrong", "5.5.5.5") == 401 and sign_in(PW, "5.5.5.5") == 200


def test_a_status_sent_with_the_quotation_is_refused_not_ignored(w):
    p = w.project(100000, 5000, status="submitted")
    w.put(f"/projects/{p}", {"status": "approved"}, want=400)
    w.put(f"/projects/{p}", {"status": "submitted", "notes": "same status, a new note"})
