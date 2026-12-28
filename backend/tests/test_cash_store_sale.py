"""Cash in hand that keeps itself up to date, and store-sale quotations that bill themselves on confirm — in-process:
    cd backend && pytest tests/test_cash_store_sale.py
"""
import asyncio
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
mongomock_motor = pytest.importorskip("mongomock_motor")
httpx = pytest.importorskip("httpx")

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "cash_store_sale_test")
os.environ.setdefault("JWT_SECRET", "c" * 48)
os.environ.setdefault("ADMIN_EMAIL", "boss@example.com")
os.environ.setdefault("ADMIN_PASSWORD", "t-" + secrets.token_hex(12))
os.environ.setdefault("STORAGE_ROOT", "/tmp/sensoper-cash-store-sale-test")
ADMIN = {"email": os.environ["ADMIN_EMAIL"], "password": os.environ["ADMIN_PASSWORD"]}

import motor.motor_asyncio as _m  # noqa: E402
_m.AsyncIOMotorClient = mongomock_motor.AsyncMongoMockClient
from bson import ObjectId  # noqa: E402
import server  # noqa: E402
import dates  # noqa: E402
import money  # noqa: E402

PW = "pw-" + secrets.token_hex(8)
TAG = "cash-store-test"
IST = timezone(timedelta(hours=5, minutes=30))


def today():
    return datetime.now(IST).date().isoformat()


def days_ago(n):
    return (datetime.now(IST).date() - timedelta(days=n)).isoformat()


def test_ist_day_and_ordering():
    assert dates.ist_day("2026-11-30T20:00:00+00:00") == "2026-12-01"   # 1:30 am IST next day
    assert dates.ist_day("2026-11-30") == "2026-11-30"
    anchor = {"entry_date": "2026-11-30", "created_at": "2026-11-30T06:00:00+00:00"}
    assert money.after_count("2026-12-01", "", anchor) and not money.after_count("2026-11-29", "z", anchor)
    assert money.after_count("2026-11-30", "2026-11-30T07:00:00+00:00", anchor)
    assert not money.after_count("2026-11-30", "2026-11-30T05:00:00+00:00", anchor)


@pytest.fixture(scope="module")
def loop():
    lp = asyncio.new_event_loop()
    yield lp
    lp.close()


@pytest.fixture(scope="module")
def app(loop):
    loop.run_until_complete(server.app.router.startup())
    return server.app


def run(loop, coro):
    return loop.run_until_complete(coro)


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://quote.example.in", headers={"x-forwarded-proto": "https"})


async def login(app, email, password):
    c = client(app)
    r = await c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def world(app, loop):
    async def go():
        db = server.db
        # a clean cash book for this module
        await db.account_entries.delete_many({})
        a = await login(app, ADMIN["email"], ADMIN["password"])
        users = {}
        for key, role in (("ravi", "staff"), ("mgr", "manager")):
            email = f"{key}.{TAG}@example.com"
            r = await a.post("/api/users", json={"email": email, "password": PW, "name": f"{key.title()} {TAG}", "role": role})
            assert r.status_code == 200, r.text
            users[key] = await login(app, email, PW)
        item = str((await db.inventory_items.insert_one({"name": f"Panel {TAG}", "sku_code": f"CS-{secrets.token_hex(3)}", "category": "panels",
                                                          "quantity": 20, "unit_price": 10000, "margin_pct": 10, "gst_percentage": 5,
                                                          "hsn_code": "85414300", "notes": TAG})).inserted_id)
        return {"admin": a, "item": item, **users}

    async def tidy():
        db = server.db
        await db.users.delete_many({"email": {"$regex": TAG}})
        await db.inventory_items.delete_many({"notes": TAG})
        await db.material_quotes.delete_many({"customer.name": {"$regex": TAG}})
        await db.sales.delete_many({"customer.name": {"$regex": TAG}})
        await db.customer_credits.delete_many({"customer_name": {"$regex": TAG}})
        await db.account_entries.delete_many({})

    w = run(loop, go())
    yield w
    run(loop, tidy())


async def cash(c):
    r = await c.get("/api/accounts/cash-book")
    assert r.status_code == 200, r.text
    return r.json()


