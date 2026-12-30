"""Fixed costs: rent, EB, software and the like are set up once; what is paid is an ordinary expense that carries the cost and its due
day, and what nobody entered stays on the list. Made-up names and amounts."""
from datetime import date, timedelta

import pytest

from inproc import World, db

import core
import fixed_costs as fx
import money
from core import get_permissions
from dates import add_months, month_start, now_iso, today_ist

TODAY = today_ist()


def accounts(world, **may):
    """What staff may do in Accounts."""
    perms = world.get("/permissions")["staff"]
    world.put("/permissions/staff", {"permissions": {**perms, "module_credits": {**dict.fromkeys(("view", "create", "edit", "delete", "export"), False), **may}}})
    core._PERM_CACHE.clear()


@pytest.fixture(scope="module")
def w():
    with World("fixedcosts") as world:
        world.empty()
        world.erode = world.post("/locations", {"name": "Test Erode", "type": "head_office", "district": "Erode", "state": "Tamil Nadu"})["id"]
        world.salem = world.post("/locations", {"name": "Test Salem", "type": "branch", "district": "Salem", "state": "Tamil Nadu"})["id"]
        world.person("reader")
        world.person("salem", "manager", world.salem)
        world.person("mgr", "manager")
        accounts(world, view=True)
        yield world


@pytest.fixture(autouse=True)
def clean(w):
    for c in ("fixed_costs", "fixed_cost_settings", "account_entries", "recent_saves", "payroll_runs", "loans", "loan_payments", "sales", "projects"):
        w.run(db[c].delete_many({}))
    w.run(db.notifications.delete_many({"kind": "fixed_costs"}))


def ago(months, day=1):
    """The `day` of the month, that many months back."""
    return add_months(month_start(TODAY), -months).replace(day=day).isoformat()


def spent(w, what, amount, day, **more):
    return w.add("account_entries", **{"entry_type": "operational_expense", "description": what, "amount": float(amount), "entry_date": day, "paid_by": "bank", "location_id": None, "created_at": f"{day}T05:00:00+00:00", **more})


def new(w, name="Office rent", amount=6000, first=None, by=None, want=200, **more):
    """`remind_days` is 0 here, so the next month isn't on the list when the tests run at the end of one."""
    r = w.post("/accounts/fixed", {"name": name, "amount": amount, "first_due": first or ago(2), "kind": "rent", "paid_by": "bank", "location_id": "all", "remind_days": 0, **more}, by, want)
    return r["id"] if want == 200 else r


def states(w, id_):
    return {d["due"]: d["state"] for d in w.get(f"/accounts/fixed/{id_}")["days"]}


# ───────────── the days it is due ─────────────
def test_due_days_keep_the_day_of_the_month_and_the_rhythm():
    c = {"first_due": "2026-01-31", "every": 1}
    assert [d.isoformat() for d in fx.due_days(c, date(2026, 5, 1))] == ["2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30"]
    assert fx.next_after(c, date(2026, 2, 28)) == date(2026, 3, 31) and fx.next_after(c, date(2025, 12, 1)) == date(2026, 1, 31)
    assert [d.isoformat() for d in fx.due_days({"first_due": "2026-09-01", "every": 2}, date(2027, 1, 1))] == ["2026-09-01", "2026-11-01", "2027-01-01"]
    assert fx.next_after({"first_due": "2024-02-29", "every": 12}, date(2025, 3, 1)) == date(2026, 2, 28)
    over = {"first_due": "2026-01-10", "every": 1, "ends_on": "2026-03-10"}
    assert len(fx.due_days(over, date(2026, 12, 1))) == 3 and fx.next_after(over, date(2026, 3, 10)) is None
    assert fx.due_days({"first_due": None, "every": 1}, date(2026, 1, 1)) == []


def test_an_amount_that_went_up_counts_from_that_day_and_bills_that_differ_are_averaged():
    c = {"first_due": "2026-01-01", "every": 1, "amount": 7000, "was": [{"until": "2026-03-01", "amount": 6000}], "remind_days": 0}
    days = fx.days_of(c, [], date(2026, 4, 1))
    assert [d["usual"] for d in days] == [6000, 6000, 7000, 7000] and [d["state"] for d in days] == ["late", "late", "late", "due"]
    assert fx.was_until(c, "2026-03-01") == c["was"]          # changed twice on one day: the first amount is the old one
    assert fx.was_until(c, "2026-02-01") == [{"until": "2026-02-01", "amount": 7000}]
    bill = {"varies": True, "amount": 1000}
    assert fx.typical(bill, []) == 1000
    assert fx.typical(bill, [{"fixed_for": f"2026-0{i}-01", "amount": a} for i, a in ((1, 9000), (2, 1000), (3, 2000), (4, 3000))]) == 2000


