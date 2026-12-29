"""Odoo's invoices and payments beside ours: brought in by branch, matched, and shown where the two differ."""
import os
from datetime import timedelta

import httpx
import pytest

from inproc import World, db
import money
import odoo_books
import odoo_match
import odoo_sync
from dates import today_ist
from fake_odoo import KEY, LOGIN, FakeOdoo

TAG = "odoo-books"


def day(n=0):
    return (today_ist() - timedelta(days=n)).isoformat()


def move(n, kind, name, partner, total, tax=0.0, left=None, **x):
    return {"name": name, "move_type": kind, "state": "posted", "partner_id": partner, "invoice_date": day(n), "amount_untaxed": round(total - tax, 2), "amount_tax": tax, "amount_total": total, "amount_residual": total if left is None else left,
            "payment_state": "not_paid", "ref": False, "payment_reference": name, "invoice_origin": False, "invoice_line_ids": [], "company_id": [1, "Sensoper Controls & Renewables"], "write_date": f"{day(n)} 05:00:00", "create_date": f"{day(n)} 05:00:00", **x}


def pay(n, way, partner, amount, memo="", journal=(1, "Bank"), **x):
    return {"name": f"PBNK/{n}", "payment_type": "inbound" if way == "in" else "outbound", "partner_type": "customer" if way == "in" else "supplier", "partner_id": partner, "amount": amount, "date": day(n), "memo": memo or False, "journal_id": list(journal),
            "state": "paid", "invoice_ids": [], "company_id": [1, "Sensoper Controls & Renewables"], "write_date": f"{day(n)} 05:00:00", "create_date": f"{day(n)} 05:00:00", **x}


MURUGAN, KALA, BLUE = [10, "Murugan Textiles"], [12, "Kala Devi"], [11, "Blue Sky Traders"]


def wipe(world):
    world.empty()
    for c in ("odoo_settings", "odoo_runs", "odoo_lock", "odoo_bills", "odoo_payments", "odoo_links", "odoo_match_runs", "website_leads", "customers", "vendors", "inventory_transactions", "notifications"):
        world.run(db[c].delete_many({}))


