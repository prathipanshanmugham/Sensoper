"""Every open lead has a next day: given by itself, asked for when a call is logged, and told to the right people when it is late."""
from datetime import timedelta

import pytest

from inproc import World, db
import follow_ups
from core import get_permissions
from dates import today_ist


@pytest.fixture(scope="module")
def w():
    with World("follow-ups") as world:
        world.empty()
        world.run(db.crm_settings.delete_many({}))
        yield world
        world.run(db.crm_settings.delete_many({}))


@pytest.fixture(autouse=True)
def every_day_is_a_working_day(monkeypatch):
    async def days(db_, first, n):
        return [first + timedelta(days=i) for i in range(n)]
    monkeypatch.setattr(follow_ups, "working_days", days)


def ago(n):
    return (today_ist() - timedelta(days=n)).isoformat()


def ahead(n):
    return ago(-n)


def lead(w, phone, by=None, **x):
    return w.post("/crm/leads", {"phone": phone, "name": f"Lead {phone[-3:]}", **x}, by=by)["lead"]


def test_a_new_lead_always_has_a_day(w):
    assert lead(w, "9000020001")["follow_up_on"] in (ago(0), ahead(1))
    assert lead(w, "9000020002", follow_up_on=ahead(4))["follow_up_on"] == ahead(4)
    r = w.post("/public/leads", {"phone": "9000020003", "name": "From the website", "source": "contact", "kind": "home"})
    web = w.run(db.website_leads.find_one({"phone": "9000020003"}))
    assert r["ok"] and web["follow_up_on"] in (ago(0), ahead(1)) and "New from the website" in web["activity"][-1]["text"]
    # asking again doesn't leave them waiting for a day far off
    w.run(db.website_leads.update_one({"_id": web["_id"]}, {"$set": {"follow_up_on": ahead(20)}}))
    w.post("/public/leads", {"phone": "9000020003", "name": "From the website", "source": "contact", "kind": "home"})
    assert w.run(db.website_leads.find_one({"_id": web["_id"]}))["follow_up_on"] in (ago(0), ahead(1))


def test_a_call_cant_be_logged_without_the_next_day(w):
    l = lead(w, "9000020010", follow_up_on=ago(0))
    r = w.post(f"/crm/leads/{l['id']}/activity", {"type": "call", "outcome": "no_answer"}, want=400)
    assert "next follow-up" in r["detail"]
    out = w.post(f"/crm/leads/{l['id']}/activity", {"type": "call", "outcome": "no_answer", "follow_up_on": ahead(1)})
    assert out["follow_up_on"] == ahead(1) and out["status"] == "contacted"
    w.post(f"/crm/leads/{l['id']}/activity", {"type": "whatsapp", "text": "Sent the brochure"})          # a day ahead is set already
    w.post(f"/crm/leads/{l['id']}/activity", {"type": "note", "text": "Has a big roof"})
    w.put(f"/crm/leads/{l['id']}", {"follow_up_on": ""}, want=400)
    # not interested: closed in the same step
    gone = w.post(f"/crm/leads/{l['id']}/activity", {"type": "call", "outcome": "not_interested", "lost_reason": "Price too high"})
    assert (gone["status"], gone["lost_reason"], gone["follow_up_on"]) == ("lost", "Price too high", None) and gone["closed_at"]
    # and open again: it has a day like any other
    assert w.put(f"/crm/leads/{l['id']}", {"status": "contacted"})["follow_up_on"] in (ago(0), ahead(1))