def test_words_tell_what_kind_it_is():
    for text, kind in (("Office Rent", "rent"), ("EB bill Sept", "electricity"), ("Tech Expences", "software"), ("Auditor fee", "auditor"), ("Airtel recharge", "phone"), ("Vehicle insurance", "insurance"), ("Wi-Fi", "phone"), ("Current consultant", None),
                       ("Parent company", None), ("Bebop", None), ("Office salary", "salary"), ("BNI membership", "licence")):
        assert fx.kind_of(text) == kind, text
    assert fx.tokens("Office rent for December 2026") == {"office", "rent"}
    for typed, name in (("Shop rent for Nov 2026", "Shop rent"), ("Rent, Salem - December", "Rent, Salem"), ("Internet (Oct 26)", "Internet"), ("Salary for the month of october", "Salary"), ("Tea for september month", "Tea"), ("Tech Expences", "Tech Expences"),
                        ("EB", "EB"), ("Dec", "Dec"), ("Maybe Marketing", "Maybe Marketing"), ("Rent Jan'27", "Rent")):
        assert fx.name_of(typed) == name, typed


# ───────────── adding, and what is missing ─────────────
def test_added_once_with_what_nobody_entered(w):
    id_ = new(w, first=ago(3))
    assert "on the list already" in new(w, want=409)["detail"]
    b = w.get("/accounts/fixed")
    row, s = b["costs"][0], b["summary"]
    assert (row["name"], row["amount"], row["every_label"], row["branch"], row["kind_label"]) == ("Office rent", 6000, "every month", None, "Rent")
    due = [d for d in fx.due_days({"first_due": ago(3), "every": 1}, TODAY)]
    late = sum(1 for d in due if d < TODAY)
    assert s["per_month"] == 6000 and s["per_year"] == 72000 and s["late"] == late and s["late_amount"] == 6000 * late and row["state"] == "late"
    assert b["to_pay"][0]["id"] == id_ and [d["due"] for d in b["to_pay"][0]["open"]][:len(due)] == [d.isoformat() for d in due]
    assert row["next_due"] == add_months(date.fromisoformat(ago(3)), 3 if TODAY.day == 1 else 4).isoformat()


@pytest.mark.parametrize("body, says", [({"name": " "}, "Say what it is for"), ({"kind": "party"}, "what kind"), ({"every": 5}, "how often"), ({"first_due": "soon"}, "first day"), ({"first_due": "1999-01-01"}, "first day"), ({"amount": 0}, "more than"),
                                        ({"remind_days": 90}, "60 days"), ({"paid_by": "gold"}, "Paid by"), ({"location_id": "6b0000000000000000000000"}, "your branches"), ({"paid_by": "od"}, "No overdraft")])
def test_what_is_missing_or_wrong_is_said(w, body, says):
    assert says in new(w, want=400, **{"name": "Shop rent", **body} if "name" not in body else body)["detail"] if "first_due" not in body and "amount" not in body else \
        says in w.post("/accounts/fixed", {"name": "Shop rent", "amount": 100, "first_due": ago(1), "kind": "rent", **body}, want=400)["detail"]


# ───────────── paying ─────────────
def test_paid_is_an_expense_like_any_other(w):
    id_ = new(w, first=ago(0))
    due = ago(0)
    r = w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": due, "amount": 6000}]})
    assert "is entered: ₹6,000" in r["message"]
    e = w.one("account_entries", r["ids"][0])
    assert (e["entry_type"], e["amount"], e["paid_by"], e["fixed_cost_id"], e["fixed_for"], e["entry_date"], e["location_id"], e["shared"]) == ("operational_expense", 6000, "bank", id_, due, TODAY.isoformat(), None, True)
    assert e["description"] == f"Office rent, {fx.month_name(due)}"
    b = w.get("/accounts/fixed")
    assert b["to_pay"] == [] and b["summary"]["late"] == 0 and b["summary"]["month"]["paid"] == 6000 and b["costs"][0]["last_paid"] == {"day": TODAY.isoformat(), "amount": 6000}
    assert any(x["id"] == r["ids"][0] for x in w.get("/accounts/money-out")["rows"])
    assert "is paid already" in w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": due, "amount": 6000}]}, want=409)["detail"]
    w.delete(f"/accounts/{r['ids'][0]}")          # deleted on the expenses page: the day is open again by itself
    assert states(w, id_)[due] in ("late", "due")


