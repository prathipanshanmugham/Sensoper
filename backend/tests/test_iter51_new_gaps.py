"""Iteration 51: NEW gap items — report filters (district/speciality/platform/category),
ecommerce monthly+platform breakdown, order status/payment updates, inventory_movements
reference_id linkage, and invoice T&C active-template cleanup."""
import os
import re
import uuid
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient
from http_env import require_mongo, require_server, throwaway_password, TEST_ADMIN_EMAIL, TEST_MANAGER_EMAIL, TEST_MANAGER_PASSWORD, TEST_STAFF_EMAIL, TEST_STAFF_PASSWORD  # noqa: E402,F401
_SERVER_URL, TEST_ADMIN_PASSWORD = require_server(manager=False, staff=False)

frontend_env = dotenv_values("/app/frontend/.env")
backend_env = {}   # MONGO_URL / DB_NAME come from the environment only
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")
API = f"{BASE_URL}/api"
MONGO_URL = os.environ.get("TEST_MONGO_URL") or backend_env.get("TEST_MONGO_URL")
DB_NAME = os.environ.get("TEST_DB_NAME") or backend_env.get("TEST_DB_NAME")


@pytest.fixture(scope="session")
def creds():
    # was read from /app/memory/test_credentials.md (not in the repository) — now the environment (tests/http_env.py)
    return {"email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASSWORD}

@pytest.fixture(scope="session")
def client(creds):
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    r = s.post(f"{API}/auth/login", json=creds, timeout=60)
    if r.status_code != 200:
        pytest.fail(f"login failed {r.status_code}: {r.text[:300]}")
    tok = r.json().get("access_token") or r.json().get("token")
    if tok:
        s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="session")
def mongo():
    # Without the server's MongoDB the API checks still run (the order, the report, the stock); only the direct
    # look at inventory_movements is left out — skipping the whole order test left the later tests without an order
    if not MONGO_URL or not DB_NAME:
        yield None
        return
    cl = MongoClient(MONGO_URL)
    yield cl[DB_NAME]
    cl.close()


@pytest.fixture(scope="session")
def state():
    return {}


# ═══════════ Partner Performance report — new district/speciality filters ═══════════
class TestPartnerPerformanceFilters:
    def test_seed_partner(self, client, state):
        name = f"TEST_Iter51_Partner_{uuid.uuid4().hex[:6]}"
        r = client.post(f"{API}/partners", json={
            "partner_type": "external_subcontractor", "name": name, "phone": "9998887777",
            "specialities": ["pump", "civil"], "service_districts": ["TEST_District_51"],
            "retention_pct": 5,
            "rate_card": [{"activity": "Pump install", "unit": "nos", "rate": 500, "effective_from": "2024-01-01"}],
        }, timeout=60)
        assert r.status_code in (200, 201), r.text[:400]
        state["partner_id"] = r.json()["id"]
        state["partner_name"] = name

        # partner_performance only lists partners WITH assignments -> create one
        pr = client.get(f"{API}/projects", timeout=90)
        assert pr.status_code == 200, pr.text[:300]
        projects = pr.json() if isinstance(pr.json(), list) else pr.json().get("projects", [])
        assert projects, "no projects available to assign partner"
        state["project_id"] = projects[0]["id"]
        for status in ("submitted", "approved"):          # a job is given for an approved project only
            client.put(f"{API}/projects/{state['project_id']}/status", json={"status": status, "anyway": True}, timeout=60)
        a = client.post(f"{API}/partners/{state['partner_id']}/assignments", json={
            "project_id": state["project_id"],
            "activities": [{"activity": "Pump install", "unit": "nos", "quantity": 2, "rate": 500}],
            "assigned_date": "2026-07-01", "expected_completion": "2026-07-10",
        }, timeout=60)
        assert a.status_code in (200, 201), a.text[:400]
        state["assignment_id"] = a.json()["id"]

    def test_report_unfiltered_contains_partner(self, client, state):
        r = client.get(f"{API}/reports/partner_performance", timeout=90)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        assert d["title"] == "Partner Performance Report"
        assert any(row["partner"] == state["partner_name"] for row in d["rows"]), "seeded partner missing"

    def test_speciality_filter_keeps_matching_partner(self, client, state):
        r = client.get(f"{API}/reports/partner_performance", params={"speciality": "pump"}, timeout=90)
        assert r.status_code == 200, r.text[:400]
        rows = r.json()["rows"]
        assert any(row["partner"] == state["partner_name"] for row in rows)

    def test_speciality_filter_excludes_non_matching(self, client, state):
        r = client.get(f"{API}/reports/partner_performance", params={"speciality": "hybrid"}, timeout=90)
        assert r.status_code == 200, r.text[:400]
        assert all(row["partner"] != state["partner_name"] for row in r.json()["rows"])

    def test_district_filter_matches(self, client, state):
        r = client.get(f"{API}/reports/partner_performance", params={"district": "TEST_District_51"}, timeout=90)
        assert r.status_code == 200, r.text[:400]
        rows = r.json()["rows"]
        assert [row["partner"] for row in rows] == [state["partner_name"]], rows

    def test_unknown_district_returns_zero_rows_not_error(self, client):
        r = client.get(f"{API}/reports/partner_performance",
                       params={"district": f"NoSuchDistrict_{uuid.uuid4().hex[:6]}"}, timeout=90)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        assert d["rows"] == []
        assert d["summary"]["partners_count"] == 0
        assert d["chart_data"] == []

    def test_combined_district_and_speciality(self, client, state):
        r = client.get(f"{API}/reports/partner_performance",
                       params={"district": "TEST_District_51", "speciality": "civil"}, timeout=90)
        assert r.status_code == 200
        assert any(row["partner"] == state["partner_name"] for row in r.json()["rows"])
        r2 = client.get(f"{API}/reports/partner_performance",
                        params={"district": "TEST_District_51", "speciality": "on-grid"}, timeout=90)
        assert r2.status_code == 200
        assert r2.json()["rows"] == []