@pytest.fixture(scope="module")
def w():
    with World(TAG) as world:
        wipe(world)
        was = os.environ.get("ODOO_ALLOW_PRIVATE")
        os.environ["ODOO_ALLOW_PRIVATE"] = "1"
        fake = world.fake = FakeOdoo()
        odoo_sync.TRANSPORT = httpx.ASGITransport(app=fake.app)
        world.head = world.add("locations", name="Sensoper_Erode", type="head_office", district="Erode", active=True)
        world.salem = world.add("locations", name="Sensoper_Salem", type="branch", district="Salem", active=True)
        fake.touch("sale.order", 300, state="sale", company_id=[2, "Sensoper_Salem"])
        fake.touch("purchase.order", 600, company_id=[2, "Sensoper_Salem"])
        fake.data["account.move.line"] = {1: {"move_id": [810, "x"], "name": "Waaree panel", "quantity": 2, "price_unit": 1000, "tax_ids": [1], "price_subtotal": 2000, "price_total": 2100, "display_type": "product", "l10n_in_hsn_code": "85414300", "sequence": 1},
                                          2: {"move_id": [810, "x"], "name": "Note", "quantity": 0, "price_unit": 0, "tax_ids": [], "price_subtotal": 0, "price_total": 0, "display_type": "line_note", "sequence": 2}}
        fake.data["account.move"] = {
            800: move(10, "out_invoice", "INV/2026/00042", MURUGAN, 279084.8, 24105.75, 100000.0, invoice_origin="S00042", company_id=[2, "Sensoper_Salem"]),          # the bill of an order that shows here from Odoo
            810: move(9, "out_invoice", "INV/2026/00043", KALA, 2100.0, 100.0, 0.0, invoice_line_ids=[1, 2]),
            811: move(8, "out_invoice", "INV/2026/00044", KALA, 59000.0, 9000.0, 59000.0, invoice_date_due=day(-5)),
            812: move(7, "out_invoice", "INV/2026/00045", MURUGAN, 11800.0, 1800.0, 4440.0),          # ₹5,000 paid and ₹2,360 credited
            813: move(6, "out_refund", "RINV/2026/00003", MURUGAN, 2360.0, 360.0, 0.0, reversed_entry_id=[812, "INV/2026/00045 (x)"]),
            814: move(5, "out_invoice", False, KALA, 777.0, 0.0, state="draft"),
            820: move(9, "in_invoice", "BILL/2026/0009", BLUE, 168421.05, 8020.05, 168421.05, ref="SP/INV/88", invoice_origin="P00017"),
            821: move(4, "in_invoice", "BILL/2026/0010", BLUE, 23600.0, 3600.0, 0.0, ref="SP/INV/91"),
            822: move(3, "in_invoice", "BILL/2026/0011", BLUE, 5900.0, 900.0, 5900.0, ref="SP/INV/95"),
            830: move(2, "entry", "MISC/1", False, 10.0)}
        fake.data["account.payment"] = {1: pay(8, "in", MURUGAN, 5000.0, "UPI 412345678901"), 2: pay(6, "in", KALA, 2100.0, journal=(2, "Cash")), 3: pay(3, "out", BLUE, 23600.0, "NEFT N123456789"), 4: pay(2, "in", MURUGAN, 179084.8, invoice_ids=[800]),
                                        5: pay(2, "in", KALA, 999.0, state="draft")}
        world.put("/odoo/connection", {"url": "https://fake.odoo.test", "database": "sensoper-test", "login": LOGIN, "api_key": KEY})
        for s in ("contacts", "products", "orders", "purchases", "invoices", "payments"):
            world.put(f"/odoo/syncs/{s}", {"enabled": True})
        # what is entered here
        item = world.item("Rod", qty=100, cost=50)
        sale = lambda total, name, phone, paid=0, **x: world.post("/sales", {"customer": {"name": name, "phone": phone, "state": "Tamil Nadu"}, "lines": [{"inventory_item_id": item, "name": "Rod", "quantity": 1, "unit_price": round(total / 1.18, 2), "gst_percentage": 18}],
                                                                           "payments": [{"mode": "upi", "amount": paid, "reference": "412345678901", "paid_on": day(8)}] if paid else [], **x})["id"]
        world.murugan = sale(11800, "Murugan Textiles", "9876543210", 5000)          # INV/2026/00045: ₹6,800 left in both
        world.run(db.sales.update_one({"_id": world.one("sales", world.murugan)["_id"]}, {"$set": {"sale_date": day(7)}}))
        world.kala = world.post("/credits", {"customer_name": "Kala Devi", "customer_phone": "9000099999", "invoice_ref": "INV 2026-44", "total_amount": 50000, "bill_date": day(8)})["id"]          # typed with another total
        world.vendor = world.post("/vendors", {"name": "Blue Sky Traders", "phone": "9443322110"})["id"]
        world.post("/accounts", {"entry_type": "vendor_payment", "vendor_name": "Blue Sky Traders", "entry_date": day(3), "amount": 23600, "paid_by": "bank", "description": "NEFT N123456789"})
        sync(world)
        yield world
        odoo_sync.TRANSPORT = None
        wipe(world)
        os.environ.pop("ODOO_ALLOW_PRIVATE") if was is None else os.environ.update(ODOO_ALLOW_PRIVATE=was)


def sync(w):
    async def go():
        run = (await w.admin.post("/api/odoo/syncs/all/run")).json()["run_id"]
        for _ in range(300):
            r = (await w.admin.get(f"/api/odoo/runs/{run}")).json()
            if r["status"] != "running":
                return r
            import asyncio
            await asyncio.sleep(0.02)
    r = w.run(go())
    assert r["status"] == "done", r
    return r


def rows(w, section, **by):
    got = w.get("/odoo-match", section=section)["rows"][section]
    return [r for r in got if all(r[k] == v for k, v in by.items())]


def one(w, section, number):
    return next(r for r in rows(w, section) if number in ((r["odoo"] or {}).get("number"), (r["here"] or {}).get("number")))


def test_branches_follow_odoos_companies():
    places = [{"_id": "a", "name": "Sensoper_Erode", "district": "Erode", "type": "head_office"}, {"_id": "b", "name": "Sensoper Coimbatore", "district": "Coimbatore", "type": "branch"}]
    g = odoo_books.guess_branch
    assert g("Sensoper_Erode", places) == "a" and g("Coimbatore branch", places) == "b" and g("Sensoper Controls & Renewables", places) == "a" and g("Sensoper_Karur", places) is None


