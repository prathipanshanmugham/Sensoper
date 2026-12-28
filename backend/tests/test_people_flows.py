"""Leave, exits, hiring, the roster, and staff logins."""
from datetime import date, datetime, timedelta, timezone

import pytest
from bson import ObjectId
from inproc import World, db

TODAY = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
D = lambda n: (TODAY + timedelta(days=n)).isoformat()  # noqa: E731


@pytest.fixture(scope="module")
def w():
    with World("people") as world:
        def clean():
            world.empty()
            for c in ("hr_covers", "hr_exits", "hr_candidates", "hr_openings", "hr_shifts", "hr_roster", "calendar_events", "attendance", "notifications", "employee_scores"):
                world.run(db[c].delete_many({}))
        clean()
        world.person("hema", "manager")
        world.person("sam")
        yield world
        clean()


def uid(w, name):
    return str(w.run(db.users.find_one({"email": f"{name}.{w.tag}@example.com"}))["_id"])


def bell(w, who):
    return [n["title"] for n in w.run(db.notifications.find({"user_id": uid(w, who)}).to_list(None))]


def test_leave_is_asked_for_and_decided_in_approvals(w):
    sam, hema = w.people["sam"], w.people["hema"]
    c = w.post("/hr/leave", {"start_date": D(5), "end_date": D(6), "reason": "leave", "notes": "A wedding"}, by=sam)
    assert c["status"] == "asked" and any("asks for leave" in t for t in bell(w, "hema"))
    w.post("/hr/leave", {"start_date": D(6), "end_date": D(8)}, by=sam, want=400)                    # the same days again
    day = lambda: next(r for r in w.get("/attendance/team", date=D(5))["rows"] if r["id"] == uid(w, "sam"))["status"]  # noqa: E731
    assert day() != "leave"                                                                       # only asked for
    item = next(i for i in w.get("/approvals/inbox", by=hema)["items"] if i["source"] == "leave")
    assert item["title"] == f"Leave for Sam {w.tag}" and item["can_act"] and "2 days" in item["description"] and "A wedding" in item["description"]
    w.post(f"/approvals/inbox/leave/{c['id']}/approve", by=hema)
    w.post(f"/approvals/inbox/leave/{c['id']}/approve", by=hema, want=409)
    assert day() == "leave" and any("is agreed" in t for t in bell(w, "sam"))
    assert any(h["source"] == "leave" and h["status"] == "approved" for h in w.get("/approvals/inbox/history", by=hema))
    w.post(f"/hr/leave/{c['id']}/take-back", by=sam)                                              # plans changed, it hasn't started
    assert day() != "leave"


def test_a_refusal_needs_a_reason_and_nobody_decides_their_own(w):
    sam, hema = w.people["sam"], w.people["hema"]
    c = w.post("/hr/leave", {"start_date": D(12), "end_date": D(12)}, by=sam)
    w.post(f"/approvals/inbox/leave/{c['id']}/reject", {}, by=hema, want=400)
    w.post(f"/approvals/inbox/leave/{c['id']}/reject", {"reason": "Handover that day"}, by=hema)
    mine = w.get("/hr/covers", by=sam, mine="true")
    assert next(x for x in mine if x["id"] == c["id"])["refused_why"] == "Handover that day"
    own = w.post("/hr/leave", {"start_date": D(20), "end_date": D(20)}, by=hema)
    assert not next(i for i in w.get("/approvals/inbox", by=hema)["items"] if i["id"] == own["id"])["can_act"]
    w.post(f"/approvals/inbox/leave/{own['id']}/approve", by=hema, want=403)
    assert w.post("/hr/leave", {"start_date": D(3), "end_date": D(3)})["status"] == "planned"         # the owner needs nobody's yes


def test_leave_needs_no_cover_person(w):
    r = w.post("/hr/covers", {"absent_user_id": uid(w, "sam"), "start_date": D(30), "end_date": D(31), "reason": "sick"})
    assert r["cover_user_id"] is None and r["status"] == "planned"
    items = w.get("/calendar", start=D(29), end=D(32))
    text = str(items)
    assert "is away" in text and "None covers" not in text


