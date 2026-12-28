/**
 * Iter 44 Phase 3 — Kit Quotation presentation shape test
 *
 * The critical assertion: NO per-item price ever leaks into the presentation
 * data shape that feeds the PDF. All line items should carry name + quantity +
 * specifications ONLY, never `unit_price`.
 *
 * Run with:  node frontend/src/utils/kitQuotationPDF.spec.js
 */
import { buildKitPresentation, roundKitPrice, roundCash } from './kitQuotationPDF.js';

const sampleProject = {
  id: '6a1065cb1b5eace19fe23532',
  customer: { name: 'Test Farmer', address: 'Somewhere', phone: '9998887771' },
  solar_system: { system_type: 'on-grid', system_size_kw: 5 },
  selected_items: [
    { name: 'Adani 550W panel', quantity: 9, unit_price: 15125, margin_percentage: 18, specifications: 'Mono PERC Tier 1' },
    { name: 'Growatt 5kW inverter', quantity: 1, unit_price: 42000, margin_percentage: 15, specifications: 'Dual MPPT' },
    { name: 'SPD 40kA', quantity: 1, unit_price: 2500, margin_percentage: 20, specifications: 'Type-II SPD', addon_group: 'Safety & Protection' },
    { name: 'Wi-Fi datalogger', quantity: 1, unit_price: 5000, margin_percentage: 25, addon_group: 'Monitoring' },
  ],
  manual_costs: [{ description: 'Installation labour', amount: 12000 }],
  subsidy_tracking: { eligible_amount: 78000 },
};
const addonGroups = [
  { name: 'Safety & Protection', description: 'SPDs, extra earthing, fire safety.', show_on_pdf: true, optional_priced_separately: false },
  { name: 'Monitoring', description: 'Wi-Fi datalogger + cloud subscription.', show_on_pdf: true, optional_priced_separately: false },
];
const config = { rounding_step: 100, rounding_mode: 'nearest' };

const pres = buildKitPresentation(sampleProject, config, addonGroups);

// ============ ASSERTIONS ============
let pass = 0, fail = 0;
function assert(cond, msg) {
  if (cond) { console.log('✓', msg); pass++; }
  else { console.error('✗', msg); fail++; }
}

// System line has one aggregate price only
assert(typeof pres.systemLine.price === 'number', 'systemLine.price is a number');
assert(pres.systemLine.price > 0, 'systemLine.price > 0 (had core items + manual)');
assert(!('unit_price' in pres.systemLine), 'systemLine has NO unit_price key');
assert(!JSON.stringify(pres.systemLine).includes('15125'), 'panel unit_price 15125 does not appear in systemLine JSON');
assert(!JSON.stringify(pres.systemLine).includes('42000'), 'inverter unit_price 42000 does not appear in systemLine JSON');

// Inclusions are just strings with qty + name
assert(pres.systemLine.inclusions.every(inc => !inc.match(/₹|\bINR\b|\d{3,},\d{3}/)), 'inclusions strings do NOT contain rupee amounts');

// Add-on groups: 1 lump price per group
assert(pres.addonGroupLines.length === 2, 'two visible addon groups');
pres.addonGroupLines.forEach(g => {
  assert(typeof g.price === 'number', `${g.name} has a single lump price`);
  assert(!JSON.stringify(g).includes('2500'), `${g.name} does not leak SPD unit_price`);
  assert(!JSON.stringify(g).includes('5000'), `${g.name} does not leak datalogger unit_price`);
});

// Rounding
assert(roundKitPrice(96351, 500, 'nearest') === 96500, 'roundKitPrice ₹96,351 → ₹96,500 (nearest 500)');
assert(roundKitPrice(96351, 1000, 'up') === 97000, 'roundKitPrice up to nearest 1000');
assert(roundKitPrice(96351, 5000, 'down') === 95000, 'roundKitPrice down to nearest 5000');

// Totals present
assert(typeof pres.totals.gst === 'number', 'totals.gst is a number');
assert(pres.totals.subsidy === 78000, 'totals.subsidy pulled from subsidy_tracking');
assert(pres.totals.netPayable > 0, 'totals.netPayable computed');
// Iter 52: single cash-rounding rule on the total only
assert(pres.totals.netPayable % 100 === 0, 'netPayable rounded to nearest ₹100 per rounding_step');
assert(roundCash(96351, { rounding_step: 10, rounding_mode: 'up' }) === 96360, 'roundCash up to nearest 10');
assert(roundCash(96351, { rounding_step: 100, rounding_mode: 'down' }) === 96300, 'roundCash down to nearest 100');
assert(roundCash(96351.4, { rounding_step: 1, rounding_mode: 'nearest' }) === 96351, 'roundCash nearest rupee');

// Dec 2026: GST on the selling price, groups kept off the paper still in the price, the panels really chosen named
{
  const one = { price: 119416, cost_estimation: { system_cost: 0, taxable_total: 101200, total_gst: 18216, gross_total: 119416 }, selected_items: [
    { name: 'Panel', quantity: 1, unit_price: 80000, margin_percentage: 10, gst_percentage: 18 }, { name: 'Meter', quantity: 1, unit_price: 12000, margin_percentage: 10, gst_percentage: 18, addon_group: 'Quiet' }] };
  const a = buildKitPresentation(one, { rounding_step: 1 }, [{ name: 'Quiet', show_on_pdf: false }]);
  assert(a.totals.gst === 18216, 'GST is charged on cost + margin');
  assert(a.addonGroupLines.length === 0 && a.systemLine.price === 101200, 'a hidden group stays in the price');
  assert(Math.abs(a.parts.roundOff) < 0.5, 'nothing is left over for a "round off"');
  const sys = { price: 200000, custom_fields: { proposed_solution: { panel_item_id: 'p', inverter_item_id: 'i', panel_count: 6, _quick: { panel_wattage_w: 540 } } }, cost_estimation: { system_cost: 150000, system_gst: 10000, system_lines: { panels: { amount: 90000 }, inverter: { amount: 60000 } } }, selected_items: [{ name: 'MC4 pair', quantity: 4, unit_price: 100 }] };
  const b = buildKitPresentation(sys, {}, [], { p: 'Avada panel', i: 'Asha 3 kW' });
  assert(JSON.stringify(b.systemLine.inclusions) === JSON.stringify(['6 × Avada panel, 540 W each', 'Asha 3 kW', '4 × MC4 pair']), 'the system and the extra items are both listed');
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail === 0 ? 0 : 1);
