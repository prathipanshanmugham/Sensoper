"""The help desk: the clock stops while the person who asked is awaited, and nothing goes to someone who has left."""
from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId
from inproc import World, db


@pytest.fixture(scope="module")
def w():
    with World("hdesk") as world:
        for c in ("helpdesk_tickets", "helpdesk_settings"):
            world.run(db[c].delete_many({}))
        world.person("kala")
        world.person("ezhil")
        yield world
        for c in ("helpdesk_tickets", "helpdesk_settings"):
            world.run(db[c].delete_many({}))


def uid(w, name):
    return str(w.run(db.users.find_one({"email": f"{name}.{w.tag}@example.com"}))["_id"])


def move(w, t, days, *fields):
    """Everything about this request happened `days` earlier."""
    cur = w.one("helpdesk_tickets", t)
    w.run(db.helpdesk_tickets.update_one({"_id": ObjectId(t)}, {"$set": {f: (datetime.fromisoformat(cur[f]) - timedelta(days=days)).isoformat() for f in fields if cur.get(f)}}))


def test_waiting_time_does_not_count(w):
    t = w.post("/helpdesk/tickets", {"category": "it", "title": "Laptop is slow", "priority": "normal"}, by=w.people["kala"])["id"]
    w.post(f"/helpdesk/tickets/{t}/status", {"status": "waiting", "note": "Which laptop?"})
    move(w, t, 3, "created_at", "due_at", "waiting_since")
    r = w.post(f"/helpdesk/tickets/{t}/reply", {"text": "The Dell"}, by=w.people["kala"])
    assert r["status"] == "in_progress" and not r["overdue"]
    assert datetime.fromisoformat(r["due_at"]) > datetime.now(timezone.utc) + timedelta(hours=20)
    w.post(f"/helpdesk/tickets/{t}/status", {"status": "resolved"})
    row = next(x for x in w.get("/helpdesk/report")["rows"] if x["category"].startswith("Laptop"))
    assert row["avg_hours"] < 1                                            # three days of waiting aren't three days of work
    r = w.post(f"/helpdesk/tickets/{t}/reply", {"text": "Slow again"}, by=w.people["kala"])
    assert r["status"] == "open" and r["resolved_at"] is None and not r["overdue"]


def test_a_handler_who_left_gets_nothing(w):
    cats = w.get("/helpdesk/settings")["categories"]
    cats[0]["handler_ids"] = [uid(w, "ezhil")]
    w.put("/helpdesk/settings", {"categories": cats})
    assert w.post("/helpdesk/tickets", {"category": "it", "title": "No internet"}, by=w.people["kala"])["assignee_id"] == uid(w, "ezhil")
    w.put(f"/users/{uid(w, 'ezhil')}", {"active": False})
    t = w.post("/helpdesk/tickets", {"category": "it", "title": "Still no internet"}, by=w.people["kala"])
    assert t["assignee_id"] is None
    told = w.run(db.notifications.find({"source_type": "helpdesk_ticket", "source_id": t["id"]}).to_list(None))
    admin = str(w.run(db.users.find_one({"role": "admin"}))["_id"])
    assert [n["user_id"] for n in told] == [admin]