def test_several_missed_months_at_once_each_on_its_own_day(w):
    id_ = new(w, first=ago(3))
    pays = [{"due": ago(n), "amount": 6000 + n, "paid_on": ago(n)} for n in (3, 2, 1)]
    assert "3 payments of Office rent" in w.post(f"/accounts/fixed/{id_}/pay", {"payments": pays, "paid_by": "upi"})["message"]
    got = {e["fixed_for"]: (e["amount"], e["entry_date"], e["paid_by"]) for e in w.run(db.account_entries.find({"fixed_cost_id": id_}).to_list(None))}
    assert got == {ago(n): (6000 + n, ago(n), "upi") for n in (3, 2, 1)}
    assert "each once" in w.post(f"/accounts/fixed/{id_}/pay", {"payments": [pays[0], pays[0]]}, want=400)["detail"]
    assert "isn't due" in w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(1, 9), "amount": 5}]}, want=400)["detail"]


def test_two_months_entered_on_one_day_are_not_one_entered_twice(w):
    import twice
    id_ = new(w, first=ago(2))
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(n), "amount": 6000} for n in (2, 1)]})
    assert w.run(twice.among(db)) == []
    # but the same one typed again by hand is asked about
    r = w.post("/accounts", {"entry_type": "operational_expense", "entry_date": TODAY.isoformat(), "amount": 6000, "description": "office rent"}, want=409)
    assert r["code"] == "looks_repeated"


def test_part_now_and_the_rest_later(w):
    id_, due = new(w, first=ago(0)), ago(0)
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": due, "amount": 2000}], "part": True})
    d = w.get(f"/accounts/fixed/{id_}")
    day = next(x for x in d["days"] if x["due"] == due)
    assert (day["state"], day["paid"], day["left"]) == ("part", 2000, 4000) and d["open_amount"] == 4000
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": due, "amount": 4000}]})
    assert states(w, id_)[due] == "paid"


def test_paid_ahead_and_the_next_one_moves_on(w):
    id_ = new(w, first=ago(0))
    nxt = add_months(month_start(TODAY), 1).isoformat()
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(0), "amount": 6000}, {"due": nxt, "amount": 6000}]})
    d = w.get(f"/accounts/fixed/{id_}")
    assert d["next_due"] == add_months(month_start(TODAY), 2).isoformat() and d["state"] == "ok" and states(w, id_)[nxt] == "paid"


def test_how_it_was_paid_is_asked_once_and_kept(w):
    id_ = new(w, first=ago(0), paid_by=None)
    assert "Say how it was paid" in w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(0), "amount": 6000}]}, want=400)["detail"]
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(0), "amount": 6000}], "paid_by": "upi"})
    assert w.get(f"/accounts/fixed/{id_}")["paid_by"] == "upi"


def test_a_new_amount_holds_from_that_day_on(w):
    id_ = new(w, first=ago(2))
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(1), "amount": 6500}], "new_amount": True})
    d = {x["due"]: x["usual"] for x in w.get(f"/accounts/fixed/{id_}")["days"]}
    assert d[ago(2)] == 6000 and d[ago(0)] == 6500
    w.put(f"/accounts/fixed/{id_}", {"amount": 7000})          # from today on
    c = w.one("fixed_costs", id_)
    assert [fx.amount_on(c, [], d) for d in (date.fromisoformat(ago(2)), date.fromisoformat(ago(1)), TODAY - timedelta(days=1), TODAY)] == [6000, 6500, 6500, 7000]
    w.put(f"/accounts/fixed/{id_}", {"amount": 7100, "from_start": True})
    assert {x["usual"] for x in w.get(f"/accounts/fixed/{id_}")["days"]} == {7100}