def test_old_leads_without_a_day_are_spread_over_the_coming_days(w):
    w.empty()
    ravi = w.person("ravi")
    rid = str(w.run(db.users.find_one({"email": "ravi.follow-ups@example.com"}))["_id"])
    mine = [w.add("website_leads", name=f"Old {i}", phone=f"90000301{i:02d}", status="contacted", heat="hot" if i == 4 else None, created_at=f"{ago(30 + i)}T05:00:00+00:00", activity=[]) for i in range(5)]
    his = w.add("website_leads", name="His", phone="9000030200", status="quoted", assigned_to=rid, assigned_to_name="Ravi", created_at=f"{ago(9)}T05:00:00+00:00", activity=[])
    closed = w.add("website_leads", name="Closed", phone="9000030201", status="lost", created_at=f"{ago(9)}T05:00:00+00:00", activity=[])
    c = w.get("/crm/summary")
    assert c["no_follow_up"] == 6 and c["nobody"] == 5
    # staff spread only their own
    assert w.post("/crm/follow-ups/spread", {"per_day": 2}, by=ravi)["count"] == 1 and w.one("website_leads", his)["follow_up_on"] == ahead(1)
    me = w.get("/crm/meta")["me"]
    out = w.post("/crm/follow-ups/spread", {"per_day": 2, "start": ahead(2), "give_to": me})
    assert out["count"] == 5 and out["last_day"] == ahead(4)
    days = [w.one("website_leads", x) for x in mine]
    assert days[4]["follow_up_on"] == ahead(2) and days[0]["follow_up_on"] == ahead(2) and days[1]["follow_up_on"] == ahead(3) and days[3]["follow_up_on"] == ahead(4)       # the hot one first, then the newest
    assert all(x["assigned_to"] == me for x in days) and w.one("website_leads", closed).get("follow_up_on") is None
    assert w.run(db.notifications.count_documents({"kind": "lead_follow_up", "source_id": {"$in": mine}, "status": "pending"})) == 5
    assert w.post("/crm/follow-ups/spread", {})["count"] == 0
    w.post("/crm/follow-ups/spread", {"start": ago(1), "which": "late"})


def test_late_ones_are_told_every_morning(w):
    w.empty()
    anu, babu = w.person("anu"), w.person("babu", role="manager")
    ids = {n: str(w.run(db.users.find_one({"email": f"{n}.follow-ups@example.com"}))["_id"]) for n in ("anu", "babu")}
    for i, late in enumerate((1, 5)):
        w.add("website_leads", name=f"Late {i}", phone=f"900004000{i}", status="contacted", assigned_to=ids["anu"], assigned_to_name="Anu", follow_up_on=ago(late), activity=[])
    w.add("website_leads", name="No day", phone="9000040009", status="new", activity=[])
    w.run(db.notifications.delete_many({"kind": "leads_late"}))
    w.run(follow_ups.remind(db, get_permissions))
    w.run(follow_ups.remind(db, get_permissions))          # twice on one day is still one note
    note = {n: w.run(db.notifications.find({"kind": "leads_late", "user_id": ids[n]}).to_list(None)) for n in ids}
    assert len(note["anu"]) == 1 and note["anu"][0]["title"] == "Leads: 2 follow-ups are late" and "5 days" in note["anu"][0]["message"] and "owner=me" in note["anu"][0]["link"]
    assert len(note["babu"]) == 1 and "2 of the team's are late" in note["babu"][0]["title"] and "1 open lead has no day" in note["babu"][0]["title"] and "Anu 2" in note["babu"][0]["message"]
    late_by = w.get("/crm/summary", by=babu)["late_by"]
    assert late_by == [{"id": ids["anu"], "name": "Anu", "count": 2}] and w.get("/crm/summary", by=anu)["late_by"] == []
    s = w.get("/crm/follow-ups")
    assert (s["open"], s["late"], s["no_day"], s["nobody"], s["oldest_late"]) == (3, 2, 1, 1, 5) and s["rules"]["required"] is True


def test_the_rule_can_be_switched_off(w):
    w.empty()
    staff = w.person("chitra")
    w.put("/crm/follow-ups/rules", {"required": False}, by=staff, want=403)
    assert w.put("/crm/follow-ups/rules", {"required": False, "per_day": 5}) == {"required": False, "per_day": 5, "tell_managers_after": 2}
    l = lead(w, "9000050001")
    assert l["follow_up_on"] is None
    assert w.post(f"/crm/leads/{l['id']}/activity", {"type": "call", "outcome": "answered"})["follow_up_on"] is None
    w.put("/crm/follow-ups/rules", {"required": True})


def test_working_days_skip_the_day_off_and_holidays(w, monkeypatch):
    monkeypatch.undo()
    from datetime import date
    first = date(2027, 1, 2)          # a Saturday
    w.run(db.calendar_events.insert_one({"type": "holiday", "title": "Test holiday", "date": "2027-01-04", "notes": w.tag}))
    days = w.run(follow_ups.working_days(db, first, 3))
    w.run(db.calendar_events.delete_many({"notes": w.tag}))
    assert [d.isoformat() for d in days] == ["2027-01-02", "2027-01-05", "2027-01-06"]