def test_cash_in_hand_moves_with_cash_expenses_and_cash_received(app, loop, world):
    async def go():
        a = world["admin"]
        # an expense before the count doesn't count; the count is the starting point
        old = await a.post("/api/accounts", json={"entry_type": "operational_expense", "entry_date": days_ago(3), "amount": 999, "paid_by": "cash"})
        assert old.status_code == 200
        assert (await a.post("/api/accounts", json={"entry_type": "cash_on_hand", "entry_date": days_ago(1), "amount": 10000, "description": "Count"})).status_code == 200
        b = await cash(a)
        assert b["amount"] == 10000 and b["counted"] == 10000 and b["movements"] == 0

        # a cash expense comes off; left out "paid by" means cash; a bank one doesn't touch cash
        e1 = (await a.post("/api/accounts", json={"entry_type": "operational_expense", "entry_date": today(), "amount": 1500, "description": "Diesel", "paid_by": "cash"})).json()["id"]
        await a.post("/api/accounts", json={"entry_type": "operational_expense", "entry_date": today(), "amount": 250, "description": "Tea"})
        await a.post("/api/accounts", json={"entry_type": "operational_expense", "entry_date": today(), "amount": 50000, "description": "Rent", "paid_by": "bank"})
        await a.post("/api/accounts", json={"entry_type": "marketing_expense", "entry_date": today(), "amount": 300, "paid_by": "upi", "marketing_channel": "print"})
        assert (await a.post("/api/accounts", json={"entry_type": "operational_expense", "entry_date": today(), "amount": 1, "paid_by": "gold"})).status_code == 400
        b = await cash(a)
        assert b["amount"] == 8250 and b["cash_out"] == 1750 and b["cash_in"] == 0
        assert [x["what"] for x in b["lines"]] == ["Diesel", "Tea"] and b["lines"][-1]["balance"] == 8250
        listed = (await a.get("/api/accounts", params={"entry_type": "operational_expense"})).json()
        assert {x["paid_by"] for x in listed} >= {"cash", "bank"}

        # cash received on a direct sale goes in; a UPI payment doesn't
        sale = await a.post("/api/sales", json={"customer": {"name": f"Walk-in {TAG}", "phone": "9876500001", "state": "Tamil Nadu"},
                                               "lines": [{"inventory_item_id": world["item"], "name": f"Panel {TAG}", "quantity": 1, "unit_price": 11000, "gst_percentage": 5}],
                                               "payments": [{"mode": "cash", "amount": 5000}, {"mode": "upi", "amount": 2000}]})
        assert sale.status_code == 200, sale.text
        sid = sale.json()["id"]
        assert (await a.post(f"/api/sales/{sid}/payment", json={"mode": "cash", "amount": 1000})).status_code == 200
        b = await cash(a)
        assert b["cash_in"] == 6000 and b["amount"] == 14250
        assert (await a.get("/api/accounts/summary")).json()["cash_on_hand"]["amount"] == 14250

        # editing an expense to bank, or deleting it, puts the cash back
        assert (await a.put(f"/api/accounts/{e1}", json={"paid_by": "bank"})).status_code == 200
        assert (await cash(a))["amount"] == 15750
        assert (await a.put(f"/api/accounts/{e1}", json={"paid_by": "cash"})).status_code == 200
        assert (await a.delete(f"/api/accounts/{e1}")).status_code == 200
        assert (await cash(a))["amount"] == 15750

        # a fresh count starts the sum again
        await a.post("/api/accounts", json={"entry_type": "cash_on_hand", "entry_date": today(), "amount": 15000})
        b = await cash(a)
        assert b["amount"] == 15000 and b["movements"] == 0
        assert (await world["ravi"].get("/api/accounts/cash-book")).status_code in (200, 403)
        ceo = (await a.get("/api/dashboard/ceo")).json()
        assert ceo["accounts_summary"]["cash_on_hand"]["amount"] == 15000
    run(loop, go())


def test_confirming_a_store_sale_quotation_bills_it(app, loop, world):
    async def go():
        a, db = world["admin"], server.db
        before = (await db.inventory_items.find_one({"_id": ObjectId(world["item"])}))["quantity"]
        body = {"customer": {"name": f"Selvi {TAG}", "phone": "9876500002", "state": "Tamil Nadu"},
                "lines": [{"inventory_item_id": world["item"], "name": f"Panel {TAG}", "quantity": 2, "unit": "Nos", "unit_price": 11000, "gst_percentage": 5}]}
        q = (await a.post("/api/material-quotes", json=body)).json()
        assert q["store_sale"] is True
        start = (await cash(a))["amount"]
        r = await a.post(f"/api/material-quotes/{q['id']}/status", json={"status": "accepted", "payments": [{"mode": "cash", "amount": 3000}]})
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["status"] == "converted" and out["invoice_number"] == out["sale"]["invoice_number"]
        sale = await db.sales.find_one({"_id": ObjectId(out["sale"]["id"])})
        assert sale["material_quote_id"] == q["id"] and sale["grand_total"] == q["grand_total"] and sale["payment_status"] == "partial"
        assert (await db.inventory_items.find_one({"_id": ObjectId(world["item"])}))["quantity"] == before - 2
        assert await db.customer_credits.find_one({"reference_id": out["sale"]["id"], "balance": {"$gt": 0}})
        assert (await cash(a))["amount"] == start + 3000
        assert (await a.post(f"/api/material-quotes/{q['id']}/status", json={"status": "accepted"})).status_code == 400   # already sold

        # Store sale off → confirming only confirms; billing later with bill: true
        q2 = (await a.post("/api/material-quotes", json={**body, "store_sale": False})).json()
        r = await a.post(f"/api/material-quotes/{q2['id']}/status", json={"status": "accepted"})
        assert r.status_code == 200 and r.json()["status"] == "accepted" and "sale" not in r.json()
        r = await a.post(f"/api/material-quotes/{q2['id']}/status", json={"status": "accepted", "bill": True})
        assert r.status_code == 200 and r.json()["status"] == "converted"

        # not enough stock → nothing changes, the reason is given
        q3 = (await a.post("/api/material-quotes", json={**body, "lines": [{**body["lines"][0], "quantity": 999}]})).json()
        r = await a.post(f"/api/material-quotes/{q3['id']}/status", json={"status": "accepted"})
        assert r.status_code == 400 and (await db.material_quotes.find_one({"_id": ObjectId(q3["id"])}))["status"] == "draft"
        # "just mark it confirmed" still works
        r = await a.post(f"/api/material-quotes/{q3['id']}/status", json={"status": "accepted", "bill": False})
        assert r.status_code == 200 and r.json()["status"] == "accepted"

        # staff can sell from the store by default, so their confirm bills too
        q4 = (await world["ravi"].post("/api/material-quotes", json=body)).json()
        r = await world["ravi"].post(f"/api/material-quotes/{q4['id']}/status", json={"status": "accepted"})
        assert r.status_code == 200 and r.json()["status"] == "converted", r.text
    run(loop, go())


