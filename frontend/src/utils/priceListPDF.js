/**
 * Price List PDF (Iter 51) — company-branded, grouped per category, unicode ₹, validity,
 * optional "prepared for", optional GST breakup, optional internal cost/margin columns.
 */
import jsPDF from 'jspdf';
import autoTable from 'jspdf-autotable';
import { loadUnicodeFont } from './pdfFont';
import { localDate } from '../lib/format';

const inr = (v) => `₹${(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const hexToRgb = (hex) => { const h = (hex || '#58A024').replace('#', ''); return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)]; };

export async function generatePriceListPDF({ groups, company, options = {} }) {
  const doc = new jsPDF({ compress: true });
  const FONT = await loadUnicodeFont(doc);
  const pageW = doc.internal.pageSize.getWidth();
  const m = 14;
  const pRgb = hexToRgb(company?.primary_color);
  const showGst = options.showGst !== false, showCost = !!options.showCost;

  const header = () => {
    doc.setFillColor(...pRgb); doc.rect(0, 0, pageW, 26, 'F');
    doc.setTextColor(255, 255, 255); doc.setFont(FONT, 'bold'); doc.setFontSize(15);
    doc.text(company?.company_name || company?.name || 'Sensoper Controls & Renewables', m, 12);
    doc.setFont(FONT, 'normal'); doc.setFontSize(8);
    doc.text((company?.address || '').replace(/\n/g, ', ').slice(0, 110), m, 18);
    doc.text([company?.gst_number && `GSTIN ${company.gst_number}`, company?.phone, company?.email].filter(Boolean).join(',  '), m, 23);
  };
  header();
  doc.setTextColor(30, 41, 59); doc.setFont(FONT, 'bold'); doc.setFontSize(14);
  doc.text(showCost ? 'Price list, for us only' : 'Price list', pageW - m, 34, { align: 'right' });
  doc.setFont(FONT, 'normal'); doc.setFontSize(8.5); doc.setTextColor(100, 116, 139);
  doc.text(`Made ${new Date().toLocaleDateString('en-IN')}`, pageW - m, 39.5, { align: 'right' });
  if (options.validUntil) doc.text(`Valid until ${new Date(options.validUntil).toLocaleDateString('en-IN')}`, pageW - m, 44, { align: 'right' });
  doc.text(showGst ? 'Each item at its own GST rate' : 'Prices are without GST', pageW - m, 48.5, { align: 'right' });
  if (options.preparedFor) { doc.setTextColor(30, 41, 59); doc.setFontSize(10); doc.text(`For ${options.preparedFor}`, m, 36); }

  let y = 54;
  const head = ['#', 'Item', 'SKU / HSN', ...(showCost ? ['Cost', 'Margin'] : []), 'Before GST', ...(showGst ? ['GST', 'With GST'] : [])];
  groups.forEach((g) => {
    if (y > 250) { doc.addPage(); header(); y = 34; }
    doc.setFont(FONT, 'bold'); doc.setFontSize(10.5); doc.setTextColor(...pRgb);
    doc.text(`${g.label}  (${g.items.length})`, m, y);
    y += 2;
    autoTable(doc, {
      startY: y, margin: { left: m, right: m, top: 34 }, theme: 'grid', rowPageBreak: 'avoid',
      styles: { font: FONT, fontSize: 8, cellPadding: 2, textColor: [30, 41, 59] },
      headStyles: { font: FONT, fillColor: pRgb, textColor: 255, fontStyle: 'bold', fontSize: 8 },
      columnStyles: { 0: { cellWidth: 8 }, 2: { cellWidth: 30 }, ...Object.fromEntries(head.slice(3).map((_, i) => [i + 3, { cellWidth: showCost ? 21 : 27, halign: 'right' }])), [head.length - 1]: { cellWidth: showCost ? 21 : 27, halign: 'right', fontStyle: 'bold' } },
      head: [head],
      body: g.items.map((it, i) => [
        i + 1, it.name, `${it.sku_code || '—'}${it.hsn_code ? `\nHSN ${it.hsn_code}` : ''}`,
        ...(showCost ? [inr(it.unit_price), it.margin_pct == null ? 'not set' : `${Math.round(it.margin_pct * 100) / 100}%`] : []),
        it.selling_price == null ? '—' : inr(it.selling_price),
        ...(showGst ? [it.gst_pct == null ? 'not set' : `${it.gst_pct}%, ${inr(it.gst_amount)}`, it.price_incl_gst == null ? '—' : inr(it.price_incl_gst)] : []),
      ]),
      didParseCell: (d) => { if (d.section === 'head' && d.column.index >= 3) d.cell.styles.halign = 'right'; },
      didDrawPage: (d) => { if (d.pageNumber > 1) header(); },
    });
    y = doc.lastAutoTable.finalY + 9;
  });

  if (y > 270) { doc.addPage(); header(); y = 40; }
  doc.setFont(FONT, 'italic'); doc.setFontSize(8); doc.setTextColor(100, 116, 139);
  doc.text(options.notes || 'Prices are indicative and subject to change without prior notice.', m, y, { maxWidth: pageW - 2 * m });

  const pages = doc.getNumberOfPages();
  for (let p = 1; p <= pages; p++) {
    doc.setPage(p); doc.setFont(FONT, 'normal'); doc.setFontSize(7.5); doc.setTextColor(148, 163, 184);
    doc.text(`Page ${p} of ${pages}`, pageW - m, 291, { align: 'right' });
    doc.text(company?.company_name || 'Sensoper Controls & Renewables', m, 291);
  }
  doc.save(`PriceList_${options.preparedFor ? options.preparedFor.replace(/\s+/g, '_') + '_' : ''}${localDate()}.pdf`);
}
