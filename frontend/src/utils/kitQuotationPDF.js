/**
 * Kit Quotation PDF (Iter 44 Phase 3 — Change 4)
 *
 * Lump-sum customer-facing quotation. Renders:
 *   - System as ONE priced line: "5 kW On-Grid Solar Power Plant .... ₹2,50,000"
 *   - Inclusions list with specifications but NO per-item prices
 *   - Add-on groups as separate lump-sum lines with their inclusions and one price
 *   - Totals: system total, add-ons total, GST, subsidy, net payable
 *
 * CRITICAL: Per-item unit_price values MUST NOT appear anywhere in the PDF
 * text layer. This module builds the document from a separate `presentation`
 * data shape rather than hiding a column — the raw project.selected_items
 * array is never passed to jsPDF.
 */
import autoTable from 'jspdf-autotable';
import { parseTermsHtml } from './termsParser';
import { loadTermsFont } from './pdfFont';
import { createBrandDoc, drawHeader, drawFooters, drawCoverPage, drawWhyUs, drawComparisonChart, drawFinancing, drawCTA, ensureSpace, headsLikeColumns, sectionTitle, inr, inrCompact, fmtDate, INK, MUTED, LINE, PAPER } from './pdfBrand';
import { priceBox, priceParts, priceRows } from './priceParts';
import { deriveSalesNumbers } from './detailedQuotationPDF';

/**
 * Round a number to nearest step per admin config
 * @param {number} val
 * @param {number} step - e.g., 500, 1000, 5000
 * @param {'nearest'|'up'|'down'} mode
 */
/** Iter 52: single cash-rounding rule for totals (step 1/10/100 × nearest/up/down). */
export function roundCash(value, config = {}) {
  const step = Number(config.rounding_step) || 1;
  const mode = config.rounding_mode || 'nearest';
  if (mode === 'up') return Math.ceil(value / step) * step;
  if (mode === 'down') return Math.floor(value / step) * step;
  return Math.round(value / step) * step;
}

export function roundKitPrice(val, step = 500, mode = 'nearest') {
  if (!val || step <= 0) return Math.round(val || 0);
  if (mode === 'up') return Math.ceil(val / step) * step;
  if (mode === 'down') return Math.floor(val / step) * step;
  return Math.round(val / step) * step;
}

/**
 * Build the presentation shape for a Kit Quotation.
 *
 * @param {object} project - project doc from /api/projects/{id}
 * @param {object} config  - { rounding_step, rounding_mode } (Iter 52: no blanket GST%)
 * @param {Array}  addonGroups - from /api/catalogue/addon-groups
 * @returns {{ systemLine, addonGroupLines, totals, meta }}
 */