def test_undo_by_whoever_entered_it_or_who_may_delete(w):
    id_ = new(w, first=ago(0))
    e = w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(0), "amount": 6000}]})["ids"][0]
    w.post(f"/accounts/fixed/{id_}/undo", {"entry_id": e}, by=w.people["reader"], want=403)
    assert "open again" in w.post(f"/accounts/fixed/{id_}/undo", {"entry_id": e}, by=w.people["mgr"])["message"]
    assert not w.one("account_entries", e)
    accounts(w, view=True, create=True)          # an accountant without the right to delete: their own, for a quarter of an hour
    try:
        me = w.people["reader"]
        e = w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(0), "amount": 6000}]}, by=me)["ids"][0]
        w.run(db.account_entries.update_one({"fixed_cost_id": id_}, {"$set": {"created_at": f"{ago(1)}T05:00:00+00:00"}}))
        assert "Only someone who may delete" in w.post(f"/accounts/fixed/{id_}/undo", {"entry_id": e}, by=me, want=403)["detail"]
        w.run(db.account_entries.update_one({"fixed_cost_id": id_}, {"$set": {"created_at": now_iso()}}))
        w.post(f"/accounts/fixed/{id_}/undo", {"entry_id": e}, by=me)
    finally:
        accounts(w, view=True)
    assert states(w, id_)[ago(0)] != "paid"


# ───────────── not due, stopped, changed ─────────────
def test_skipped_and_back(w):
    id_ = new(w, first=ago(2))
    w.post(f"/accounts/fixed/{id_}/skip", {"due": [ago(2)], "why": "Free first month"})
    d = next(x for x in w.get(f"/accounts/fixed/{id_}")["days"] if x["due"] == ago(2))
    assert (d["state"], d["why"], d["left"]) == ("skipped", "Free first month", 0)
    w.post(f"/accounts/fixed/{id_}/skip", {"due": [ago(2)], "undo": True})
    assert states(w, id_)[ago(2)] == "late"
    w.post(f"/accounts/fixed/{id_}/skip", {"due": [ago(2)]})
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(2), "amount": 6000, "paid_on": ago(2)}]})          # it was paid after all
    assert states(w, id_)[ago(2)] == "paid" and w.one("fixed_costs", id_)["skips"] == []
    assert "paid already" in w.post(f"/accounts/fixed/{id_}/skip", {"due": [ago(2)]}, want=409)["detail"]


def test_stopped_and_started_again(w):
    id_ = new(w, first=ago(4))
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(4), "amount": 6000, "paid_on": ago(4)}]})
    assert "is stopped" in w.put(f"/accounts/fixed/{id_}", {"ends_on": ago(4, 20)})["message"]
    b = w.get("/accounts/fixed")
    assert b["costs"][0]["stopped"] and b["costs"][0]["state"] == "stopped" and b["summary"]["per_month"] == 0 and b["to_pay"] == [] and b["costs"][0]["payments"] == 1
    w.run(db.recent_saves.delete_many({}))
    new(w)          # the same name can be used again now
    w.run(db.fixed_costs.delete_many({"_id": {"$ne": w.one("fixed_costs", id_)["_id"]}}))
    w.put(f"/accounts/fixed/{id_}", {"ends_on": ""})
    s = states(w, id_)
    assert s[ago(4)] == "paid" and s[ago(3)] == s[ago(1)] == "skipped"          # what lies between isn't missing
    assert w.get("/accounts/fixed")["summary"]["late"] == 0 or TODAY.day == 1 or s[ago(0)] == "skipped"


def test_stopped_today_what_was_missed_stays(w):
    id_ = new(w, first=ago(2))
    w.put(f"/accounts/fixed/{id_}", {"ends_on": TODAY.isoformat()})
    b = w.get("/accounts/fixed")
    c = b["costs"][0]
    assert c["stopped"] and c["next_due"] in (None, TODAY.isoformat()) and b["summary"]["per_month"] == 0 and b["to_pay"][0]["open"][0]["due"] == ago(2) and c["state"] == "late"
    assert "goes on again" in w.put(f"/accounts/fixed/{id_}", {"ends_on": ""})["message"]
    c = w.get("/accounts/fixed")["costs"][0]
    assert not c["stopped"] and c["next_due"] and "skipped" not in states(w, id_).values()