def test_period_ranges():
    import ceo_report
    from datetime import date
    t = date(2026, 11, 30)
    m = ceo_report.period_range("this_month", today=t)
    assert (m["start"], m["end"], m["prev_start"], m["prev_end"]) == ("2026-11-01", "2026-11-30", "2026-10-01", "2026-10-30")
    lm = ceo_report.period_range("last_month", today=t)
    assert (lm["start"], lm["end"], lm["prev_start"], lm["prev_end"]) == ("2026-10-01", "2026-10-31", "2026-09-01", "2026-09-30")
    q = ceo_report.period_range("this_quarter", today=t)          # Oct–Dec is Q3 of the Indian FY
    assert q["start"] == "2026-10-01" and q["prev_start"] == "2026-07-01" and q["prev_end"] == "2026-09-30" and q["label"].startswith("Q3")
    q1 = ceo_report.period_range("this_quarter", today=date(2027, 2, 10))
    assert q1["start"] == "2027-01-01" and q1["prev_start"] == "2026-10-01" and q1["label"].startswith("Q4")
    fy = ceo_report.period_range("this_fy", today=t)
    assert fy["start"] == "2026-04-01" and fy["prev_start"] == "2025-04-01" and fy["prev_end"] == "2025-11-30"
    lfy = ceo_report.period_range("last_fy", today=t)
    assert (lfy["start"], lfy["end"]) == ("2025-04-01", "2026-03-31")
    c = ceo_report.period_range("custom", "2026-11-10", "2026-11-19", today=t)
    assert (c["prev_start"], c["prev_end"]) == ("2026-10-31", "2026-11-09")
    with pytest.raises(Exception):
        ceo_report.period_range("custom", "2026-11-19", "2026-11-10", today=t)
    assert ceo_report.months_back("2026-11-30", 3) == ["2026-09", "2026-10", "2026-11"]


def test_ceo_report_adds_up(app, loop, world):
    async def go():
        a = world["admin"]
        r = await a.get("/api/reports/ceo", params={"period": "this_month"})
        assert r.status_code == 200, r.text
        d = r.json()
        h = d["headline"]
        sales = [s for s in (await a.get("/api/sales", params={"start": d["period"]["start"], "end": d["period"]["end"]})).json()
                 if s["status"] not in ("cancelled", "returned")]
        assert h["revenue"]["value"] >= round(sum(s["grand_total"] for s in sales), 2) - 0.01
        assert next(x for x in d["mix"] if x["key"] == "sales")["value"] == round(sum(s["grand_total"] for s in sales), 2)
        assert h["received"]["value"] >= 9000           # the cash and UPI taken on this module's sales
        assert h["spent"]["value"] >= 50000             # the rent entered earlier (bank) still counts as spending
        assert h["cash_in_hand"]["value"] == (await cash(a))["amount"]
        assert len(d["trend"]) == 12 and d["trend"][-1]["month"] == d["period"]["end"][:7]
        assert d["trend"][-1]["revenue"] >= h["revenue"]["value"] - 0.01
        assert [s["key"] for s in d["pipeline"]["stages"]] == ["new", "contacted", "site_visit", "quoted", "won"]
        assert [b["key"] for b in d["owed"]["bands"]] == ["0_30", "31_60", "61_90", "90_plus"]
        assert d["owed"]["bands"][0]["value"] > 0 and h["owed_to_us"]["value"] == round(sum(b["value"] for b in d["owed"]["bands"]), 2)
        assert d["stock"]["value"] > 0 and any("Panel" in i["name"] for i in d["stock"]["top_items"])
        assert (await a.get("/api/reports/ceo", params={"period": "custom", "start": "2026-11-20", "end": "2026-11-01"})).status_code == 400
        assert (await a.get("/api/reports/ceo", params={"period": "this_fy"})).status_code == 200
        assert (await world["ravi"].get("/api/reports/ceo")).status_code == 403
        assert (await world["mgr"].get("/api/reports/ceo")).status_code == 200
    run(loop, go())
