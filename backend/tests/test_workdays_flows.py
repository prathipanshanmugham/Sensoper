"""Working days: the attendance register and payroll use the same ones."""
import calendar
from datetime import date, datetime, timedelta, timezone

import pytest
from bson import ObjectId
from inproc import World, db

IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date()
LAST = TODAY.replace(day=1) - timedelta(days=1)          # last day of last month
MONTH = LAST.strftime("%Y-%m")
MONDAY = next(date(LAST.year, LAST.month, d) for d in range(8, 15) if date(LAST.year, LAST.month, d).weekday() == 0)


@pytest.fixture(scope="module")
def w():
    with World("workdays") as world:
        def clean():
            world.empty()
            for c in ("attendance", "calendar_events", "hr_covers", "hr_roster", "payroll_settings", "payroll_profiles"):
                world.run(db[c].delete_many({}))
        clean()
        came(world, "somebody-else", date(LAST.year, LAST.month, 1))          # the register starts with the first check-in ever
        yield world
        clean()


def uid(w, name):
    return str(w.run(db.users.find_one({"email": f"{name}.{w.tag}@example.com"}))["_id"])


def came(w, who, day, start="09:00", hours=9.0):
    t = datetime.combine(day, datetime.strptime(start, "%H:%M").time(), IST)
    return w.add("attendance", user_id=who, user_name="X", date=day.isoformat(), check_in={"at": t.astimezone(timezone.utc).isoformat()},
                 check_out={"at": (t + timedelta(hours=hours)).astimezone(timezone.utc).isoformat()} if hours else None, corrections=[])


def cells(w, who, month=MONTH):
    reg = w.get("/attendance/register", month=month)
    row = next(r for r in reg["rows"] if r["id"] == who)
    return row, dict(zip(reg["days"], row["cells"]))


def test_the_register_knows_holidays_leave_and_field_work(w):
    w.person("asha")
    a = uid(w, "asha")
    w.run(db.users.update_one({"_id": ObjectId(a)}, {"$set": {"created_at": "2024-01-01T00:00:00+00:00", "joining_date": "2024-01-01"}}))
    came(w, a, MONDAY)
    tue, wed, thu, fri = (MONDAY + timedelta(days=i) for i in (1, 2, 3, 4))
    w.post("/calendar/events", {"title": "Company day", "type": "holiday", "date": tue.isoformat()})
    w.add("hr_covers", absent_user_id=a, reason="leave", start_date=wed.isoformat(), end_date=wed.isoformat(), status="planned")
    w.add("hr_covers", absent_user_id=a, reason="field_work", start_date=thu.isoformat(), end_date=thu.isoformat(), status="planned")
    row, c = cells(w, a)
    assert (c[tue.isoformat()], c[wed.isoformat()], c[thu.isoformat()], c[fri.isoformat()]) == ("HO", "L", "D", "A")
    assert c[(MONDAY - timedelta(days=1)).isoformat()] == "W"                      # Sunday
    assert row["present"] == 2 and row["absent"] == sum(1 for x in row["cells"] if x == "A")     # one day in, one in the field


def test_the_weekly_day_off_is_the_one_set_in_payroll(w):
    a = uid(w, "asha")
    s = w.get("/payroll/settings")
    w.put("/payroll/settings", {**s, "weekly_off": [0]})
    _, c = cells(w, a)
    assert c[(MONDAY + timedelta(days=7)).isoformat()] == "W" and c[(MONDAY - timedelta(days=1)).isoformat()] == "A"      # Mondays off, Sundays worked
    w.put("/payroll/settings", {**s, "weekly_off": [6]})