def test_bills_and_payments_come_in_with_their_branch(w):
    bills = {b["number"]: b for b in w.run(db.odoo_bills.find({}).to_list(None))}
    assert set(bills) == {"INV/2026/00042", "INV/2026/00043", "INV/2026/00044", "INV/2026/00045", "RINV/2026/00003", "", "BILL/2026/0009", "BILL/2026/0010", "BILL/2026/0011"}
    b = bills["INV/2026/00043"]
    assert (b["kind"], b["total"], b["tax"], b["paid"], b["left"], b["phone"], b["location_id"]) == ("invoice", 2100.0, 100.0, 2100.0, 0.0, "9000099999", w.head)
    assert b["lines"] == [{"name": "Waaree panel", "product": None, "hsn": "85414300", "qty": 2.0, "price": 1000.0, "gst_pct": 5.0, "net": 2000.0, "total": 2100.0}]
    assert bills["INV/2026/00042"]["location_id"] == w.salem and bills["BILL/2026/0009"]["ref"] == "SP/INV/88"
    pays = {p["odoo"]["id"]: p for p in w.run(db.odoo_payments.find({}).to_list(None))}
    assert set(pays) == {1, 2, 3, 4} and pays[2]["wallet"] == "cash" and pays[3]["way"] == "out" and pays[3]["with"] == "supplier"
    # the order and the purchase have their company's branch too, and say how they stand in Odoo
    s = w.run(db.sales.find_one({"source": "odoo", "invoice_number": "S00042"}))
    assert s["location_id"] == w.salem and s["odoo_bill"] == {"numbers": ["INV/2026/00042"], "total": 279084.8, "left": 100000.0}
    assert w.run(db.purchase_orders.find_one({"po_number": "P00017"}))["location_id"] == w.salem
    assert {c["name"]: c["location_id"] for c in w.get("/odoo/settings")["companies"]} == {"Sensoper Controls & Renewables": w.head, "Sensoper_Salem": w.salem}


def test_customer_bills_are_matched(w):
    assert one(w, "sales", "INV/2026/00045")["state"] == "same" and one(w, "sales", "INV/2026/00045")["here"]["id"] == f"sale:{w.murugan}"
    typed = one(w, "sales", "INV/2026/00044")
    assert typed["here"]["id"] == f"credit:{w.kala}" and typed["state"] == "differs" and typed["diffs"] == [{"what": "total", "odoo": 59000.0, "here": 50000.0}]
    assert one(w, "sales", "INV/2026/00042")["state"] == "order" and one(w, "sales", "INV/2026/00043")["state"] == "only_odoo"
    s = next(x for x in w.get("/odoo-match", section="none")["sections"] if x["key"] == "sales")
    assert (s["same"], s["differs"], s["only_odoo"], s["order"], s["open"]) == (1, 1, 1, 1, 2) and s["only_odoo_total"] == 2100


def test_payments_are_matched_by_reference_and_customer(w):
    got = rows(w, "received")
    assert next(r for r in got if r["odoo"] and r["odoo"]["odoo_id"] == 1)["state"] == "same"
    assert {r["odoo"]["odoo_id"] for r in got if r["state"] == "only_odoo"} == {2} and [r["odoo"]["odoo_id"] for r in got if r["state"] == "order"] == [4]          # 4 pays the bill of an Odoo order
    assert [r["state"] for r in rows(w, "paid")] == ["same"]


def test_supplier_bills(w):
    got = {(r["odoo"] or r["here"])["number"]: r["state"] for r in rows(w, "purchases")}
    assert got["BILL/2026/0009"] == "order" and got["BILL/2026/0010"] == "only_odoo"
    item = w.item("Panel", qty=0, cost=2000)
    po = w.post("/purchase-orders", {"vendor_id": w.vendor, "bill_number": "sp inv 95", "skip_reason": "t", "items": [{"inventory_item_id": item, "name": "Panel", "qty": 1, "unit_price": 5000, "gst_pct": 18}]})["id"]
    w.put(f"/purchase-orders/{po}/approve")
    assert one(w, "purchases", "BILL/2026/0011")["here"]["id"] == f"po:{po}"


def test_what_people_decide_stays(w):
    row = one(w, "sales", "INV/2026/00044")
    ids = {"odoo": row["odoo"]["id"], "here": row["here"]["id"]}
    w.post("/odoo-match/decide", {**ids, "say": "fine", "note": "₹9,000 was a discount"})
    after = one(w, "sales", "INV/2026/00044")
    assert after["fine"]["note"].startswith("₹9,000") and next(x for x in w.get("/odoo-match")["sections"] if x["key"] == "sales")["open"] == 1
    w.post("/odoo-match/decide", {**ids, "say": "undo"})
    w.post("/odoo-match/decide", {**ids, "say": "not_same"})
    assert one(w, "sales", "INV/2026/00044")["state"] == "only_odoo"
    w.post("/odoo-match/decide", {**ids, "say": "same"})
    assert one(w, "sales", "INV/2026/00044")["state"] == "differs"
    w.post("/odoo-match/decide", {"say": "same", "odoo": "bill:1"}, want=400)