export function buildKitPresentation(project, config = {}, addonGroups = [], names = {}) {
  const kwp = project.solar_system?.system_size_kw
    || project.custom_fields?.proposed_solution?.system_size_kw
    || 0;
  const sysType = project.solar_system?.system_type || 'on-grid';
  // Iter 52: no blanket GST% and no kit rounding — every line carries its own GST%, one cash-rounding rule on the total
  const step = config.rounding_step || 1;
  const mode = config.rounding_mode || 'nearest';
  const pricingIssues = [...(project.cost_estimation?.pricing_issues || [])];

  const items = project.selected_items || [];
  const groupMap = {};                                 // group_name → { items, subtotal, price }
  let systemSubtotal = 0;                              // core items (no addon_group)
  let systemGst = 0;
  const systemInclusions = [];

  items.forEach(it => {
    const line = (it.unit_price || 0) * (it.quantity || 1);
    const withMargin = line * (1 + (it.margin_percentage || 0) / 100);
    const gst = withMargin * ((it.gst_percentage || 0) / 100);          // on what the customer pays for the line, as the server does
    const shown = it.addon_group && addonGroups.find((g) => g.name === it.addon_group)?.show_on_pdf !== false;
    if (!shown) {          // a group kept off the paper is still in the price, so it counts with the system
      systemSubtotal += withMargin;
      systemGst += gst;
      systemInclusions.push(`${it.quantity || 1} × ${it.name}${it.specifications ? ` — ${it.specifications}` : ''}`);
    } else {
      const g = groupMap[it.addon_group] || { items: [], subtotal: 0, gst: 0 };
      g.items.push(`${it.quantity || 1} × ${it.name}${it.specifications ? ` — ${it.specifications}` : ''}`);
      g.subtotal += withMargin;
      g.gst += gst;
      groupMap[it.addon_group] = g;
    }
  });

  // Other priced lines (each with own margin & GST) go into the system
  (project.manual_costs || []).forEach(c => {
    const amt = c.amount || 0;
    const m = amt * ((c.margin_pct || 0) / 100);
    systemSubtotal += amt + m;
    systemGst += (amt + m) * ((c.gst_pct || 0) / 100);
  });
  // Iter 51: the calculator's base system (panels + inverter + battery + structure/cabling/installation) IS the kit
  const baseSystemCost = parseFloat(project.cost_estimation?.system_cost ?? project.custom_fields?.proposed_solution?.total_cost) || 0;
  const baseSystemGst = parseFloat(project.cost_estimation?.system_gst ?? project.custom_fields?.proposed_solution?._quick?.total_gst) || 0;
  systemSubtotal += baseSystemCost;
  systemGst += baseSystemGst;
  if (baseSystemCost > 0 && baseSystemGst === 0) pricingIssues.push('The system’s GST is missing. Run the solar calculator again.');
  const included = [...(baseSystemCost > 0 ? systemInclusionsOf(project, names) : []), ...systemInclusions];

  const systemPrice = Math.round(systemSubtotal);

  const systemLine = {
    name: `${kwp} kWp ${sysTypeLabel(sysType)} Solar Power Plant`,
    price: systemPrice,
    inclusions: included.length ? included : defaultInclusions(sysType, kwp),
  };

  const addonGroupLines = Object.entries(groupMap).map(([groupName, g]) => {
    const meta = addonGroups.find(ag => ag.name === groupName) || {};
    return {
      name: groupName,
      description: meta.description || '',
      price: Math.round(g.subtotal),
      gst: g.gst,
      inclusions: g.items,
    };
  });

  // everything on the project is in its price: "optional" groups were left out of the sum here and came back as a "round off"
  const addonsTotal = addonGroupLines.reduce((s, g) => s + g.price, 0);

  const subtotal = systemPrice + addonsTotal;
  // GST = sum of every line's own GST (system lines + add-on lines) — no composite rate
  const addonsGst = addonGroupLines.reduce((s, g) => s + (g.gst || 0), 0);
  const gst = Math.round(systemGst + addonsGst);
  const gstPct = subtotal > 0 ? Math.round(gst / subtotal * 1000) / 10 : 0;   // effective rate, display only
  const subsidy = project.cost_estimation?.subsidy ?? (project.subsidy_tracking?.eligible_amount || parseFloat(project.custom_fields?.proposed_solution?.subsidy) || 0);
  const netExact = subtotal + gst - subsidy;
  const netPayable = roundCash(netExact, { rounding_step: step, rounding_mode: mode });
  // the price on the project is the price on every paper; only an unsaved draft is added up here
  const parts = project.price > 0 ? { ...priceParts(project), roundOff: Math.round((project.price - subtotal - gst) * 100) / 100 }
    : priceParts({ ...project, price: roundCash(subtotal + gst, { rounding_step: step, rounding_mode: mode }), net_cost: undefined, cost_estimation: { gross_total: subtotal + gst, taxable_total: subtotal, total_gst: gst, subsidy } });

  return {
    systemLine,
    addonGroupLines,
    parts,
    totals: { subtotal, gst, gstPct, subsidy, netPayable, netExact, roundOff: netPayable - netExact, addonsTotal, systemPrice },
    meta: { kwp, sysType, step, mode, pricingIssues },
  };
}

