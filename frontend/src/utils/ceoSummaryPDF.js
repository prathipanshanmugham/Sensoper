/* CEO report as an A4 PDF (two pages): the same numbers as the screen — headline tiles with the change, the 12-month
 * trend drawn as lines, revenue mix, pipeline, dues by age, spending, branches, projects and stock. Same palette. */
import jsPDF from 'jspdf';
import autoTable from 'jspdf-autotable';
import { loadUnicodeFont } from './pdfFont';

const M = 12, PW = 210, W = PW - M * 2;
const INK = [25, 25, 25], INK2 = [102, 102, 102], GRID = [231, 231, 231], AXIS = [194, 194, 194], PAPER = [249, 249, 249];
const S1 = [37, 125, 224], S2 = [244, 114, 48], S3 = [0, 184, 148], S4 = [194, 56, 143];
const RAMP = [[132, 185, 243], [51, 140, 237], [27, 100, 190], [14, 61, 126]];
const RAMP5 = [[132, 185, 243], [81, 156, 237], [37, 125, 224], [27, 100, 190], [14, 61, 126]];
const UP = [0, 108, 16], DOWN = [180, 35, 24];

const rupees = (v) => `₹${Math.round(v || 0).toLocaleString('en-IN')}`;
const compact = (v) => {
  const n = Math.abs(v || 0), s = v < 0 ? '−' : '';
  if (n >= 1e7) return `${s}₹${(n / 1e7).toFixed(2).replace(/\.?0+$/, '')} Cr`;
  if (n >= 1e5) return `${s}₹${(n / 1e5).toFixed(2).replace(/\.?0+$/, '')} L`;
  if (n >= 1e3) return `${s}₹${(n / 1e3).toFixed(1).replace(/\.0$/, '')}k`;
  return `${s}₹${Math.round(n)}`;
};
const change = (cur, prev, goodUp = true) => {
  if (!prev) return { text: cur ? 'new' : '—', color: INK2 };
  const pct = ((cur - prev) / Math.abs(prev)) * 100;
  if (Math.abs(pct) < 0.5) return { text: 'same', color: INK2 };
  return { text: `${pct > 0 ? '+' : '−'}${Math.abs(pct).toFixed(Math.abs(pct) >= 100 ? 0 : 1)}%`, color: (pct > 0) === goodUp ? UP : DOWN };
};
const day = (d) => new Date(`${d}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
const month = (m) => new Date(`${m}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'short' });

