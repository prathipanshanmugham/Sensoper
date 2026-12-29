/* Report columns and figures in words, the same on screen, in the PDF and in Excel. */
import { fmtDate } from '../components/kit/PageBits';
import { money } from '../components/accounts/bits';

const WORDS = { odoo: 'Odoo', dcr: 'DCR', ndcr: 'NDCR', eb: 'EB', gst: 'GST', cgst: 'CGST', sgst: 'SGST', igst: 'IGST', gstin: 'GSTIN', amc: 'AMC', kw: 'kW', kwh: 'units', sku: 'code', pct: '%', ref: 'bill or project', id: 'ID', gross: 'gross' };
const SAY = { in_odoo: 'Odoo number', odoo_amount: 'In Odoo', here: 'Our number', our_amount: 'Here', before_gst: 'Before GST', total: 'Total', for: 'What for', with: 'With', warn_below: 'Warn at', average_hours_to_answer_count: 'Hours to answer', average_hours_to_fix_count: 'Hours to fix', average_stars_count: 'Stars', average_days_count: 'Days on average', average_support_stars_count: 'Support stars', movement_days_count: 'Days looked at',
  kw_finished_count: 'kW finished', distance_km_count: 'Distance (km)', units_made_kwh: 'Units made', units_expected_kwh: 'Units expected', win_rate_pct: 'Won', margin_pct: 'Margin', feedback_rate: 'Gave feedback', renewal_rate: 'Renewed', short_of_lowest_margin_value: 'Short of the lowest margin', sales_before_gst_value: 'Sales before GST', price_before_gst: 'Price before GST', not_entered_yet: 'Not entered, as quoted', not_entered_yet_value: 'Not entered, as quoted', cost_so_far_value: 'Cost entered',
  gst_on_sales_amount: 'GST on sales', gst_on_purchases_amount: 'GST on purchases', difference_amount: 'GST to pay', on_time_pct: 'On time', in_use_pct: 'In use', quotations_per_person_count: 'Quotations per person', done_pct: 'Done', paid_pct: 'Paid', share_pct: 'Share', monthly_rate_pct: 'Interest a month', difference_pct: 'Difference', return_rate_pct: 'Returned',
  response_breach_pct: 'Answered late', resolution_breach_pct: 'Fixed late' };
/** 'low_stock_count' → "Low stock"; 'before_gst' → "Before GST". */
export const heading = (key) => {
  if (SAY[key]) return SAY[key];
  const t = String(key).replace(/_(count|amount|value)$/, '').split('_').map((w) => WORDS[w] || w).join(' ');
  return t.charAt(0).toUpperCase() + t.slice(1);
};
const MONEY = /(^|_)(amount|value|revenue|profit|total|balance|paid|outstanding|overdue_amount|cost|cost_each|spent|billed|collected|taxable|gst|cgst|sgst|igst|before_gst|difference|price|commission|payout|margin|expense|interest_cost|bought_for|worth_now|repair_cost|gst_on_sales|gst_on_purchases|cost_not_known|short_of_the_lowest_margin|running_projects_balance|net_revenue|to_pay_now|held_back|cost_per_lead|won_value|lifetime_business|material|labour|transport|other_costs|not_entered_yet|odoo_amount|our_amount)$/;
const NOT_MONEY = /(_count|_pct|_rate|_kwh|_days|quantity|_qty|units|orders|listings_\w+)$/;
/** What kind of figure a column holds. */
export const kindOf = (key) => (/_pct$|_rate$/.test(key) ? 'pct' : NOT_MONEY.test(key) ? 'number' : MONEY.test(key) ? 'money' : 'plain');
export function show(key, v) {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  if (typeof v === 'number') { const k = kindOf(key); return k === 'pct' ? `${v}%` : k === 'money' ? money(Math.round(v * 100) / 100) : v.toLocaleString('en-IN', { maximumFractionDigits: 2 }); }
  if (typeof v === 'object') return Array.isArray(v) ? v.join(', ') : Object.entries(v).map(([a, b]) => `${a} ${b}`).join(', ');
  if (/^\d{4}-\d\d-\d\d/.test(v)) return fmtDate(v, { day: 'numeric', month: 'short', year: '2-digit' });
  if (/^\d{4}-\d\d$/.test(v)) return new Date(`${v}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'short', year: 'numeric' });
  return ['status', 'category', 'type', 'reason', 'priority', 'movement', 'check_result', 'role'].includes(key) ? (String(v).charAt(0).toUpperCase() + String(v).slice(1)).replace(/_/g, ' ') : v;
}
export const isNumber = (rows, key) => rows.some((r) => typeof r[key] === 'number');