function sysTypeLabel(s) {
  const map = { 'on-grid': 'On-Grid', 'off-grid': 'Off-Grid', 'hybrid': 'Hybrid', 'solar-pump': 'Solar Pump' };
  return map[s] || 'Solar';
}

/**
 * Iter 44 Change 4 — Sales-side breakdown for the Kit Price Explainer modal.
 * Mirrors the customer presentation but keeps every raw price, margin and
 * rounding step visible. NEVER pipe this into the PDF generator.
 */
export function buildKitSalesBreakdown(project, config = {}, addonGroups = []) {
  const items = project.selected_items || [];
  const manualCosts = project.manual_costs || [];
  const step = config.rounding_step || 1;
  const mode = config.rounding_mode || 'nearest';

  const coreLines = [];
  let linesGst = 0;
  const groupMap = {};
  let coreSubtotal = 0, coreWithMargin = 0;

  items.forEach(it => {
    const qty = it.quantity || 1;
    const rawLine = (it.unit_price || 0) * qty;
    const marginPct = it.margin_percentage ?? null;
    const gstPctLine = it.gst_percentage ?? null;
    const lineWithMargin = rawLine * (1 + (marginPct || 0) / 100);
    const lineGst = lineWithMargin * ((gstPctLine || 0) / 100);
    linesGst += lineGst;
    const entry = {
      name: it.name, qty,
      unit_price: it.unit_price || 0,
      line_cost: rawLine,
      margin_pct: marginPct,
      gst_pct: gstPctLine,
      gst_amount: lineGst,
      line_with_margin: lineWithMargin,
      specifications: it.specifications || '',
      addon_group: it.addon_group || null,
      missing: marginPct === null || gstPctLine === null,
    };
    if (!it.addon_group) {
      coreLines.push(entry);
      coreSubtotal += rawLine;
      coreWithMargin += lineWithMargin;
    } else {
      const g = groupMap[it.addon_group] || { name: it.addon_group, lines: [], subtotal: 0, withMargin: 0 };
      g.lines.push(entry);
      g.subtotal += rawLine;
      g.withMargin += lineWithMargin;
      groupMap[it.addon_group] = g;
    }
  });

  manualCosts.forEach(c => {
    const amt = c.amount || 0;
    const m = amt * ((c.margin_pct || 0) / 100);
    const g = (amt + m) * ((c.gst_pct || 0) / 100);
    linesGst += g;
    coreLines.push({
      name: c.description || 'Other line', qty: 1,
      unit_price: amt, line_cost: amt,
      margin_pct: c.margin_pct ?? null, gst_pct: c.gst_pct ?? null, gst_amount: g,
      line_with_margin: amt + m,
      specifications: c.notes || '', is_manual: true,
      missing: c.margin_pct == null || c.gst_pct == null,
    });
    coreSubtotal += amt;
    coreWithMargin += amt + m;
  });

  // Base system from the calculator — one row per priced line (panels / inverter / battery / structure / cabling / installation)
  const ce = project.cost_estimation || {};
  const sysLines = ce.system_lines || project.custom_fields?.proposed_solution?._quick?.lines || {};
  const SYS_LABELS = { panels: 'Solar panels', inverter: 'Inverter', battery: 'Battery', structure: 'Mounting structure', cabling: 'Cabling & electrical', installation: 'Installation & commissioning' };
  const systemLines = Object.entries(SYS_LABELS).filter(([k]) => sysLines[k] && sysLines[k].amount > 0).map(([k, label]) => {
    const l = sysLines[k];
    const withMargin = l.amount || 0;
    const marginPct = l.margin_pct ?? null;
    const cost = l.cost != null ? l.cost : (marginPct != null ? withMargin / (1 + marginPct / 100) : withMargin);
    return { key: k, name: label, qty: k === 'panels' && project.custom_fields?.proposed_solution?.panel_count ? project.custom_fields.proposed_solution.panel_count : 1,
      unit_price: l.unit_price ?? cost, line_cost: cost, margin_pct: marginPct, gst_pct: l.gst_pct ?? null, gst_amount: l.gst_amount || 0,
      line_with_margin: withMargin, benchmark: !!l.benchmark, missing: !l.benchmark && (marginPct === null || l.gst_pct == null) };
  });
  const systemCost = systemLines.reduce((s, l) => s + l.line_cost, 0);
  const systemWithMargin = parseFloat(ce.system_cost ?? project.custom_fields?.proposed_solution?.total_cost) || systemLines.reduce((s, l) => s + l.line_with_margin, 0);
  const systemGst = parseFloat(ce.system_gst ?? project.custom_fields?.proposed_solution?._quick?.total_gst) || 0;

  const coreRounded = coreWithMargin;
  const groups = Object.values(groupMap).map(g => {
    const meta = addonGroups.find(ag => ag.name === g.name) || {};
    const rounded = g.withMargin;
    return {
      ...g, rounded, roundingDelta: 0,
      show_on_pdf: meta.show_on_pdf !== false,
      description: meta.description || '',
    };
  });

  const groupsRawCost = groups.reduce((s, g) => s + g.subtotal, 0);
  const groupsWithMargin = groups.reduce((s, g) => s + g.withMargin, 0);
  const groupsRounded = groups.reduce((s, g) => s + g.rounded, 0);

  const rawCost = systemCost + coreSubtotal + groupsRawCost;
  const rawWithMargin = systemWithMargin + coreWithMargin + groupsWithMargin;
  const roundedTotal = systemWithMargin + coreRounded + groupsRounded;
  const gst = Math.round(systemGst + linesGst);
  const gstPct = roundedTotal > 0 ? Math.round(gst / roundedTotal * 1000) / 10 : 0;
  const subsidy = ce.subsidy ?? (project.subsidy_tracking?.eligible_amount || parseFloat(project.custom_fields?.proposed_solution?.subsidy) || 0);
  const netExact = roundedTotal + gst - subsidy;
  const netPayable = roundCash(netExact, { rounding_step: step, rounding_mode: mode });
  const roundingImpact = netPayable - netExact;
  const netMarginRupees = rawWithMargin - rawCost;
  const netMarginPct = rawCost > 0 ? (netMarginRupees / rawCost * 100) : 0;
  const missingLines = [...systemLines, ...coreLines, ...groups.flatMap(g => g.lines)].filter(l => l.missing).map(l => l.name);

  return {
    system: { lines: systemLines, cost: systemCost, withMargin: systemWithMargin, gst: systemGst },
    core: { lines: coreLines, subtotal: coreSubtotal, withMargin: coreWithMargin, rounded: coreRounded, roundingDelta: 0 },
    groups,
    totals: {
      rawCost, rawWithMargin, roundedTotal, gst, subsidy, netExact, netPayable,
      roundingImpact, netMarginRupees, netMarginPct, gstPct,
    },
    config: { step, mode, gstPct },
    pricingIssues: ce.pricing_issues || [],
    missingLines,
  };
}



