/** The serial numbers fitted at one site, on our letterhead: what the EB (DISCOM) and the subsidy portal ask for. */
import autoTable from 'jspdf-autotable';
import { createBrandDoc, drawFooters, drawHeader, ensureSpace, fmtDate, INK, LINE, MUTED, PAPER } from './pdfBrand';

const TITLE = { panel: 'Solar panels', inverter: 'Inverter', battery: 'Battery', other: 'Other' };

export async function serialListPDF(project, rows, companyProfile, { save = true } = {}) {
  const { doc, ctx } = await createBrandDoc(companyProfile, process.env.REACT_APP_BACKEND_URL);
  const { FONT, m, W, H, contentW, p } = ctx, SUB = 'Serial numbers';
  drawHeader(doc, ctx, SUB);
  let y = 48;
  doc.setFont(FONT, 'bold'); doc.setFontSize(16); doc.setTextColor(...INK); doc.text('Serial numbers of the equipment', m, y);
  doc.setFillColor(...p); doc.rect(m, y + 3, 16, 1.2, 'F'); y += 9;
  const c = project.customer || {}, el = project.electrical || {};
  const facts = [['Customer', c.name], ['Phone', c.phone], ['Site', project.location?.address || c.address], ['EB service number', el.consumer_number || el.eb_service_number || c.consumer_number], ['Project', project.reference_number], ['Commissioned on', project.commissioning_date && fmtDate(project.commissioning_date)], ['Date', fmtDate()]].filter(([, v]) => v);
  autoTable(doc, { startY: y, margin: { left: m, right: m }, theme: 'plain', styles: { font: FONT, fontSize: 9, cellPadding: 1.1, textColor: INK }, columnStyles: { 0: { textColor: MUTED, cellWidth: 38 } }, body: facts });
  y = doc.lastAutoTable.finalY + 6;
  const groups = {};
  rows.forEach((r) => { const k = `${r.kind}|${r.item_name}|${r.dcr}`; (groups[k] = groups[k] || []).push(r); });
  const order = ['panel', 'inverter', 'battery', 'other'];
  Object.values(groups).sort((a, b) => order.indexOf(a[0].kind) - order.indexOf(b[0].kind)).forEach((g) => {
    y = ensureSpace(doc, ctx, y, 30, SUB);
    doc.setFont(FONT, 'bold'); doc.setFontSize(10.5); doc.setTextColor(...INK);
    doc.text(`${TITLE[g[0].kind] || 'Other'}: ${g[0].item_name}${g[0].dcr == null || /dcr/i.test(g[0].item_name) ? '' : g[0].dcr ? ' (DCR)' : ' (NDCR)'}, ${g.length} ${g.length === 1 ? 'number' : 'numbers'}`, m, y, { maxWidth: contentW });
    const cols = g.length > 8 ? 2 : 1, half = Math.ceil(g.length / cols), body = [];
    for (let i = 0; i < half; i += 1) { const row = []; for (let k = 0; k < cols; k += 1) { const r = g[i + k * half]; row.push(r ? String(i + k * half + 1) : '', r ? r.serial : ''); } body.push(row); }
    autoTable(doc, { startY: y + 3, margin: { left: m, right: m, top: 44, bottom: 20 }, theme: 'grid', styles: { font: FONT, fontSize: 9, cellPadding: 1.8, textColor: INK, lineColor: LINE, lineWidth: 0.2 }, headStyles: { fillColor: PAPER, textColor: MUTED, fontStyle: 'bold' },
      columnStyles: { 0: { cellWidth: 14, halign: 'right' }, 2: { cellWidth: 14, halign: 'right' } }, head: [Array.from({ length: cols }, () => ['No.', 'Serial number']).flat()], body, didDrawPage: (d) => { if (d.pageNumber > 1) drawHeader(doc, ctx, SUB); } });
    y = doc.lastAutoTable.finalY + 8;
  });
  y = ensureSpace(doc, ctx, y, 34, SUB);
  doc.setFont(FONT, 'normal'); doc.setFontSize(9); doc.setTextColor(...INK);
  doc.text('The equipment with these serial numbers is installed at the site above.', m, y);
  doc.setDrawColor(...LINE); doc.line(W - m - 60, y + 22, W - m, y + 22);
  doc.setFont(FONT, 'bold'); doc.text(`For ${ctx.cp.company_name || 'Sensoper Controls & Renewables'}`, W - m, y + 10, { align: 'right' });
  doc.setFont(FONT, 'normal'); doc.setTextColor(...MUTED); doc.text('Authorised signatory', W - m, y + 27, { align: 'right' });
  drawFooters(doc, ctx, `${ctx.cp.company_name || 'Sensoper'}, ${ctx.cp.phone || ''}`, null, project.reference_number);
  const filename = `Serial numbers ${project.reference_number || ''} ${c.name || ''}.pdf`.replace(/[\\/:*?"<>|]+/g, ' ').replace(/\s+/g, ' ');
  if (save) doc.save(filename);
  return { doc, blob: doc.output('blob'), filename, height: H };
}
