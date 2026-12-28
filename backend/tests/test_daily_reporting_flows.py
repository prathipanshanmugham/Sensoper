"""Daily reports and site diaries: who owes one, who may read them, and two people writing one diary."""
from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId
from inproc import World, db

TODAY = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
SUNDAY = TODAY - timedelta(days=(TODAY.weekday() + 1) % 7 or 7)


@pytest.fixture(scope="module")
def w():
    with World("daily") as world:
        def clean():
            world.empty()
            for c in ("daily_reports", "daily_updates", "site_diaries", "hr_covers", "hr_roster", "calendar_events"):
                world.run(db[c].delete_many({}))
        clean()
        world.north, world.south = (world.post("/locations", {"name": f"{n} daily", "type": "branch"})["id"] for n in ("North", "South"))
        world.person("mary", "manager", world.north)
        world.person("nithin", "staff", world.north)
        world.person("suresh", "staff", world.south)
        yield world
        clean()


def uid(w, name):
    return str(w.run(db.users.find_one({"email": f"{name}.{w.tag}@example.com"}))["_id"])


def test_nobody_owes_a_report_on_a_day_off(w):
    t = w.get("/daily-reports/team", date=SUNDAY.isoformat())
    mine = [r for r in t["rows"] if w.tag in (r["name"] or "")]
    assert all(r["day_off"] == "off" and r["required"] for r in mine) and t["counts"]["missing"] == 0
    sat = SUNDAY - timedelta(days=1)
    w.add("hr_covers", absent_user_id=uid(w, "nithin"), reason="leave", start_date=sat.isoformat(), end_date=sat.isoformat(), status="planned")
    rows = {r["user_id"]: r for r in w.get("/daily-reports/team", date=sat.isoformat())["rows"]}
    assert rows[uid(w, "nithin")]["day_off"] == "leave" and rows[uid(w, "suresh")]["day_off"] is None


def test_tomorrow_cannot_be_reported(w):
    w.put(f"/daily-reports/me?date={(TODAY + timedelta(days=1)).isoformat()}", {"highlights": "x"}, by=w.people["nithin"], want=400)


def test_a_manager_reads_their_own_branch(w):
    a = w.put(f"/daily-reports/me?date={TODAY.isoformat()}", {"highlights": "North work", "submit": True}, by=w.people["nithin"])
    b = w.put(f"/daily-reports/me?date={TODAY.isoformat()}", {"highlights": "South work", "submit": True}, by=w.people["suresh"])
    seen = {r["id"] for r in w.get("/daily-reports", by=w.people["mary"])["reports"]}
    assert a["id"] in seen and b["id"] not in seen
    w.get(f"/daily-reports/{b['id']}", by=w.people["mary"], want=404)
    w.put(f"/daily-reports/{b['id']}/review", {"comment": "ok"}, by=w.people["mary"], want=404)
    w.put(f"/daily-reports/{a['id']}/review", {"comment": "ok"}, by=w.people["mary"])
    again = w.put(f"/daily-reports/me?date={TODAY.isoformat()}", {"highlights": "North work, changed", "submit": True}, by=w.people["nithin"])
    assert again["reviewed_at"] is None and again["changed_after_review"]


def test_two_people_writing_one_diary(w):
    p = w.project(100000, 5000, location_id=w.north)
    d = TODAY.isoformat()
    a = w.put(f"/site-diaries/{p}/{d}", {"work_done": "Structure up", "seen_at": ""}, by=w.people["nithin"])
    e = w.put(f"/site-diaries/{p}/{d}", {"work_done": "Panels up", "seen_at": ""}, by=w.people["mary"], want=409)          # opened before Nithin saved
    assert "Nithin" in e["detail"]
    r = w.put(f"/site-diaries/{p}/{d}", {"work_done": "Structure up. Panels up", "seen_at": a["updated_at"]}, by=w.people["mary"])
    assert len(r["authors"]) == 2
    south = w.project(100000, 5000, location_id=w.south)
    w.put(f"/site-diaries/{south}/{d}", {"work_done": "South"})
    assert {x["project_id"] for x in w.get("/site-diaries", by=w.people["mary"])["diaries"]} == {p}