def test_payments_follow_when_the_day_changes(w):
    id_ = new(w, first=ago(2))
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(n), "amount": 6000, "paid_on": ago(n)} for n in (2, 1)]})
    w.put(f"/accounts/fixed/{id_}", {"first_due": ago(2, 5)})
    s = states(w, id_)
    assert s[ago(2, 5)] == s[ago(1, 5)] == "paid" and ago(2) not in s
    far = add_months(month_start(TODAY), 6).isoformat()          # it starts later now: the old payments don't make that day paid
    w.put(f"/accounts/fixed/{id_}", {"first_due": far})
    d = w.get(f"/accounts/fixed/{id_}")
    assert d["next_due"] == far and len(d["earlier"]) == 2 and d["payments"] == 2


def test_taken_off_the_list_the_expenses_stay(w):
    id_ = new(w, first=ago(1))
    e = w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(1), "amount": 6000, "paid_on": ago(1)}]})["ids"][0]
    w.delete(f"/accounts/fixed/{id_}", by=w.people["reader"], want=403)
    assert "stays in the expenses" in w.delete(f"/accounts/fixed/{id_}")["message"]
    left = w.one("account_entries", e)
    assert left["amount"] == 6000 and "fixed_cost_id" not in left
    assert w.get("/accounts/fixed")["suggestions"] == []          # nor is it offered straight away again
    w.get(f"/accounts/fixed/{id_}", want=404)


# ───────────── expenses that are in already ─────────────
def test_what_comes_back_is_found_in_the_expenses(w):
    spent(w, "Office rent", 6000, ago(3), location_id=w.erode, paid_by=None)
    spent(w, "EB", 2100, ago(3, 4))
    spent(w, "Tech expences", 900, ago(3, 4))
    spent(w, "Auditor fee", 1100, ago(3, 4))
    for what, amount in (("Transportation charge", 400), ("Crane rent for Kumar site", 3000), ("Office stamp purchase", 250), ("Labour for cleaning", 700), ("Salary", 9000), ("Lawyer fees", 800), ("Incentive for october month", 500), ("Tea", 90)):
        spent(w, what, amount, ago(3, 6))
    spent(w, "Rack rent", 500, ago(3), project_id="6b0000000000000000000001")
    for n in (3, 2, 1):
        spent(w, f"Snacks club {['', 'nov', 'oct', 'sep'][n]}", 300 + n, ago(n, 10))
        spent(w, "Transport van", 1500, ago(n, 10))
    s = {x["name"]: x for x in w.get("/accounts/fixed")["suggestions"]}
    assert set(s) == {"Office rent", "EB", "Tech expences", "Auditor fee", "Snacks club"}
    assert (s["Office rent"]["kind"], s["Office rent"]["every"], s["Office rent"]["location_id"], s["Office rent"]["paid_by"]) == ("rent", 1, w.erode, None)
    assert (s["EB"]["kind"], s["EB"]["every"], s["EB"]["varies"]) == ("electricity", 2, True)
    assert (s["Snacks club"]["kind"], s["Snacks club"]["every"], s["Snacks club"]["times"]) == ("other", 1, 3)
    x = s["Office rent"]          # one tap adds it with its payment
    r = w.post("/accounts/fixed", {k: x[k] for k in ("name", "kind", "amount", "varies", "every", "first_due", "location_id", "paid_by", "entry_ids")})
    assert "1 payment already entered" in r["message"] and states(w, r["id"])[ago(3)] == "paid" and w.get("/accounts/fixed")["summary"]["late"] >= 2
    w.post("/accounts/fixed/ignore", {"key": s["Snacks club"]["key"]})
    assert set(x["name"] for x in w.get("/accounts/fixed")["suggestions"]) == {"EB", "Tech expences", "Auditor fee"}


def test_the_list_starts_with_them_once(w):
    e = spent(w, "Godown rent", 4000, ago(2))
    spent(w, "EB", 2100, ago(2))
    for n in (2, 1):
        spent(w, "Snacks club", 300, ago(n, 10))
    assert w.run(fx.begin(db)) == 2 and w.run(fx.begin(db)) == 0
    b = w.get("/accounts/fixed")
    assert {c["name"] for c in b["costs"]} == {"Godown rent", "EB"} and [x["name"] for x in b["suggestions"]] == ["Snacks club"]
    rent = next(c for c in b["costs"] if c["name"] == "Godown rent")
    assert rent["payments"] == 1 and rent["remind_days"] == 3 and w.one("account_entries", e)["fixed_for"] == ago(2)
    assert "fixed_costs_v1" in {m["_id"] for m in w.run(db.migrations.find({}).to_list(None))}