export async function generateCeoSummaryPDF({ data, company = {}, locationLabel = '' }) {
  const doc = new jsPDF({ unit: 'mm', format: 'a4', compress: true });
  const F = await loadUnicodeFont(doc);
  const h = data.headline;
  const name = company.company_name || 'Sensoper Controls & Renewables';
  const text = (t, x, y, { size = 8, bold = false, color = INK, align } = {}) => {
    doc.setFont(F, bold ? 'bold' : 'normal'); doc.setFontSize(size); doc.setTextColor(...color);
    doc.text(String(t), x, y, align ? { align } : undefined);
  };
  const title = (t, x, y, sub) => { text(t, x, y, { size: 9.5, bold: true }); if (sub) text(sub, x, y + 4, { size: 6.8, color: INK2 }); return y + (sub ? 8 : 5); };

  // header
  text('CEO report', M, 16, { size: 18, bold: true });
  text(`${data.period.label}, compared with ${data.period.prev_label}`, M, 22.5, { size: 8.5, color: INK2 });
  text(name, PW - M, 14, { size: 8, bold: true, align: 'right' });
  text(locationLabel || 'All branches', PW - M, 18.5, { size: 7.5, color: INK2, align: 'right' });
  text(`Made ${new Date().toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}`, PW - M, 22.5, { size: 7, color: INK2, align: 'right' });
  doc.setDrawColor(...AXIS); doc.setLineWidth(0.3); doc.line(M, 26, PW - M, 26);

  // revenue — the big number
  let y = 34;
  text('Revenue', M, y, { size: 8, color: INK2 });
  text(compact(h.revenue.value), M, y + 11, { size: 28, bold: true });
  const c = change(h.revenue.value, h.revenue.prev);
  text(`${rupees(h.revenue.value)}  ·  `, M, y + 17, { size: 8, color: INK2 });
  text(`${c.text} vs before`, M + doc.getTextWidth(`${rupees(h.revenue.value)}  ·  `) + 0.5, y + 17, { size: 8, bold: true, color: c.color });
  if (data.target) {
    const pct = Math.min(1, data.target.achieved / data.target.target);
    doc.setFillColor(204, 227, 253); doc.roundedRect(M, y + 21, 70, 2.2, 1.1, 1.1, 'F');
    doc.setFillColor(...S1); if (pct > 0) doc.roundedRect(M, y + 21, Math.max(2.2, 70 * pct), 2.2, 1.1, 1.1, 'F');
    text(`${Math.round(pct * 100)}% of the ${compact(data.target.target)} monthly target`, M, y + 27, { size: 7, color: INK2 });
  }

  // tiles
  const tiles = [
    ['Money received', compact(h.received.value), change(h.received.value, h.received.prev)],
    [`Gross profit${h.gross_profit.margin_pct != null ? `, ${h.gross_profit.margin_pct}%` : ''}`, h.gross_profit.known > 0 || h.gross_profit.value ? compact(h.gross_profit.value) : '—', h.gross_profit.unknown > 0 ? { text: `on ${compact(h.gross_profit.known)} with a known cost`, color: INK2 } : change(h.gross_profit.value, h.gross_profit.prev)],
    ['Spent', compact(h.spent.value), change(h.spent.value, h.spent.prev, false)],
    ['Cash in hand', compact(h.cash_in_hand.value), { text: h.cash_in_hand.counted_on ? `counted ${day(h.cash_in_hand.counted_on)}` : 'not counted yet', color: INK2 }],
    ['In the bank', h.bank.counted == null ? '—' : compact(h.bank.value), { text: h.overdraft?.entered ? `overdraft: ${compact(h.overdraft.available)} left of ${compact(h.overdraft.limit)}` : h.bank.counted == null ? 'not entered yet' : `entered ${day(h.bank.as_of)}`, color: INK2 }],
    ['Customers owe us', compact(h.owed_to_us.value), { text: `${compact(h.owed_to_us.overdue)} of it late`, color: INK2 }],
  ];
  const tx = M + 88, tw = (W - 88 - 4 * 2) / 3;
  tiles.forEach(([l, v, ch], i) => {
    const col = i < 3 ? i : i - 3, row = i < 3 ? 0 : 1;
    const x = tx + col * (tw + 2), yy = y - 4 + row * 17;
    doc.setFillColor(...PAPER); doc.roundedRect(x, yy, tw, 15, 1.5, 1.5, 'F');
    text(l, x + 3, yy + 4.5, { size: 6.8, color: INK2 });
    text(v, x + 3, yy + 10, { size: 11, bold: true });
    text(ch.text, x + 3, yy + 13.4, { size: 6.2, color: ch.color });
  });

  // trend — three lines, one axis, direct labels at the end
  y = 72;
  y = title('Month by month', M, y, 'Revenue, money received and spending, last 12 months');
  const gx = M + 14, gy = y + 2, gw = W - 14 - 34, gh = 44;
  const series = [['revenue', 'Revenue', S1], ['received', 'Money received', S2], ['spent', 'Spent', S3]];
  const top = Math.max(1, ...data.trend.flatMap((r) => series.map(([k]) => r[k] || 0)));
  const step = gw / Math.max(1, data.trend.length - 1);
  doc.setLineWidth(0.15);
  for (let i = 0; i <= 4; i += 1) {
    const yy = gy + gh - (gh * i) / 4;
    doc.setDrawColor(...(i === 0 ? AXIS : GRID)); doc.line(gx, yy, gx + gw, yy);
    text(compact((top * i) / 4), gx - 2, yy + 1, { size: 6, color: INK2, align: 'right' });
  }
  data.trend.forEach((r, i) => text(month(r.month), gx + i * step, gy + gh + 4, { size: 6, color: INK2, align: 'center' }));
  const ends = [];
  series.forEach(([k, l, col]) => {
    doc.setDrawColor(...col); doc.setLineWidth(0.6);
    data.trend.forEach((r, i) => {
      if (!i) return;
      const p = data.trend[i - 1];
      doc.line(gx + (i - 1) * step, gy + gh - (gh * (p[k] || 0)) / top, gx + i * step, gy + gh - (gh * (r[k] || 0)) / top);
    });
    const last = data.trend[data.trend.length - 1] || {};
    ends.push({ y: gy + gh - (gh * (last[k] || 0)) / top, l, col, v: last[k] || 0 });
  });
  ends.sort((a, b) => a.y - b.y).forEach((e, i, arr) => {   // keep end labels apart
    if (i && e.y - arr[i - 1].y < 3.2) e.y = arr[i - 1].y + 3.2;
    doc.setFillColor(...e.col); doc.circle(gx + gw + 2.5, e.y - 0.8, 0.9, 'F');
    text(`${e.l} ${compact(e.v)}`, gx + gw + 4.5, e.y, { size: 6.3, color: INK2 });
  });
  y = gy + gh + 11;

  // two columns
  const colW = (W - 8) / 2, L = M, R = M + colW + 8;
  const bars = (x, y0, rows, colors, fmt = rupees) => {
    const max = Math.max(1, ...rows.map((r) => r.value || 0));
    let yy = y0;
    rows.forEach((r, i) => {
      text(r.label, x, yy, { size: 7.2 });
      text(fmt(r.value), x + colW, yy, { size: 7.2, bold: true, align: 'right' });
      if (r.sub) text(r.sub, x + colW - doc.getTextWidth(fmt(r.value)) - 3, yy, { size: 6.5, color: INK2, align: 'right' });
      doc.setFillColor(241, 245, 249); doc.rect(x, yy + 1.4, colW, 1.8, 'F');
      const w = r.value > 0 ? Math.max(0.8, (colW * r.value) / max) : 0;
      doc.setFillColor(...(Array.isArray(colors[0]) ? colors[i % colors.length] : colors)); if (w) doc.rect(x, yy + 1.4, w, 1.8, 'F');
      yy += 7;
    });
    return yy;
  };

  let yl = title('Where revenue came from', L, y, data.period.label);
  const mixTotal = data.mix.reduce((n, m) => n + m.value, 0);
  const mixCol = { sales: S1, projects: S2, online: S3, amc: S4 };
  if (mixTotal > 0) {
    let x = L;
    data.mix.filter((m) => m.value > 0).forEach((m) => {
      const w = (colW * m.value) / mixTotal;
      doc.setFillColor(...mixCol[m.key]); doc.roundedRect(x, yl, Math.max(0.5, w - 0.6), 6, 0.8, 0.8, 'F');
      if (w > 14) text(`${Math.round((m.value / mixTotal) * 100)}%`, x + 2, yl + 4.2, { size: 6.5, bold: true, color: [255, 255, 255] });
      x += w;
    });
    yl += 10;
    data.mix.forEach((m) => { doc.setFillColor(...mixCol[m.key]); doc.rect(L, yl - 2.2, 2.4, 2.4, 'F'); text(m.label, L + 4, yl, { size: 7.2 }); text(rupees(m.value), L + colW, yl, { size: 7.2, bold: true, align: 'right' }); yl += 4.6; });
  } else { text('No revenue in this period yet.', L, yl + 3, { size: 7.2, color: INK2 }); yl += 8; }

  let yr = title('Sales pipeline', R, y, 'Open leads by stage today; won in this period');
  yr = bars(R, yr + 1, data.pipeline.stages.map((s) => ({ label: s.label, value: s.count, sub: s.value ? compact(s.value) : '' })), RAMP5, (v) => v.toLocaleString('en-IN'));
  text(`New leads ${h.new_leads.value}, quotations open ${compact(data.pipeline.quotes_open_value)}, won ${data.pipeline.quotes_won}${data.pipeline.quote_win_rate != null ? ` (${data.pipeline.quote_win_rate}%)` : ''}`, R, yr, { size: 6.6, color: INK2 });
  y = Math.max(yl, yr + 4) + 6;

  const need = (h) => { if (y + h > 280) { doc.addPage(); y = 16; } };
  need(50);
  let a = title('What customers owe, by age', L, y, 'Unpaid bills today');
  a = bars(L, a + 1, data.owed.bands, RAMP);
  let b = title('Spending', R, y, `${data.period.label}, entered in Accounts`);
  b = bars(R, b + 1, data.spending.by_type, S1);
  text(`Purchases placed ${compact(data.spending.purchases.value)}, open purchase orders ${compact(data.spending.open_po_value)} (${data.spending.open_po_count})`, R, b, { size: 6.6, color: INK2 });
  y = Math.max(a, b + 4) + 6;

  need(10 + Math.max(data.owed.top.length * 5, data.people.length * 7) + 8);
  if (data.owed.top.length) {
    autoTable(doc, {
      startY: y, margin: { left: L, right: PW - L - colW }, tableWidth: colW, head: [['Owe the most', { content: 'Amount', styles: { halign: 'right' } }]], theme: 'plain',
      body: data.owed.top.map((d) => [d.name, rupees(d.value)]),
      styles: { font: F, fontSize: 7, cellPadding: 1, textColor: INK }, headStyles: { font: F, fontStyle: 'bold', textColor: INK2 },
      columnStyles: { 1: { halign: 'right' } }, didDrawCell: (cd) => { if (cd.section === 'body') { doc.setDrawColor(...GRID); doc.line(cd.cell.x, cd.cell.y + cd.cell.height, cd.cell.x + cd.cell.width, cd.cell.y + cd.cell.height); } },
    });
  }
  let pY = title('Who sold the most', R, y, data.period.label);
  pY = data.people.length ? bars(R, pY + 1, data.people.map((p) => ({ label: p.name, value: p.revenue })), S1) : pY + 4;
  y = Math.max(data.owed.top.length ? doc.lastAutoTable.finalY : y, pY) + 8;

  if (data.consolidated && data.branches.length) {
    need(12 + data.branches.length * 7);
    let by = title('Branches', L, y, `Revenue, ${data.period.label}`);
    by = bars(L, by + 1, data.branches.map((x) => ({ label: x.name, value: x.revenue })), S1);
    y = by + 4;
  }
  need(22 + data.stock.top_items.length * 5);
  let py = title('Projects and stock', L, y);
  text(`${Math.round(data.projects.kw_won.value * 10) / 10} kW won, ${Math.round(data.projects.kw_completed.value * 10) / 10} kW installed`, L, py + 1, { size: 7.5 });
  text(`Stock value ${compact(data.stock.value)}, ${data.stock.low} items low on stock`, L, py + 5.5, { size: 7.5 });
  if (data.stock.top_items.length) {
    autoTable(doc, {
      startY: py + 9, margin: { left: L, right: M }, head: [['Best sellers', ...['Sold', 'Revenue'].map((content) => ({ content, styles: { halign: 'right' } }))]], theme: 'plain',
      body: data.stock.top_items.map((t) => [t.name, t.units.toLocaleString('en-IN'), rupees(t.revenue)]),
      styles: { font: F, fontSize: 7, cellPadding: 1, textColor: INK }, headStyles: { font: F, fontStyle: 'bold', textColor: INK2 },
      columnStyles: { 1: { halign: 'right' }, 2: { halign: 'right' } },
    });
  }

  if ((data.checks || []).length) {
    need(10 + data.checks.length * 4.5);
    let cy = (data.stock.top_items.length ? doc.lastAutoTable.finalY : py + 6) + 8;
    if (cy + data.checks.length * 4.5 > 282) { doc.addPage(); cy = 16; }
    cy = title('What these figures leave out', L, cy);
    data.checks.forEach((x) => { text(`• ${x.text}`, L, cy + 1, { size: 7.2 }); cy += 4.5; });
  }

  const pages = doc.getNumberOfPages();
  for (let i = 1; i <= pages; i += 1) {
    doc.setPage(i);
    text(`${name}, CEO report, ${data.period.label}, page ${i} of ${pages}`, PW / 2, 290, { size: 6.5, color: INK2, align: 'center' });
  }
  doc.save(`CEO-report-${data.period.start}-to-${data.period.end}.pdf`);
}