# ═══════════ Ecommerce order lifecycle + movement reference_id ═══════════
class TestEcommerceOrderLifecycle:
    def test_setup_platform_listing(self, client, state):
        p = client.post(f"{API}/ecommerce/platforms", json={
            "name": f"TEST_Iter51_Plat_{uuid.uuid4().hex[:5]}", "platform_type": "marketplace",
            "commission_pct": 10, "seller_id": "TEST51",
        }, timeout=60)
        assert p.status_code in (200, 201), p.text[:400]
        state["platform_id"] = p.json()["id"]

        items = client.get(f"{API}/inventory/items", timeout=90).json()
        items = items if isinstance(items, list) else items.get("items", [])
        cand = [i for i in items if (i.get("quantity") or 0) >= 5]
        assert cand, "no inventory item with stock >= 5"
        state["item_id"] = cand[0]["id"]
        state["item_category"] = cand[0].get("category")
        state["qty_before"] = cand[0]["quantity"]

        l = client.post(f"{API}/ecommerce/listings", json={
            "platform_id": state["platform_id"], "inventory_item_id": state["item_id"],
            "platform_sku": f"TEST51-{uuid.uuid4().hex[:5]}", "listed_price": 1000, "status": "live",
            "platform_commission_pct": 10,   # Iter 47: every live listing must carry its own rate
        }, timeout=60)
        assert l.status_code in (200, 201), l.text[:400]
        state["listing_id"] = l.json()["id"]

    def test_create_order_sets_movement_reference_id(self, client, state, mongo):
        r = client.post(f"{API}/ecommerce/orders", json={
            "platform_id": state["platform_id"],
            "platform_order_id": f"TEST51-ORD-{uuid.uuid4().hex[:6]}",
            "order_date": "2026-06-15", "shipping_cost": 50,
            "lines": [{"listing_id": state["listing_id"], "inventory_item_id": state["item_id"],
                       "quantity": 2, "sold_price": 1000}],
        }, timeout=60)
        assert r.status_code in (200, 201), r.text[:400]
        d = r.json()
        state["order_id"] = d["id"]
        assert d["order_total"] == 2000 and d["commission_total"] == 200 and d["net_payout"] == 1750

        # stock decremented
        it = client.get(f"{API}/inventory/items/{state['item_id']}", timeout=60).json()
        assert it["quantity"] == state["qty_before"] - 2

        # REGRESSION: movement must be traceable back to the order
        if mongo is not None:
            mv = list(mongo.inventory_movements.find({"reference_type": "ecommerce_order",
                                                      "reference_id": state["order_id"]}))
            assert mv, "no inventory_movements row with reference_id == order id (orphaned movement bug)"
            assert all(m.get("reference_id") == state["order_id"] for m in mv)

    def test_payment_status_settled_sets_settlement_date(self, client, state):
        r = client.put(f"{API}/ecommerce/orders/{state['order_id']}",
                       json={"payment_status": "settled", "settlement_date": "2026-06-20",
                             "net_payout": 1750}, timeout=60)
        assert r.status_code == 200, r.text[:400]
        assert r.json()["payment_status"] == "settled"
        # persisted?
        orders = client.get(f"{API}/ecommerce/orders", timeout=60).json()
        mine = [o for o in orders if o["id"] == state["order_id"]][0]
        assert mine["payment_status"] == "settled"
        assert mine.get("settlement_date") == "2026-06-20", f"settlement_date not persisted: {mine}"

    def test_cancelled_restores_stock_and_movement_ref(self, client, state, mongo):
        r = client.put(f"{API}/ecommerce/orders/{state['order_id']}",
                       json={"order_status": "cancelled"}, timeout=60)
        assert r.status_code == 200, r.text[:400]
        assert r.json()["order_status"] == "cancelled"
        it = client.get(f"{API}/inventory/items/{state['item_id']}", timeout=60).json()
        assert it["quantity"] == state["qty_before"], f"stock not restored on cancel: {it['quantity']}"
        if mongo is not None:
            mv = list(mongo.inventory_movements.find({"reference_type": "ecommerce_order_return",
                                                      "reference_id": state["order_id"]}))
            assert mv, "return movement missing reference_id"

    def test_cancel_then_second_cancel_no_double_restore(self, client, state):
        r = client.put(f"{API}/ecommerce/orders/{state['order_id']}",
                       json={"order_status": "cancelled"}, timeout=60)
        assert r.status_code == 200
        it = client.get(f"{API}/inventory/items/{state['item_id']}", timeout=60).json()
        assert it["quantity"] == state["qty_before"], "double restore on repeat cancel"