def test_a_shift_does_not_run_on_sundays_and_holidays(w):
    w.person("ravi")
    s = w.post("/hr/shifts", {"name": "General", "start": "09:00", "end": "18:00"})
    w.put(f"/hr/people/{uid(w, 'ravi')}", {"default_shift_id": s["id"], "designation": "Technician"})
    w.put(f"/hr/people/{uid(w, 'ravi')}", {"department": "Projects"})                               # one thing changed, the rest stays
    u = w.run(db.users.find_one({"_id": ObjectId(uid(w, "ravi"))}))
    assert u["default_shift_id"] == s["id"] and u["designation"] == "Technician" and u["department"] == "Projects"
    monday = TODAY - timedelta(days=TODAY.weekday() + 7)                                            # last week
    w.post("/calendar/events", {"title": "Pooja", "type": "holiday", "date": (monday + timedelta(days=2)).isoformat()})
    cells = next(p for p in w.get("/hr/roster", week=monday.isoformat())["people"] if p["id"] == uid(w, "ravi"))["cells"]
    assert [c["missing"] for c in cells] == [True, True, False, True, True, True, False] and cells[6]["off"] and cells[2]["holiday"] == "Pooja"


def test_relieved_early_ends_today_and_coming_back_opens_the_login(w):
    w.person("mani")
    m = uid(w, "mani")
    e = w.post("/hr/exits", {"user_id": m, "type": "resignation", "notice_start": D(-2), "notice_days": 30})
    w.post(f"/hr/exits/{e['id']}/complete")
    u = w.one("users", m)
    assert u["active"] is False and u["left_on"] == TODAY.isoformat()                               # not the end of the notice
    assert w.one("hr_exits", e["id"])["planned_last_day"] == D(27)
    w.get("/attendance/me/today", by=w.people["mani"], want=401)
    w.run(db.users.update_one({"_id": ObjectId(m)}, {"$set": {"access_until": D(-1)}}))
    r = w.put(f"/users/{m}", {"active": True})
    assert r["active"] and r["left_on"] is None and r["access_until"] is None
    w.get("/attendance/me/today", by=w.people["mani"])                                              # the end date used to keep them out


def test_someone_is_hired_once(w):
    o = w.post("/hr/openings", {"title": "Electrician", "positions": 2})
    c = w.post("/hr/candidates", {"name": "Kumar", "phone": "9000000001", "opening_id": o["id"]})
    w.post(f"/hr/candidates/{c['id']}/hire", {"joining_date": D(1)})
    w.post(f"/hr/candidates/{c['id']}/hire", {"joining_date": D(1)}, want=400)
    assert w.one("hr_openings", o["id"])["filled"] == 1


def test_logins_with_history_are_switched_off_not_deleted(w):
    w.person("nila")
    n = uid(w, "nila")
    w.add("attendance", user_id=n, date=D(-1), check_in={"at": "2026-01-01T04:00:00+00:00"})
    assert "Switch the login off" in w.delete(f"/users/{n}", want=400)["detail"]
    assert w.put(f"/users/{n}", {"active": False})["active"] is False
    w.get("/attendance/me/today", by=w.people["nila"], want=401)
    fresh = w.post("/users", {"email": "typo.people@example.com", "name": "Typo", "password": "long-enough"})
    assert fresh["must_reset_password"]
    w.delete(f"/users/{fresh['id']}")
    w.post("/users", {"email": "short.people@example.com", "name": "X", "password": "short"}, want=400)


def test_there_is_always_an_admin(w):
    me = str(w.run(db.users.find_one({"role": "admin", "active": {"$ne": False}}))["_id"])
    others = w.run(db.users.count_documents({"role": "admin", "active": {"$ne": False}})) - 1
    assert others == 0
    w.put(f"/users/{me}", {"role": "staff"}, want=400)
    w.put(f"/users/{me}", {"active": False}, want=400)


def test_one_mark_a_month(w):
    s, month = uid(w, "sam"), TODAY.strftime("%Y-%m")
    w.post("/employee-scores", {"user_id": s, "period": month, "score": 2})
    w.post("/employee-scores", {"user_id": s, "period": month, "score": 4}, by=w.people["hema"])
    rows = w.get("/employee-scores", user_id=s)
    assert len(rows) == 1 and rows[0]["score"] == 4
    w.post("/employee-scores", {"user_id": s, "period": "2099-01", "score": 4}, want=400)
    w.post("/employee-scores", {"user_id": uid(w, "hema"), "period": month, "score": 5}, by=w.people["hema"], want=400)