def test_typed_by_hand_it_finds_its_place(w):
    id_ = new(w, first=ago(1))
    say = lambda day, amount=6000, what="Rent of the office", want=200, **more: w.post("/accounts", {"entry_type": "operational_expense", "entry_date": day, "amount": amount, "description": what, "paid_by": "bank", **more}, want=want)  # noqa: E731
    r = say(ago(1, 3))
    assert r["fixed"] == {"id": id_, "name": "Office rent", "due": ago(1), "label": fx.month_name(ago(1))} and "Office rent for" in r["message"]
    assert states(w, id_)[ago(1)] == "paid" and w.one("account_entries", r["id"])["fixed_for"] == ago(1)
    # typed again ten days later: asked, and saved apart when it is another one
    again = say(ago(1, 13), want=409)
    assert again["code"] == "looks_repeated" and "is entered already" in again["title"]
    other = say(ago(1, 13), anyway=True)
    assert other["fixed"] is None and "fixed_cost_id" not in w.one("account_entries", other["id"])
    assert say(ago(1, 14), amount=1200, what="Rent of a crane")["fixed"] is None          # another amount
    assert say(ago(1, 15), what="Lorry")["fixed"] is None
    p = w.project()
    assert say(ago(1, 20), project_id=p)["fixed"] is None          # for a site


def test_two_rents_are_told_apart_by_name_and_branch(w):
    office, shop = new(w, "Office rent", 6000, ago(0), location_id=w.erode), new(w, "Office rent", 6000, ago(0), location_id=w.salem)
    say = lambda what, where: w.post("/accounts", {"entry_type": "operational_expense", "entry_date": TODAY.isoformat(), "amount": 6000, "description": what, "location_id": where, "anyway": True})["fixed"]  # noqa: E731
    first = say("office rent", w.salem), say("rent, office", w.erode)
    assert [x["id"] for x in first] == [shop, office]
    new(w, "Godown rent", 6000, ago(0), location_id=w.erode)
    assert say("Rent", w.erode) is None          # which of the two? nobody said


def test_a_rent_that_names_another_branch_is_another_rent(w):
    new(w, first=ago(1))
    spent(w, "Rent, Salem", 6000, ago(1, 3), location_id=w.salem)
    b = w.get("/accounts/fixed")
    assert "maybe" not in b["to_pay"][0]["open"][0] and b["suggestions"][0]["name"] == "Rent, Salem"
    assert w.post("/accounts", {"entry_type": "operational_expense", "entry_date": ago(1, 9), "amount": 6000, "description": "Salem rent", "location_id": "all"})["fixed"] is None


def test_an_expense_that_is_in_can_be_said_to_be_it(w):
    id_ = new(w, first=ago(2))
    e = spent(w, "Rent to the owner", 5500, ago(2, 6))
    b = w.get("/accounts/fixed")
    assert b["to_pay"][0]["open"][0]["maybe"] == {"id": e, "what": "Rent to the owner", "amount": 5500, "day": ago(2, 6)} and b["suggestions"] == []
    w.post(f"/accounts/fixed/{id_}/link", {"entry_id": e, "due": "2020-01-01"}, want=400)
    assert "Counted as Office rent" in w.post(f"/accounts/fixed/{id_}/link", {"entry_id": e, "due": ago(2)})["message"]
    assert states(w, id_)[ago(2)] == "paid"
    w.post(f"/accounts/fixed/{id_}/link", {"entry_id": e, "due": ago(1)}, want=409)
    assert "The expense stays" in w.post(f"/accounts/fixed/{id_}/unlink", {"entry_id": e})["message"]
    assert states(w, id_)[ago(2)] == "late" and w.one("account_entries", e)["amount"] == 5500


