"""The solar calculator runs in the browser (frontend/src/utils/solarCalc.js) and on the server (quick_calc.py). A quotation
must not change by where it was worked out: the same inputs go through both here and every number is compared.
Needs node; skipped without it.     cd backend && pytest tests/test_calculator_mirror.py
"""
import json
import os
import random
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from quick_calc import compute_quick, custom_item  # noqa: E402

JS = os.path.join(os.path.dirname(HERE), "frontend", "src", "utils", "solarCalc.js")
CONFIG = {"default_specific_yield": 4.4, "cost_per_kwp": {"on-grid": 55000, "hybrid": 75000, "off-grid": 95000}, "battery_unit_kwh": 5,
          "system_life_years": 25, "panel_degradation_pct_per_year": 0.7, "default_tariff_per_unit": 8, "battery_benchmark_per_kwh": 20000,
          "pm_surya_ghar": {"cap": 78000, "slabs": [{"upto_kw": 1, "amount": 30000}, {"upto_kw": 2, "amount": 60000}, {"upto_kw": 3, "amount": 78000}]}}
SLAB = {"category": "on-grid", "unit": "kw", "gst_pct": 8.9, "active": True, "slabs": [
    {"from_value": 1, "to_value": 3, "rate_per_unit": 70000, "effective_from": "2026-01-01"},
    {"from_value": 3, "to_value": None, "rate_per_unit": 62000, "effective_from": "2026-01-01"}]}


def cases(n=250):
    rnd = random.Random(7)
    pick = rnd.choice
    out = []
    for _ in range(n):
        def item(kind):
            if rnd.random() < 0.25:
                return None
            specs = {"wattage": pick([540, 585, 600])} if kind == "panel" else {"rated_kw": pick([3, 5, 10])} if kind == "inverter" else {"kwh": 5.12, "dod_pct": 80}
            return {"name": pick(["A", "B DCR", "C NDCR", "D"]), "unit_price": pick([12000, 15356.25, 26500, 60000]), "margin_pct": pick([None, 0, 10, 15.5]),
                    "gst_percentage": pick([None, 5, 18]), "specs": specs}
        ov = {}
        if rnd.random() < 0.6:
            ov["system_size_kw"] = pick([1, 1.5, 2, 2.5, 3, 5, 10])
        for k in ("structure", "cabling", "installation"):
            if rnd.random() < 0.7:
                ov[f"{k}_gst_pct"] = pick([5, 18, 18, 55])
            if rnd.random() < 0.7:
                ov[f"{k}_margin_pct"] = pick([0, 10, 25, 24900])
            if rnd.random() < 0.3:
                ov[f"{k}_cost"] = pick([5000, 12345, 40000])
        out.append({"inputs": {
            "system_type": pick(["on-grid", "on-grid", "hybrid", "off-grid"]), "customer_type": pick(["residential", "residential", "commercial"]),
            "monthly_eb_bill": pick([None, 1500, 3000, 9000]), "monthly_eb_units": pick([None, 240, 610, 1500]), "tariff_per_unit": pick([None, 6.5, 9]),
            "billing_cycle": pick(["monthly", "bimonthly"]), "export_rate": pick([None, 3]), "network_charge": pick([None, 1]),
            "network_charge_basis": pick(["per_unit", "per_kw_month"]), "roof_area_sqft": pick([None, None, 350]), "backup_hours": pick([None, 6]),
            "subsidy": pick([0, 30000, 60000, 78000]), "panel_mode": pick(["inventory", "inventory", "custom", "none"]),
            "inverter_mode": pick(["inventory", "inventory", "custom", "none"]), "pricing_mode": pick(["itemised", "itemised", "slab"]), "overrides": ov},
            "panel": item("panel"), "inverter": item("inverter"), "battery": item("battery"), "slab": pick([None, SLAB]),
            "custom": {"name": "Typed", "wattage": 575, "rated_kw": 4, "unit_price": 21000, "gst_percentage": pick([None, 5])}})
    return out


RUNNER = """
import { computeQuick, customItem } from './solarCalc.mjs';
let raw = ''; process.stdin.on('data', d => raw += d).on('end', () => {
  const { config, cases } = JSON.parse(raw);
  console.log(JSON.stringify(cases.map(c => {
    const p = c.inputs.panel_mode === 'custom' ? customItem(c.custom, 'panel') : c.panel;
    const i = c.inputs.inverter_mode === 'custom' ? customItem(c.custom, 'inverter') : c.inverter;
    return computeQuick(c.inputs, config, p, i, c.battery, c.slab);
  })));
});
"""


def same(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        assert set(a) == set(b), f"{path}: {set(a) ^ set(b)}"
        for k in a:
            same(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list) and isinstance(b, list):
        assert len(a) == len(b), f"{path}: {a} / {b}"
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{path}[{i}]")
    elif isinstance(a, bool) or isinstance(b, bool) or a is None or b is None or isinstance(a, str):
        assert a == b, f"{path}: {a!r} / {b!r}"
    else:
        assert abs(a - b) <= max(1e-6, abs(a) * 1e-9), f"{path}: {a} / {b}"


@pytest.mark.skipif(not shutil.which("node"), reason="node isn't installed")
def test_browser_and_server_agree(tmp_path):
    shutil.copy(JS, tmp_path / "solarCalc.mjs")
    (tmp_path / "run.mjs").write_text(RUNNER)
    todo = cases()
    res = subprocess.run(["node", str(tmp_path / "run.mjs")], input=json.dumps({"config": CONFIG, "cases": todo}), capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    drop = {"yearly", "warnings", "pricing_issues"}      # compared separately: rows, and the wording of messages
    for n, (c, js) in enumerate(zip(todo, json.loads(res.stdout))):
        panel = custom_item(c["custom"], "panel") if c["inputs"]["panel_mode"] == "custom" else c["panel"]
        inv = custom_item(c["custom"], "inverter") if c["inputs"]["inverter_mode"] == "custom" else c["inverter"]
        py = compute_quick(c["inputs"], CONFIG, panel, inv, c["battery"], c["slab"])
        same({k: v for k, v in py.items() if k not in drop}, {k: v for k, v in js.items() if k not in drop}, f"case {n}")
        same(py["pricing_issues"], js["pricing_issues"], f"case {n} issues")
        assert [w["field"] for w in py["warnings"]] == [w["field"] for w in js["warnings"]], f"case {n}: {py['warnings']} / {js['warnings']}"
        same(py["yearly"][-1], js["yearly"][-1], f"case {n} year 25")
