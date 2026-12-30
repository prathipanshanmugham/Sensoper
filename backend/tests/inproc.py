"""The whole API in this process, on an in-memory database — for the tests written from Dec 2026 on.

    from inproc import World, db
    @pytest.fixture(scope="module")
    def w():
        with World("my-tests") as world:
            yield world
"""
import asyncio
import base64
import os
import pathlib
import secrets
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
mongomock_motor = pytest.importorskip("mongomock_motor")
httpx = pytest.importorskip("httpx")

for _k, _v in {"MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "inproc_test", "JWT_SECRET": "t" * 48, "ADMIN_EMAIL": "boss@example.com",
               "ADMIN_PASSWORD": "t-" + secrets.token_hex(12), "STORAGE_ROOT": "/tmp/sensoper-inproc-test", "VAULT_MASTER_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode()}.items():
    os.environ.setdefault(_k, _v)

import motor.motor_asyncio as _m  # noqa: E402

_m.AsyncIOMotorClient = mongomock_motor.AsyncMongoMockClient
from bson import ObjectId  # noqa: E402

import core  # noqa: E402
import server  # noqa: E402

db = core.db
PW = "pw-" + secrets.token_hex(8)


class World:
    """An admin, people with roles and branches, and short helpers. Everything it makes carries `tag`."""

    def __init__(self, tag):
        self.tag, self.loop, self.people = tag, asyncio.new_event_loop(), {}

    def __enter__(self):
        asyncio.set_event_loop(self.loop)          # a real MongoDB's client asks for it (the in-memory one doesn't)
        self.run(server.app.router.startup())
        self.run(db.role_permissions.delete_many({}))          # the rights a new system has, whatever an earlier file switched on
        core._PERM_CACHE.clear()
        self.admin = self.run(self.login(os.environ["ADMIN_EMAIL"], os.environ["ADMIN_PASSWORD"]))
        return self

    def __exit__(self, *exc):
        self.run(self._tidy())
        for t in asyncio.all_tasks(self.loop):          # the jobs that run by themselves
            t.cancel()
        self.run(asyncio.sleep(0))
        self.loop.close()

    def empty(self):
        """Nothing left from other test files — for tests that add up everything there is."""
        self.run(self._tidy())

    async def _tidy(self):
        await db.users.delete_many({"email": {"$regex": self.tag}})
        for c in ("account_entries", "customer_credits", "credit_payments", "payments", "sales", "projects", "project_invoices", "material_quotes", "website_leads", "inventory_items", "inventory_movements",
                  "inventory_transactions", "purchase_orders", "deliveries", "amc_contracts", "amc_service_visits", "ecommerce_orders", "partners", "partner_assignments", "partner_payments", "loans", "loan_payments",
                  "payroll_runs", "investor_ledger", "customers", "recent_saves", "action_requests", "deletion_requests", "approvals", "brand_returns", "vendors", "purchase_requests", "locations", "serials", "serial_skips", "due_calls", "fixed_costs", "fixed_cost_settings"):
            await db[c].delete_many({})

    def run(self, coro):
        return self.loop.run_until_complete(coro)

    async def login(self, email, password):
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="https://quote.example.in", headers={"x-forwarded-proto": "https"})
        r = await c.post("/api/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return c

    def person(self, name, role="staff", location=None):
        async def go():
            email = f"{name}.{self.tag}@example.com"
            r = await self.admin.post("/api/users", json={"email": email, "password": PW, "name": f"{name.title()} {self.tag}", "role": role})
            assert r.status_code == 200, r.text
            if location:
                await db.users.update_one({"email": email}, {"$set": {"location_ids": [location], "default_location_id": location}})
            self.people[name] = await self.login(email, PW)
            return self.people[name]
        return self.run(go())

    # requests: w.get("/x"), w.post("/x", {...}, by=client, want=400)
    def _send(self, method, path, body=None, by=None, want=200, **kw):
        r = self.run((by or self.admin).request(method.upper(), f"/api{path}", **({"json": body} if body is not None else {}), **kw))
        assert r.status_code == want, f"{method.upper()} {path} → {r.status_code} {r.text[:400]}"
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r

    def get(self, path, by=None, want=200, **params):
        return self._send("get", path, by=by, want=want, **({"params": params} if params else {}))

    def post(self, path, body=None, by=None, want=200):
        return self._send("post", path, body if body is not None else {}, by, want)

    def put(self, path, body=None, by=None, want=200):
        return self._send("put", path, body if body is not None else {}, by, want)

    def delete(self, path, body=None, by=None, want=200):
        return self._send("delete", path, body, by, want)

    # records
    def add(self, coll, **doc):
        return str(self.run(db[coll].insert_one({"notes": self.tag, **doc})).inserted_id)

    def one(self, coll, id_):
        return self.run(db[coll].find_one({"_id": ObjectId(id_)}))

    def item(self, name="Panel", qty=10, cost=1000.0, gst=18, **extra):
        return self.add("inventory_items", **{"name": f"{name} {self.tag}", "sku_code": f"T-{secrets.token_hex(4)}", "category": "accessories", "quantity": qty, "unit_price": cost, "gst_percentage": gst,
                                              "created_at": "2026-01-01T00:00:00+00:00", **extra})

    def stock(self, item_id):
        return self.one("inventory_items", item_id)["quantity"]

    def sale(self, lines, by=None, want=200, **extra):
        phone = "9" + "".join(secrets.choice("0123456789") for _ in range(9))
        return self.post("/sales", {"sale_type": "counter", "customer": {"name": f"Cust {self.tag}", "phone": phone, "state": "Tamil Nadu", **extra.pop("customer", {})}, "lines": lines, **extra}, by, want)

    def line(self, item_id, qty=1, price=1500.0, **extra):
        return {"inventory_item_id": item_id, "name": f"Item {self.tag}", "quantity": qty, "unit_price": price, "gst_percentage": 18, **extra}

    def project(self, price=100000.0, gst=5000.0, subsidy=0.0, status="approved", **extra):
        """A priced project straight into the database: `price` is what the customer pays, incl. GST."""
        ce = {"gross_total": price, "payable_total": price, "total_gst": gst, "taxable_total": price - gst, "subsidy": subsidy, "total_cost": price - subsidy, "system_cost": 0, "items_breakdown": [], "manual_costs": []}
        return self.add("projects", **{"customer": {"name": f"Proj {self.tag}", "phone": "9876500001"}, "status": status, "reference_number": f"SCR-{secrets.token_hex(3).upper()}", "cost_estimation": ce,
                                       "created_at": "2026-06-01T06:00:00+00:00", "approved_at": "2026-06-10T06:00:00+00:00", "created_by_name": "Tester", **extra})
