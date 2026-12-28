/**
 * Worked examples for the client-side engine. Run:  node frontend/src/utils/solarCalc.spec.js
 * (backend/tests/test_calculator_mirror.py checks that the server's engine gives the same numbers.)
 */
import { computeQuick, customItem, pmSuryaGharReference } from './solarCalc.js';

const config = { default_specific_yield: 4.6, cost_per_kwp: { 'on-grid': 55000, hybrid: 75000, 'off-grid': 95000 },
  system_life_years: 25, panel_degradation_pct_per_year: 0.7, battery_unit_kwh: 5, default_tariff_per_unit: 8,
  pm_surya_ghar: { cap: 78000, slabs: [{ upto_kw: 1, amount: 30000 }, { upto_kw: 2, amount: 60000 }, { upto_kw: 3, amount: 78000 }] } };
const panel540 = { name: 'P540', unit_price: 13500, margin_pct: 15, specs: { wattage: 540 } };
const panel550 = { name: 'P550', unit_price: 15125, margin_pct: 30, specs: { wattage: 550 } };
const inv3 = { name: 'I3', unit_price: 30000, margin_pct: 10, specs: { rated_kw: 3 } };
const inv10 = { name: 'I10', unit_price: 80000, margin_pct: 15, specs: { rated_kw: 10 } };
const inv5h = { name: 'I5H', unit_price: 60000, margin_pct: 15, specs: { rated_kw: 5 } };
const bat5 = { name: 'B5', unit_price: 120000, margin_pct: 10, specs: { kwh: 5.12, dod_pct: 80 } };

let failed = 0;
const eq = (label, got, want) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) failed++; console.log(`${ok ? 'PASS' : 'FAIL'} ${label}: got ${JSON.stringify(got)} want ${JSON.stringify(want)}`); };

const svc = Object.fromEntries(['structure', 'cabling', 'installation'].flatMap(k => [[`${k}_gst_pct`, 18], [`${k}_margin_pct`, 0]]));
const withGst = (it) => ({ ...it, gst_percentage: 12 });
const a = computeQuick({ system_type: 'on-grid', customer_type: 'residential', monthly_eb_bill: 3000, tariff_per_unit: 8, subsidy: 78000, overrides: svc }, config, withGst(panel540), withGst(inv3));
eq('A units', a.monthly_eb_units, 375); eq('A kW', a.system_size_kw, 3); eq('A panels', a.panel_count, 6);
// goods 1,26,150 at 12% = 15,138 and services 66,000 at 18% = 11,880 → GST 27,018; the customer's cost is with GST, after subsidy
eq('A total', a.total_cost, 192150); eq('A GST', a.total_gst, 27018); eq('A price', a.total_incl_gst, 219168);
eq('A net', a.net_cost, 141168); eq('A annual saving', a.annual_saving, 36000); eq('A payback', a.payback_years, 3.9);
eq('A warnings', a.warnings, []);

const b = computeQuick({ system_type: 'on-grid', customer_type: 'commercial', monthly_eb_units: 1500, tariff_per_unit: 9, subsidy: 0, overrides: { system_size_kw: 10 } }, config, panel550, inv10);
eq('B kW auto', b.system_size_kw_auto, 11); eq('B kW', b.system_size_kw, 10); eq('B panels', b.panel_count, 19);
eq('B total', b.total_cost, 685588); eq('B annual saving', b.annual_saving, 151110); eq('B payback', b.payback_years, 4.5); eq('B subsidy ref', b.subsidy_reference, 0);

const c = computeQuick({ system_type: 'hybrid', customer_type: 'residential', monthly_eb_units: 600, tariff_per_unit: 8, backup_hours: 4, subsidy: 78000, overrides: { system_size_kw: 5 } }, config, panel540, inv5h, bat5);
eq('C battery need', c.battery_kwh_needed, 5); eq('C batteries', c.battery_count, 1); eq('C panels', c.panel_count, 10);
eq('C total', c.total_cost, 466250); eq('C net', c.net_cost, 388250); eq('C annual saving', c.annual_saving, 57600); eq('C payback', c.payback_years, 6.7);

const z = computeQuick({ system_type: 'on-grid' }, config);
eq('Empty is zero not NaN', [z.system_size_kw, z.total_cost, z.payback_years], [0, 0, null]);
const roof = computeQuick({ system_type: 'on-grid', monthly_eb_units: 1500, tariff_per_unit: 8, roof_area_sqft: 500 }, config);
eq('Roof cap', [roof.roof_cap_kw, roof.system_size_kw, roof.warnings.length > 0], [5, 5, true]);