/** The system the calculator priced, in words: the panels and inverter really chosen (the paper said "550 Wp Mono PERC" whatever was quoted). */
function systemInclusionsOf(project, names) {
  const ps = project.custom_fields?.proposed_solution || {}, q = ps._quick || {}, lines = project.cost_estimation?.system_lines || q.lines || {};
  const priced = (k) => lines[k]?.amount > 0;
  const name = (k) => (ps[`${k}_mode`] === 'custom' ? ps[`${k}_custom`]?.name : names[ps[`${k}_item_id`]]) || '';
  const panels = ps.panel_count || q.panel_count, watt = q.panel_wattage_w, rated = q.inverter_rated_kw;
  const out = [];
  if (priced('panels') && ps.panel_mode !== 'none') out.push(`${panels ? `${panels} × ` : ''}${name('panel') || 'Solar panels'}${watt && !name('panel').includes(String(watt)) ? `, ${watt} W each` : ''}`);
  if (priced('inverter') && ps.inverter_mode !== 'none') out.push(name('inverter') || `Inverter${rated ? `, ${rated} kW` : ''}`);
  if (priced('battery')) out.push(`${q.battery_count > 1 ? `${q.battery_count} × ` : ''}${name('battery') || 'Battery'}`);
  if (priced('structure')) out.push('Galvanised mounting structure');
  if (priced('cabling')) out.push('DC and AC cables, DCDB, ACDB, earthing and lightning arrester');
  if (priced('installation')) out.push('Installation, testing and commissioning');
  return out;
}