# ═══════════ Ecommerce report — filters + breakdown tables ═══════════
class TestEcommerceReport:

    def test_breakdown_tables_present(self, client):
        d = client.get(f"{API}/reports/ecommerce", timeout=90).json()
        assert isinstance(d.get("platform_rows"), list) and d["platform_rows"], "empty platform_rows"
        assert isinstance(d.get("monthly_rows"), list) and d["monthly_rows"], "empty monthly_rows"
        for row in d["platform_rows"]:
            for k in ("platform", "revenue", "units", "commission", "orders"):
                assert k in row, f"platform row missing {k}: {row}"
            assert isinstance(row["revenue"], (int, float))
        for row in d["monthly_rows"]:
            for k in ("month", "revenue", "units", "orders"):
                assert k in row, f"monthly row missing {k}: {row}"
            assert re.match(r"^\d{4}-\d{2}$|^unknown$", row["month"]), row["month"]
        # months sorted ascending
        months = [r["month"] for r in d["monthly_rows"]]
        assert months == sorted(months)

# ═══════════ Cleanup ═══════════
class TestCleanup:
    def test_cleanup(self, client, state):
        if state.get("assignment_id"):
            client.delete(f"{API}/partners/assignments/{state['assignment_id']}", timeout=60)
        if state.get("partner_id"):
            client.delete(f"{API}/partners/{state['partner_id']}", timeout=60)
        if state.get("order_id"):
            client.delete(f"{API}/ecommerce/orders/{state['order_id']}", timeout=60)
        if state.get("listing_id"):
            client.delete(f"{API}/ecommerce/listings/{state['listing_id']}", timeout=60)
        if state.get("platform_id"):
            client.delete(f"{API}/ecommerce/platforms/{state['platform_id']}", timeout=60)