// Oct 2026 — bi-monthly bills, feed-in (export) rate and network charge
const d1 = computeQuick({ system_type: 'on-grid', monthly_eb_bill: 3000, tariff_per_unit: 8 }, config, panel540, inv3);
const d2 = computeQuick({ system_type: 'on-grid', monthly_eb_bill: 6000, tariff_per_unit: 8, billing_cycle: 'bimonthly' }, config, panel540, inv3);
eq('Bi-monthly bill = same monthly units', [d2.monthly_eb_units, d2.system_size_kw, d2.monthly_saving], [d1.monthly_eb_units, d1.system_size_kw, d1.monthly_saving]);
eq('Bi-monthly per-bill figures', [d2.bill_units, d2.bill_now_per_period, d2.saving_per_period, d2.period_months], [750, 6000, d1.monthly_saving * 2, 2]);
const e = computeQuick({ system_type: 'on-grid', monthly_eb_units: 300, tariff_per_unit: 8, export_rate: 3, network_charge: 0.5, overrides: { system_size_kw: 5 } }, config, panel540, inv3);
// 5 kW × 4.6 × 365 / 12 = 699.58 units/month → 300 used, 399.58 exported
eq('Export units', e.export_units_monthly, 400);
eq('Saving = 300×8 + 399.58×3 − 699.58×0.5', e.monthly_saving, Math.round(300 * 8 + (5 * 4.6 * 365 / 12 - 300) * 3 - (5 * 4.6 * 365 / 12) * 0.5));
const f = computeQuick({ system_type: 'on-grid', monthly_eb_units: 300, tariff_per_unit: 8, network_charge: 100, network_charge_basis: 'per_kw_month', overrides: { system_size_kw: 3 } }, config, panel540, inv3);
eq('Network per kW per month', f.network_charge_monthly, 300);
const g = computeQuick({ system_type: 'off-grid', monthly_eb_units: 300, tariff_per_unit: 8, export_rate: 3, network_charge: 1, overrides: { system_size_kw: 5 } }, config, panel540, inv3);
eq('Off-grid ignores export & network', [g.export_income_monthly, g.network_charge_monthly], [0, 0]);

// Oct 2026 — panel / inverter optional: typed in (not in Inventory) or not part of this job
const base = { system_type: 'on-grid', monthly_eb_units: 300, tariff_per_unit: 8, overrides: { system_size_kw: 3, ...svc } };
const noInv = computeQuick({ ...base, inverter_mode: 'none' }, config, withGst(panel540), withGst(inv3));
eq('No inverter: line is zero, not benchmarked', [noInv.lines.inverter.amount, noInv.lines.inverter.benchmark, noInv.lines.inverter.excluded], [0, false, true]);
eq('No inverter: no "benchmark" issue', noInv.pricing_issues.some(m => m.startsWith('Inverter')), false);
const noBoth = computeQuick({ ...base, panel_mode: 'none', inverter_mode: 'none' }, config, withGst(panel540), withGst(inv3));
eq('Neither: only services priced', [noBoth.panel_count, noBoth.lines.panels.amount, noBoth.total_cost], [0, 0, noBoth.lines.bos.amount]);
const typed = customItem({ name: 'Growatt 3kW', rated_kw: 3, unit_price: 42000, gst_percentage: 12 }, 'inverter');
const cust = computeQuick({ ...base, inverter_mode: 'custom' }, config, withGst(panel540), typed);
eq('Typed-in inverter priced as entered', [cust.lines.inverter.amount, cust.lines.inverter.custom, cust.lines.inverter.benchmark, cust.lines.inverter.gst_amount], [42000, true, false, 5040]);
eq('Typed-in inverter: no margin issue', cust.pricing_issues.filter(m => m.includes('Growatt')), []);
eq('Typed-in without GST asks for it', computeQuick({ ...base, inverter_mode: 'custom' }, config, withGst(panel540), customItem({ name: 'X', unit_price: 1000 }, 'inverter')).pricing_issues.some(m => m.includes('enter it above')), true);
eq('Typed-in without a price is ignored', customItem({ name: 'X' }, 'panel'), null);

// PM Surya Ghar: per kW, part of a kW in proportion (MNRE guideline examples: 1.5 kW → 45,000, 2.5 kW → 69,000)
eq('Subsidy by size', [0.5, 1, 1.5, 2, 2.5, 3, 6].map(k => pmSuryaGharReference(k, config)), [15000, 30000, 45000, 60000, 69000, 78000, 78000]);
const sub = (extra, panel = withGst(panel540)) => computeQuick({ system_type: 'on-grid', customer_type: 'residential', monthly_eb_units: 300, tariff_per_unit: 8, overrides: { system_size_kw: 2, ...svc }, ...extra }, config, panel, withGst(inv3)).warnings.filter(w => w.field === 'subsidy').map(w => w.message);
eq('Too much subsidy for the size', sub({ subsidy: 78000 })[0].startsWith('PM Surya Ghar pays ₹60,000 for 2 kW'), true);
eq('Right subsidy: no warning', sub({ subsidy: 60000 }), []);
eq('Non-DCR panel with a subsidy', sub({ subsidy: 60000 }, { ...withGst(panel540), name: 'Avada 720 W NDCR' }).length, 1);
eq('Subsidy on a commercial job', sub({ subsidy: 60000, customer_type: 'commercial' }), ['PM Surya Ghar is only for homes. Check this customer gets a subsidy.']);
const wrong = computeQuick({ ...base, overrides: { ...base.overrides, structure_margin_pct: 24900 } }, config, withGst(panel540), withGst(inv3));
eq('An amount typed as a margin % is refused', [wrong.lines.structure.margin_pct, wrong.pricing_issues.some(m => m.startsWith("Structure: margin 24900%"))], [null, true]);

console.log(failed ? `\n${failed} FAILED` : '\nALL PASS');
process.exit(failed ? 1 : 0);