function defaultInclusions(sysType, kwp) {
  const panels = Math.max(1, Math.ceil(kwp * 1000 / 550));
  const common = [
    `About ${panels} solar panels for ${kwp} kW`,
    `An inverter of the right size`,
    `Galvanised mounting structure`,
    `DC and AC cables, DCDB, ACDB, earthing and lightning arrester`,
    `Installation, testing and commissioning`,
  ];
  if (sysType === 'on-grid') common.push('Help with the net-metering application');
  if (sysType === 'off-grid' || sysType === 'hybrid') common.push('LiFePO4 / Tubular battery bank with charge controller');
  if (sysType === 'solar-pump') common.push('MPPT solar pump controller with dry-run protection');
  return common;
}

/**
 * Generate the Kit Quotation PDF (Iteration 48 — sales rebuild on the shared brand system).
 * Per-item prices never enter this function: only the `presentation` shape does.
 *
 * @param {object} extra - { stats, apiUrl } — real cumulative company figures for "Why us"
 */
export async function generateKitQuotationPDF(project, companyProfile, config, addonGroups, terms, extra = {}) {
  const pres = buildKitPresentation(project, config, addonGroups, extra.inventoryNames);
  const cp = companyProfile || {};
  const { doc, ctx } = await createBrandDoc(cp, extra.apiUrl || process.env.REACT_APP_BACKEND_URL);
  const { FONT, m, contentW, W, p } = ctx;
  const n = deriveSalesNumbers(project);
  const cust = project.customer || {};
  const first = (cust.name || 'your').split(' ')[0];
  const refNo = project.reference_number || `SC/${project.id?.slice(-6).toUpperCase() || 'DRAFT'}`;
  const netPay = Math.max(pres.parts.net, 0);          // what it costs them in the end; pres.parts.payUs is what they pay us
  const payback = n.annualSaving > 0 ? (netPay > 0 ? Math.round(netPay / n.annualSaving * 10) / 10 : 0) : null;
  const hasSavings = n.monthlySaving > 0;

  // Comparison series must use THIS document's price, not the calculator's estimate
  const yearly = []; let cumWithout = 0, cumWith = netPay, lifetime = 0;
  if (n.monthlyBillNow > 0 && n.annualSaving > 0) for (let y = 1; y <= 25; y++) { const s = n.annualSaving * 0.993 ** (y - 1); lifetime += s; cumWithout += n.monthlyBillNow * 12; cumWith += Math.max(n.monthlyBillNow * 12 - s, 0); yearly.push({ year: y, without_solar: Math.round(cumWithout), with_solar: Math.round(cumWith) }); }

  // 1. Cover
  drawCoverPage(doc, ctx, {
    docTitle: 'Kit Quotation', refNo, date: fmtDate(), validTill: fmtDate(new Date(Date.now() + 30 * 864e5)), customer: cust,
    headline: hasSavings ? `Cut ${first}'s electricity bill by ${inr(n.monthlySaving)} every month.` : `${pres.systemLine.name} for ${first}.`,
    subhead: [pres.systemLine.name, pres.systemLine.inclusions.length ? `${pres.systemLine.inclusions.length} inclusions, one price` : null, payback ? `pays for itself in ${payback} years` : null].filter(Boolean).join('  ·  '),
    boxes: hasSavings
      ? [priceBox(pres.parts, inr),
         { label: 'You save', value: `${inr(n.monthlySaving)}/mo`, sub: `${inr(n.annualSaving)} every year` },
         { label: 'Payback', value: payback == null ? '—' : payback === 0 ? 'Day one' : `${payback} yrs`, sub: payback == null ? '' : payback === 0 ? 'fully covered by subsidy' : `then ${Math.max(25 - Math.ceil(payback), 0)} more years of near-free power` }]
      : [priceBox(pres.parts, inr),
         { label: 'System', value: `${pres.meta.kwp} kW`, sub: sysTypeLabel(pres.meta.sysType) },
         { label: 'GST included', value: inr(pres.totals.gst), sub: 'per line, as applicable' }],
    strip: [lifetime > 0 && { value: inrCompact(lifetime), label: '25-year savings' }, n.annualGen > 0 && { value: `${Math.round(n.annualGen).toLocaleString('en-IN')} units`, label: 'generated every year' }, cp.warranty_headline && { value: cp.warranty_headline.split(' ').slice(0, 2).join(' '), label: cp.warranty_headline.split(' ').slice(2).join(' ') }].filter(Boolean),
    preparedBy: project.created_by_name ? `${project.created_by_name}, Solar Consultant` : null,
  });

  // 2. Why us · comparison · financing (each auto-hides without data)
  doc.addPage(); drawHeader(doc, ctx, 'Kit Quotation'); let y = 44; const y0 = y;
  y = drawWhyUs(doc, ctx, y, { stats: extra.stats, certifications: cp.certifications || [], warrantyHeadline: cp.warranty_headline });
  y = drawComparisonChart(doc, ctx, y, yearly, { netCost: netPay, lifetimeSavings: Math.round(lifetime) });
  y = drawFinancing(doc, ctx, y, cp.financing_options);
  if (y === y0) { doc.deletePage(doc.getNumberOfPages()); doc.addPage(); drawHeader(doc, ctx, 'Kit Quotation'); y = 44; }

  // 3. The system — one line, one price
  y = ensureSpace(doc, ctx, y, 60);
  y = sectionTitle(doc, ctx, y, 'Your solar kit', 'One complete system, one price');
  autoTable(doc, { startY: y, margin: { left: m, right: m }, theme: 'grid', styles: { font: FONT, fontSize: 11, cellPadding: 4, textColor: INK, lineColor: LINE, lineWidth: 0.3 },
    headStyles: { fillColor: INK, textColor: [255, 255, 255], fontStyle: 'bold' }, columnStyles: { 0: { cellWidth: 'auto' }, 1: { cellWidth: 50, halign: 'right', fontStyle: 'bold' } },
    head: [['System', 'Price']], didParseCell: headsLikeColumns({ 1: { halign: 'right' } }), body: [[pres.systemLine.name, inr(pres.systemLine.price)]] });
  y = doc.lastAutoTable.finalY + 4;
  doc.setFont(FONT, 'bold'); doc.setFontSize(8); doc.setTextColor(...MUTED); doc.text('WHAT\'S INCLUDED', m, y); y += 5;
  doc.setFont(FONT, 'normal'); doc.setFontSize(9); doc.setTextColor(...INK);
  pres.systemLine.inclusions.forEach(inc => { y = ensureSpace(doc, ctx, y, 8, 'Kit Quotation'); doc.setFillColor(...p); doc.circle(m + 1.5, y - 1.3, 1.1, 'F'); const ls = doc.splitTextToSize(inc, contentW - 6); doc.text(ls, m + 5, y); y += ls.length * 4.6; });
  y += 4;

  // 4. Add-on groups
  pres.addonGroupLines.forEach(g => {
    y = ensureSpace(doc, ctx, y, 30, 'Kit Quotation');
    autoTable(doc, { startY: y, margin: { left: m, right: m }, theme: 'grid', styles: { font: FONT, fontSize: 10, cellPadding: 3.2, textColor: INK, lineColor: LINE, lineWidth: 0.3 },
      headStyles: { fillColor: PAPER, textColor: INK, fontStyle: 'bold' }, columnStyles: { 0: { cellWidth: 'auto' }, 1: { cellWidth: 62, halign: 'right', fontStyle: 'bold' } },
      head: [[`Also included: ${g.name}`, inr(g.price)]], body: [] });
    y = doc.lastAutoTable.finalY + 3;
    if (g.description) { doc.setFont(FONT, 'italic'); doc.setFontSize(8); doc.setTextColor(...MUTED); const ls = doc.splitTextToSize(g.description, contentW - 4); doc.text(ls, m + 2, y); y += ls.length * 4; }
    doc.setFont(FONT, 'normal'); doc.setFontSize(8.5); doc.setTextColor(...INK);
    g.inclusions.forEach(inc => { const ls = doc.splitTextToSize(`• ${inc}`, contentW - 6); doc.text(ls, m + 4, y); y += ls.length * 4.2; });
    y += 4;
  });

  // 5. Totals
  y = ensureSpace(doc, ctx, y, 50, 'Kit Quotation');
  const rows = [['System', inr(pres.totals.systemPrice)]];
  if (pres.totals.addonsTotal > 0) rows.push(['Add-ons', inr(pres.totals.addonsTotal)]);
  rows.push(['GST', inr(pres.totals.gst)]);
  const hi = (label, value) => [{ content: label, styles: { fontStyle: 'bold', fillColor: p, textColor: INK, fontSize: 11 } }, { content: value, styles: { fontStyle: 'bold', fillColor: p, textColor: INK, fontSize: 11, halign: 'right' } }];
  rows.push(...priceRows(pres.parts, inr, hi));
  autoTable(doc, { startY: y, margin: { left: W / 2, right: m }, theme: 'plain', styles: { font: FONT, fontSize: 9.5, cellPadding: 2.4, textColor: INK }, columnStyles: { 0: { cellWidth: 'auto' }, 1: { cellWidth: 45, halign: 'right' } }, body: rows });
  y = doc.lastAutoTable.finalY + 4;
  y += 4;

  // 6. Terms
  y = ensureSpace(doc, ctx, y, 40, 'Kit Quotation');
  y = sectionTitle(doc, ctx, y, 'Terms & conditions');
  const termsFont = await loadTermsFont(doc, terms, FONT);
  const termsLines = terms?.content ? parseTermsHtml(terms.content) : ['No terms have been written yet.'];
  autoTable(doc, { startY: y, margin: { left: m, right: m, top: 44 }, theme: 'plain', styles: { font: termsFont, fontSize: 7.5, cellPadding: { top: 1.2, bottom: 1.2, left: 1, right: 1 }, textColor: [60, 70, 85] }, body: termsLines.map((t, i) => [`${i + 1}. ${t}`]), didDrawPage: () => drawHeader(doc, ctx, 'Kit Quotation') });
  y = doc.lastAutoTable.finalY + 3;
  doc.setFont(termsFont, 'italic'); doc.setFontSize(7); doc.setTextColor(...MUTED); doc.text(`Terms used: ${terms?.title || 'Standard Terms'} (v${terms?.version ?? 0})`, m, y); y += 10;

  // 7. Call to action
  drawCTA(doc, ctx, y, { refNo, primaryLabel: `Call ${cp.sales_contact_phone || cp.phone || 'us'} to confirm your installation date` });
  drawFooters(doc, ctx, `${cp.company_name || 'Sensoper Controls & Renewables'} · Kit Quotation`, terms ? `Terms: ${terms.title || 'Standard Terms'} v${terms.version ?? 0}` : null, refNo);
  doc.save(`KitQuotation_${(cust.name || 'Customer').replace(/\s+/g, '_')}_${project.id?.slice(-6) || 'DRAFT'}.pdf`);
}