# ───────────── who sees and does what ─────────────
def test_rights_and_branches(w):
    here, there, all_ = new(w, "Salem rent", location_id=w.salem), new(w, "Erode rent", location_id=w.erode), new(w, "Software", kind="software")
    names = lambda who: {c["name"] for c in w.get("/accounts/fixed", by=who)["costs"]}  # noqa: E731
    assert names(None) == {"Salem rent", "Erode rent", "Software"} and names(w.people["salem"]) == {"Salem rent", "Software"} and names(w.people["reader"]) == {"Salem rent", "Erode rent", "Software"}
    w.get(f"/accounts/fixed/{there}", by=w.people["salem"], want=404)
    w.post(f"/accounts/fixed/{there}/pay", {"payments": [{"due": ago(1), "amount": 1}]}, by=w.people["salem"], want=404)
    w.post(f"/accounts/fixed/{here}/pay", {"payments": [{"due": ago(1), "amount": 6000}]}, by=w.people["salem"])
    for path, body in ((f"/accounts/fixed/{all_}/pay", {"payments": [{"due": ago(1), "amount": 6000}]}), ("/accounts/fixed", {"name": "X", "amount": 1, "first_due": ago(1)}), (f"/accounts/fixed/{all_}/skip", {"due": [ago(1)]}), ("/accounts/fixed/ignore", {"key": "x"})):
        w.post(path, body, by=w.people["reader"], want=403)
    w.put(f"/accounts/fixed/{all_}", {"amount": 5}, by=w.people["reader"], want=403)
    assert w.get("/accounts/fixed", by=w.people["mgr"])["every_month"] is None and w.get("/accounts/fixed")["every_month"]
    assert w.get("/accounts/fixed", location_id=w.erode)["every_month"] is None


def test_a_branch_that_closes_may_still_have_a_rent(w):
    old = w.post("/locations", {"name": "Test Karur", "type": "branch", "district": "Karur", "state": "Tamil Nadu"})["id"]
    new(w, "Karur rent", location_id=old)
    assert "A fixed cost of it still goes on" in w.delete(f"/locations/{old}")["message"]


def test_an_ai_connection_pays_but_does_not_delete_by_itself():
    import agent_rules
    assert agent_rules.confirm_reason("/api/accounts/fixed/abc/pay", "POST", {"payments": [], "paid_by": "upi"}) is None
    assert "Deletes" in agent_rules.confirm_reason("/api/accounts/fixed/abc/undo", "POST", {"entry_id": "x"}) and agent_rules.confirm_reason("/api/accounts/fixed/abc", "DELETE")


def test_shared_costs_are_not_asked_for_a_branch(w):
    import branch_profit
    id_ = new(w, "Software", kind="software", first=ago(0))
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(0), "amount": 6000}]})
    w.post("/accounts", {"entry_type": "operational_expense", "entry_date": TODAY.isoformat(), "amount": 75, "description": "Company calendar", "location_id": "all"})
    spent(w, "Nobody said", 40, TODAY.isoformat())
    assert [x["title"] for x in w.run(branch_profit.without_branch(db))] == ["₹40: Nobody said"]


# ───────────── what goes out every month ─────────────
def test_sales_that_carry_it(w):
    new(w, amount=10000)
    m = w.get("/accounts/fixed")["every_month"]
    assert m["parts"] == [{"key": "fixed", "label": "Fixed costs", "amount": 10000, "note": None}] and m["margin_pct"] is None and m["sales_for_all"] is None and "salaries" in m["missing"]
    item = w.item(cost=800.0)
    w.sale([w.line(item, 10, 1000.0)])          # 200 of every 1,000 is left: 20%
    spent(w, "Salary of the shop", 30000, ago(1, 5))
    w.add("loans", lender="Test Bank", loan_type="vehicle", principal=100000.0, disbursed_amount=100000.0, interest_rate=10, emi_amount=5000.0, disbursal_date=ago(2), status="active")
    w.add("loans", lender="Closed Bank", loan_type="vehicle", principal=1000.0, disbursed_amount=1000.0, interest_rate=10, emi_amount=900.0, disbursal_date=ago(2), status="closed")
    m = w.get("/accounts/fixed")["every_month"]
    assert {p["key"]: p["amount"] for p in m["parts"]} == {"fixed": 10000, "salaries": 30000, "emi": 5000} and m["total"] == 45000
    assert m["margin_pct"] == 20 and m["sales_for_fixed"] == 50000 and m["sales_for_all"] == 225000 and m["known"] == m["sold"] == 10000
    w.sale([w.line(w.item("Odd clamp", cost=0.0), 1, 500.0)])          # nobody knows what this one cost: it says nothing about the margin
    m = w.get("/accounts/fixed")["every_month"]
    assert (m["margin_pct"], m["known"], m["sold"], m["sales_for_fixed"]) == (20, 10000, 10500, 50000)
    w.add("payroll_runs", month=ago(1)[:7], status="approved", totals={"net": 40000, "cost": 44000})
    m = w.get("/accounts/fixed")["every_month"]
    assert next(p for p in m["parts"] if p["key"] == "salaries")["amount"] == 44000