def test_same_amount_alone_is_only_a_maybe(w):
    w.post("/accounts/receive", {"against": "other", "category": "advance", "amount": 2100, "mode": "cash", "paid_on": day(5), "notes": "Somebody"})
    w.post("/accounts/receive", {"against": "other", "category": "advance", "amount": 179084.8, "mode": "bank", "paid_on": day(1), "notes": "An advance"})
    assert next(r for r in rows(w, "received") if r["odoo"] and r["odoo"]["odoo_id"] == 4)["state"] == "order"
    r = next(r for r in rows(w, "received") if r["odoo"] and r["odoo"]["odoo_id"] == 2)
    assert r["state"] == "maybe" and r["here"]["who"] == "Somebody"
    w.post("/odoo-match/decide", {"odoo": r["odoo"]["id"], "here": r["here"]["id"], "say": "not_same"})
    assert next(r for r in rows(w, "received") if r["odoo"] and r["odoo"]["odoo_id"] == 2)["state"] == "only_odoo"


def test_an_odoo_invoice_and_payment_can_be_taken_over(w):
    # ₹10,000 more is paid in Odoo on the bill typed here by hand
    w.fake.data["account.payment"][6] = pay(1, "in", KALA, 10000.0, "UTR SBIN0099887766", invoice_ids=[811])
    w.fake.touch("account.move", 811, amount_residual=49000.0)
    sync(w)
    r = one(w, "sales", "INV/2026/00044")
    assert {"what": "paid", "odoo": 10000.0, "here": 0.0} in r["diffs"]
    out = w.post("/odoo-match/record-payment", {"payment": 6, "here": f"credit:{w.kala}"})
    assert out["balance"] == 40000 and w.one("customer_credits", w.kala)["amount_paid"] == 10000
    w.post("/odoo-match/record-payment", {"payment": 6, "here": f"credit:{w.kala}"}, want=409)
    assert next(r for r in rows(w, "received") if r["odoo"] and r["odoo"]["odoo_id"] == 6)["state"] == "same"

    w.fake.data["account.move"][840] = move(1, "out_invoice", "INV/2026/00050", KALA, 30000.0, 0.0, 12000.0)
    w.fake.touch("account.move", 840)
    sync(w)
    due = w.post("/odoo-match/add-due", {"bill": 840})["id"]
    d = next(x for x in w.get("/accounts/dues")["rows"] if x["id"] == due)
    assert d["balance"] == 12000 and d["ref"] == "INV/2026/00050" and one(w, "sales", "INV/2026/00050")["state"] == "same"
    w.post("/odoo-match/add-due", {"bill": 840}, want=409)


def test_counting_odoos_money_counts_each_thing_once(w):
    before = {k: w.get("/accounts/dues")["summary"][k] for k in ("total", "bills")}
    got = sum(r["amount"] for r in w.get("/accounts/money-in", date_from=day(30), date_to=day())["rows"])
    w.put("/odoo-match/settings", {"count": True}, by=w.person("asst", role="manager"), want=403)
    assert w.put("/odoo-match/settings", {"count": True})["count"] is True
    after = w.get("/accounts/dues")
    # only INV/2026/00042 (₹1,00,000 left, the bill of an Odoo order) is owed and not here; the ones matched aren't added again
    assert after["summary"]["total"] == before["total"] + 100000 and [d["ref"] for d in after["rows"] if d["type"] == "odoo"] == ["INV/2026/00042"]
    ins = w.get("/accounts/money-in", date_from=day(30), date_to=day())
    assert round(sum(r["amount"] for r in ins["rows"]) - got, 2) == 2100 + 179084.8 and {r["kind_label"] for r in ins["rows"] if r["kind"] == "odoo_in"} == {"Received in Odoo"}
    assert w.run(money.book(db, "cash"))["cash_in"] >= 2100
    w.put("/odoo-match/settings", {"count": False})
    assert w.get("/accounts/dues")["summary"]["total"] == before["total"]


