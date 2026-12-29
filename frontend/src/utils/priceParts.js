/* Who pays what on a project, for the quotation PDFs, the share text and the screens.
 *
 * PM Surya Ghar pays the subsidy into the CUSTOMER's bank account after commissioning, so the customer pays us the whole price
 * and gets the subsidy back. Only for schemes that pay the company (some pump schemes) does the customer pay the rest to us.
 * `price` and `net_cost` come from the server; quotations made before it sent them fall back to the saved estimate. */
const n = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);

export function priceParts(project) {
  const ce = project.cost_estimation || {}, ps = project.custom_fields?.proposed_solution || {};
  const legacy = ce.gross_total == null;
  const gst = n(ce.total_gst), beforeGst = ce.taxable_total ?? (legacy ? n(ce.subtotal) + n(ce.total_margin) : n(ce.gross_total) - gst);
  const price = n(project.price) || n(ce.payable_total) || n(ce.gross_total) || n(ce.total_cost) || n(ps.total_cost);
  const told = project.net_cost != null && n(project.price) > 0 ? n(project.price) - n(project.net_cost) : legacy ? n(project.subsidy_tracking?.eligible_amount) || n(ps.subsidy) : n(ce.subsidy);
  const subsidy = Math.min(Math.max(Math.round(told * 100) / 100, 0), price);
  const toUs = project.subsidy_paid_to === 'company';
  const net = Math.round((price - subsidy) * 100) / 100;
  return { price, subsidy, subsidyToUs: subsidy > 0 && toUs, net, payUs: toUs ? net : price, beforeGst, gst, roundOff: beforeGst > 0 ? Math.round((price - beforeGst - gst) * 100) / 100 : 0 };
}

/** The rows under the items: what is charged, then what the subsidy does to it. `inr` formats, `hi` styles the row that is paid to
 * us; `you` false words it for our own papers. */
export function priceRows(p, inr, hi, you = true) {
  const rows = [], pays = you ? 'YOU PAY' : 'THE CUSTOMER PAYS';
  if (Math.abs(p.roundOff) >= 0.5) rows.push(['Round off', `${p.roundOff > 0 ? '+' : '−'} ${inr(Math.abs(p.roundOff))}`]);
  if (p.subsidyToUs) return [...rows, ['Total price (incl. GST)', inr(p.price)], ['Paid to us by the government (subsidy)', `− ${inr(p.subsidy)}`], hi(pays, inr(p.payUs))];
  rows.push(hi(`${pays} (incl. GST)`, inr(p.price)));
  if (p.subsidy > 0) rows.push([you ? 'Subsidy, paid to your bank account by the government' : 'Subsidy, paid to the customer by the government', `− ${inr(p.subsidy)}`], [you ? 'Your cost after the subsidy' : 'Their cost after the subsidy', inr(p.net)]);
  return rows;
}

/** The first box on the cover. */
export function priceBox(p, inr) {
  if (!p.subsidy) return { label: 'You pay', value: inr(p.price), sub: 'all-inclusive, incl. GST' };
  if (p.subsidyToUs) return { label: 'You pay', value: inr(p.payUs), sub: `the government pays ${inr(p.subsidy)}` };
  return { label: 'Your cost after subsidy', value: inr(p.net), sub: `pay ${inr(p.price)}, get ${inr(p.subsidy)} back` };
}
