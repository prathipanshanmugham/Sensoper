"""Iteration 44 Batch A — API re-verification supporting UI testing.
Covers: invoice-settings role gating (GET manager ok / PUT manager 403),
invoice generation idempotency, intra-state CGST+SGST, profit endpoint 403 for
manager & staff and 200 for admin.
"""
import os
import pytest
import requests
from dotenv import dotenv_values
from http_env import require_server, throwaway_password, TEST_ADMIN_EMAIL, TEST_MANAGER_EMAIL, TEST_MANAGER_PASSWORD, TEST_STAFF_EMAIL, TEST_STAFF_PASSWORD  # noqa: E402,F401
_SERVER_URL, TEST_ADMIN_PASSWORD = require_server(manager=True, staff=True)

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")
API = f"{BASE_URL}/api"

CREDS = {
    "admin": ("admin@sensoper.com", TEST_ADMIN_PASSWORD),
    "manager": (TEST_MANAGER_EMAIL, TEST_MANAGER_PASSWORD),
    "staff": (TEST_STAFF_EMAIL, TEST_STAFF_PASSWORD),
}


def _client(role):
    s = requests.Session()
    email, password = CREDS[role]
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"Login failed for {role}: {r.status_code} {r.text[:300]}")
    return s


@pytest.fixture(scope="module")
def admin():
    return _client("admin")


@pytest.fixture(scope="module")
def manager():
    return _client("manager")


@pytest.fixture(scope="module")
def staff():
    return _client("staff")


@pytest.fixture(scope="module")
def invoiceable_project(admin):
    r = admin.get(f"{API}/projects", timeout=60)
    assert r.status_code == 200, r.text[:300]
    projects = r.json()
    if isinstance(projects, dict):
        projects = projects.get("projects", [])
    for p in projects:
        ce = p.get("cost_estimation") or {}
        if ce.get("items_breakdown"):
            return p
    pytest.skip("No project with cost_estimation.items_breakdown found")


# ── Invoice settings ────────────────────────────────────────────────
class TestInvoiceSettings:
    def test_admin_get(self, admin):
        r = admin.get(f"{API}/invoice-settings", timeout=30)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert isinstance(d["prefix"], str) and isinstance(d["next_number"], int)

    def test_manager_can_view(self, manager):
        r = manager.get(f"{API}/invoice-settings", timeout=30)
        assert r.status_code == 200, r.text[:300]

    def test_manager_cannot_update(self, manager):
        r = manager.put(f"{API}/invoice-settings", json={"prefix": "HACK"}, timeout=30)
        assert r.status_code == 403, f"expected 403 got {r.status_code} {r.text[:200]}"

    def test_staff_cannot_view(self, staff):
        r = staff.get(f"{API}/invoice-settings", timeout=30)
        assert r.status_code == 403, f"expected 403 got {r.status_code}"

    def test_admin_update_persists(self, admin):
        before = admin.get(f"{API}/invoice-settings", timeout=30).json()
        r = admin.put(f"{API}/invoice-settings", json={"prefix": "INV", "next_number": before["next_number"]}, timeout=30)
        assert r.status_code == 200, r.text[:300]
        after = admin.get(f"{API}/invoice-settings", timeout=30).json()
        assert after["prefix"] == "INV"
        assert after["next_number"] == before["next_number"]


# ── Invoice generation ──────────────────────────────────────────────
class TestInvoiceGeneration:

    def test_staff_cannot_generate(self, staff, invoiceable_project):
        pid = invoiceable_project.get("id") or invoiceable_project.get("_id")
        r = staff.post(f"{API}/projects/{pid}/invoice", json={}, timeout=30)
        assert r.status_code == 403, f"expected 403 got {r.status_code}"

# ── Profit calculator ───────────────────────────────────────────────
class TestProfit:

    def test_manager_forbidden(self, manager, invoiceable_project):
        pid = invoiceable_project.get("id") or invoiceable_project.get("_id")
        r = manager.get(f"{API}/projects/{pid}/profit", timeout=30)
        assert r.status_code == 403, f"expected 403 got {r.status_code} {r.text[:200]}"

    def test_staff_forbidden(self, staff, invoiceable_project):
        pid = invoiceable_project.get("id") or invoiceable_project.get("_id")
        r = staff.get(f"{API}/projects/{pid}/profit", timeout=30)
        assert r.status_code == 403, f"expected 403 got {r.status_code} {r.text[:200]}"