def test_payroll_counts_the_same_days(w):
    a = uid(w, "asha")
    w.post(f"/payroll/people/{a}/salary", {"effective_from": "2024-01", "basic": 15000, "hra": 5000})
    s = w.get("/payroll/settings")
    w.put("/payroll/settings", {**s, "lop_from_attendance": True, "paid_leaves_per_month": 1})
    run = w.post("/payroll/runs", {"month": MONTH})
    line = next(x for x in run["lines"] if x["user_id"] == a)
    row, c = cells(w, a)
    days = calendar.monthrange(LAST.year, LAST.month)[1]
    assert line["attendance"]["working_days"] == days - sum(1 for x in c.values() if x in ("W", "HO"))
    assert line["attendance"]["present_days"] == row["present"] and line["attendance"]["absent_days"] == row["absent"] + 1     # the day of leave is a day away too
    assert line["lop_days"] == row["absent"]                                       # one of them is the paid leave


def test_days_still_to_come_are_not_absences(w):
    """A run made before the month ended counted every day left as an absence and cut the pay."""
    w.person("bala")
    b = uid(w, "bala")
    w.run(db.users.update_one({"_id": ObjectId(b)}, {"$set": {"created_at": "2024-01-01T00:00:00+00:00", "joining_date": "2024-01-01"}}))
    w.post(f"/payroll/people/{b}/salary", {"effective_from": "2024-01", "basic": 15000, "hra": 5000})
    month, d = TODAY.strftime("%Y-%m"), TODAY.replace(day=1)
    while d <= TODAY:
        came(w, b, d)
        d += timedelta(days=1)
    line = next(x for x in w.post("/payroll/runs", {"month": month})["lines"] if x["user_id"] == b)
    assert line["attendance"]["absent_days"] == 0 and line["lop_days"] == 0


def test_a_night_shift_can_be_corrected(w):
    a = uid(w, "asha")
    sat = MONDAY + timedelta(days=5)
    rec = came(w, a, sat, "18:00", None)
    r = w.put(f"/attendance/{rec}", {"check_out_at": "02:00", "note": "Night work"})
    assert r["worked_minutes"] == 8 * 60
    e = w.put(f"/attendance/{rec}", {"check_out_at": "17:00"}, want=400)
    assert "16 hours" in e["detail"]


def test_a_forgotten_day_can_be_added(w):
    a = uid(w, "asha")
    fri = (MONDAY + timedelta(days=4)).isoformat()
    body = {"user_id": a, "date": fri, "check_in_at": "09:10", "check_out_at": "18:00", "note": "Phone was dead"}
    w.post("/attendance/manual", {**body, "note": " "}, want=400)
    w.post("/attendance/manual", {**body, "date": (TODAY + timedelta(days=1)).isoformat()}, want=400)
    w.post("/attendance/manual", body, by=w.people["bala"], want=403)
    r = w.post("/attendance/manual", body)
    assert r["worked_minutes"] == 530 and r["corrections"][0]["added"]
    assert "Correct it instead" in w.post("/attendance/manual", body, want=400)["detail"]
    _, c = cells(w, a)
    assert c[fri] == "P"


def test_people_who_left_and_the_owner_are_not_absent_every_day(w):
    w.person("gone")
    g = uid(w, "gone")
    w.run(db.users.update_one({"_id": ObjectId(g)}, {"$set": {"active": False}}))
    team = w.get("/attendance/team", date=TODAY.isoformat())
    ids = {r["id"] for r in team["rows"]}
    assert g not in ids and not any(r["role"] == "admin" for r in team["rows"])
    came(w, g, MONDAY)
    assert g in {r["id"] for r in w.get("/attendance/team", date=MONDAY.isoformat())["rows"]}       # they did work that day


def test_the_team_page_says_leave_and_holiday(w):
    a = uid(w, "asha")
    tue, wed = (MONDAY + timedelta(days=i) for i in (1, 2))
    day = w.get("/attendance/team", date=tue.isoformat())
    assert day["holiday"] == "Company day" and next(r for r in day["rows"] if r["id"] == a)["status"] == "off" and day["summary"]["absent"] == 0
    assert next(r for r in w.get("/attendance/team", date=wed.isoformat())["rows"] if r["id"] == a)["status"] == "leave"