def test_money_matched_on_the_bank_statement_counts_too(w):
    """Odoo can show a bill as paid without any payment record (matched on the statement), or with one that has no journal entry."""
    line = lambda n, amount, **x: {"partial_id": n, "amount": amount, "date": day(1), "journal_name": "Bank", "name": f"NEFT {n}", "account_payment_id": False, "is_refund": False, "is_exchange": False, **x}  # noqa: E731
    w.fake.data["account.move"][850] = move(3, "out_invoice", "INV/2026/00060", KALA, 9000.0, 0.0, 2000.0, payment_state="partial", invoice_payments_widget={"title": "Less Payment", "content": [line(71, 6000.0), line(72, 1000.0, is_refund=True)]})
    w.fake.data["account.move"][851] = move(3, "out_invoice", "INV/2026/00061", KALA, 4000.0, 0.0, 4000.0, payment_state="in_payment", matched_payment_ids=[8])
    w.fake.data["account.payment"][8] = pay(2, "in", KALA, 4000.0, "UPI 998877665544", move_id=False, invoice_ids=[851])
    for i in (850, 851):
        w.fake.touch("account.move", i)
    w.fake.touch("account.payment", 8)
    sync(w)
    bills = {b["number"]: b for b in w.run(db.odoo_bills.find({}).to_list(None))}
    assert (bills["INV/2026/00061"]["left"], bills["INV/2026/00061"]["paid"]) == (0, 4000) and bills["INV/2026/00060"]["left"] == 2000
    got = [r["odoo"] for r in rows(w, "received", state="only_odoo")]
    assert {(o["odoo_id"], o["amount"], o["day"]) for o in got if o["who"] == "Kala Devi"} >= {(-71, 6000.0, day(1)), (8, 4000.0, day(2))} and not any(o["amount"] == 1000 for o in got)
    w.fake.data["account.move"][850]["state"] = "cancel"          # the bill goes, and its money with it
    sync(w)
    assert not w.run(db.odoo_payments.find_one({"odoo.id": -71}))
    w.fake.data["account.move"][851]["state"] = "cancel"
    w.fake.data["account.payment"].pop(8)
    sync(w)


def test_credit_notes_and_returns(w):
    r = one(w, "returns", "RINV/2026/00003")
    assert r["state"] == "only_odoo"
    w.post(f"/sales/{w.murugan}/return", {"reason": "Wrong size", "refund_amount": 0})
    r = one(w, "returns", "RINV/2026/00003")
    assert r["here"]["of"] == f"sale:{w.murugan}" and r["state"] == "differs"          # the bill it takes back is that sale; ₹2,360 there, the whole sale here
    assert one(w, "sales", "INV/2026/00045")["state"] == "same"


def test_items_and_the_bell(w):
    panel = w.run(db.inventory_items.find_one({"odoo.id": 100, "odoo.model": "product.product"}))
    w.run(db.inventory_items.update_one({"_id": panel["_id"]}, {"$set": {"quantity": 15, "gst_percentage": 12}}))
    r = next(r for r in rows(w, "items") if r["here"]["id"] == f"item:{panel['_id']}")
    assert {d["what"]: (d["odoo"], d["here"]) for d in r["diffs"]} == {"gst_rate": (5.0, 12), "stock": (19.0, 15)}
    w.fake.data["product.product"][100]["qty_available"] = 15          # counts change there without touching the product
    sync(w)
    assert "stock" not in {d["what"] for d in next(r for r in rows(w, "items") if r["here"]["id"] == f"item:{panel['_id']}")["diffs"]}
    last = w.run(odoo_match.last_run(db))
    assert last["open"] > 0 and w.run(db.notifications.find_one({"kind": "odoo_differs"}))["link"] == "/dashboard/odoo-match"
    g = w.get("/odoo-match")["glance"]
    assert g["odoo"]["to_pay"] == 168421.05 + 5900 and g["drafts"] == 1


def test_gone_from_odoo_is_gone_here(w):
    w.fake.data["account.move"][810]["state"] = "cancel"
    sync(w)
    assert not w.run(db.odoo_bills.find_one({"number": "INV/2026/00043"}))


def test_a_branch_person_sees_only_their_branch(w):
    salem = w.person("salem", role="manager", location=w.salem)
    got = w.get("/odoo-match", by=salem, section="all")
    assert got["glance"] is None and all((r[k] or {}).get("location_id") in (None, "", w.salem) for v in got["rows"].values() for r in v for k in ("odoo", "here"))
    w.get("/odoo-match", by=w.person("nobody"), want=403)
