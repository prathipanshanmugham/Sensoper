"""Iter 57 — usability restructure: retired orphan config keys, fast weekly-audit flow (week audit, point status, templates)."""
import os
import uuid

import pytest
import requests
from http_env import require_server, throwaway_password, TEST_ADMIN_EMAIL, TEST_MANAGER_EMAIL, TEST_MANAGER_PASSWORD, TEST_STAFF_EMAIL, TEST_STAFF_PASSWORD  # noqa: E402,F401
_SERVER_URL, TEST_ADMIN_PASSWORD = require_server(manager=False, staff=False)

API = f"{os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')}/api"
TAG = f"TEST57_{uuid.uuid4().hex[:5]}"


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    assert s.post(f"{API}/auth/login", json={"email": "admin@sensoper.com", "password": os.environ.get("TEST_ADMIN_PASSWORD", TEST_ADMIN_PASSWORD)}, timeout=60).status_code == 200
    return s


def test_pricing_config_only_exposes_live_keys(admin):
    cfg = admin.get(f"{API}/catalogue/config", timeout=60).json()
    for k in ("rounding_step", "rounding_mode", "credit_interest_monthly_pct", "string_low_temp_default_c"):
        assert k in cfg
    for k in ("peak_sun_hours_availability", "pump_oversizing_factor", "pump_derating_factor", "diesel_price_per_litre", "discount_rate_pct",
              "panel_area_sqft_per_kwp", "co2_kg_per_kwh_grid", "specific_yield_kwh_per_kwp_day", "history", "active", "gst_pct"):
        assert k not in cfg, f"retired key {k} still exposed"
    # saving still works and calculators/report still read what they need
    r = admin.put(f"{API}/catalogue/config", json={"rounding_step": cfg["rounding_step"], "rounding_mode": cfg["rounding_mode"], "credit_interest_monthly_pct": cfg["credit_interest_monthly_pct"], "string_low_temp_default_c": cfg["string_low_temp_default_c"]}, timeout=60)
    assert r.status_code == 200 and "discount_rate_pct" not in r.json()
    assert admin.post(f"{API}/calculate/quick", json={"system_type": "on-grid", "customer_type": "residential", "monthly_eb_bill": 3000}, timeout=60).status_code == 200