# ───────────── reminders and other pages ─────────────
def test_the_bell_on_the_days_that_matter(w):
    notes = lambda: w.run(db.notifications.find({"kind": "fixed_costs"}).to_list(None))  # noqa: E731
    ids = {str(u["_id"]): u["name"] for u in w.run(db.users.find({}, {"name": 1}).to_list(None))}
    new(w, "Office rent", 6000, (TODAY + timedelta(days=3)).isoformat(), remind_days=None)
    new(w, "Later rent", 100, (TODAY + timedelta(days=9)).isoformat(), remind_days=None)
    w.run(fx.remind(db, get_permissions))
    w.run(fx.remind(db, get_permissions))          # once a day, however often it runs
    n = notes()
    who = {ids[x["user_id"]].split()[0] for x in n}
    assert {"Mgr", "Salem"} <= who and "Reader" not in who and len(n) == len({x["user_id"] for x in n})
    assert all(x["title"] == "Office rent ₹6,000, due in 3 days" and x["link"].endswith("section=fixed") for x in n)
    w.run(db.fixed_costs.update_many({"name": "Office rent"}, {"$set": {"first_due": (TODAY - timedelta(days=4)).isoformat()}}))
    w.run(fx.remind(db, get_permissions))
    assert bool(notes()) == (TODAY.weekday() == 0)          # four days late: said the day after, and again on Monday
    w.run(db.fixed_costs.update_many({}, {"$set": {"first_due": (TODAY - timedelta(days=1)).isoformat()}}))
    w.run(fx.remind(db, get_permissions))
    assert all(x["title"] == "2 fixed costs to pay, ₹6,100" and "due yesterday" in x["message"] and "Paid already? Enter it" in x["message"] for x in notes()) and notes()


def test_home_calendar_day_summary_and_report(w):
    id_ = new(w, first=ago(1))
    s = w.get("/dashboard/stats")
    n = len(w.get(f"/accounts/fixed/{id_}")["open"])
    assert (s["fixed_to_pay"], s["fixed_amount"], s["fixed_names"]) == (1, 6000 * n, ["Office rent"]) and "fixed_to_pay" not in w.get("/dashboard/stats", by=w.people["reader"])
    assert any("1 fixed cost to pay or enter: Office rent" in x["text"] for x in w.get("/daily-summary")["stand"]["looks"])
    w.post(f"/accounts/fixed/{id_}/pay", {"payments": [{"due": ago(1), "amount": 6100, "paid_on": ago(1, 4)}]})
    items = [i for i in w.get("/calendar", start=ago(1), end=(TODAY + timedelta(days=40)).isoformat())["items"] if i["source"] == "fixed_costs"]
    assert items[0]["title"] == "Office rent ₹6,100" and items[0]["detail"] == "Paid" and len(items) >= 2 and items[1]["title"] == "Office rent ₹6,000"
    r = w.get("/reports/fixed_costs")
    assert r["rows"][0]["cost"] == "Office rent" and r["rows"][0]["paid"] == 6100 and r["summary"]["per_month_amount"] == 6000 and r["tabs"] == ["list", "due_days", "by_month"]
    d = next(x for x in w.get("/reports/fixed_costs", tab="due_days")["rows"] if x["due"] == ago(1))
    assert (d["status"], d["days_late"], d["paid"]) == ("Paid", 3, 6100)
    assert next(x for x in w.get("/reports/fixed_costs", tab="by_month")["rows"] if x["month"] == ago(1)[:7])["paid"] == 6100


def test_a_report_without_any_is_empty(w):
    r = w.get("/reports/fixed_costs")
    assert r["rows"] == [] and r["summary"] == {}


def test_renewals_to_come_and_money_words(w):
    soon, far = (TODAY + timedelta(days=60)).isoformat(), (TODAY + timedelta(days=200)).isoformat()
    new(w, "Van insurance", 12000, soon, kind="insurance", every=12, remind_days=None)
    new(w, "Trade licence", 3000, far, kind="licence", every=12)
    b = w.get("/accounts/fixed")
    assert [(a["name"], a["days"]) for a in b["ahead"]] == [("Van insurance", 60)] and b["summary"]["per_month"] == 1250
    assert w.one("fixed_costs", b["ahead"][0]["id"])["remind_days"] == 15 and money.money(1250) == "₹1,250"
