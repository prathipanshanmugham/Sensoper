/* The cost sheet of a project as an Excel file (for our own use: it has costs and margins). */
import * as XLSX from 'xlsx';
import { saveAs } from 'file-saver';
import { localDate } from '../lib/format';
import { statusLabel } from '../components/project/bits';
import { priceParts } from './priceParts';

export function saveProjectExcel(project, companyProfile) {
  const ce = project.cost_estimation || {}, p = priceParts(project), wb = XLSX.utils.book_new();
  const load = project.site_measurements?.load || {}, el = project.electrical || {}, ref = project.reference_number || `SCR-${String(project.id).slice(0, 8).toUpperCase()}`;
  const add = (name, ws, widths) => { ws['!cols'] = widths.map((wch) => ({ wch })); XLSX.utils.book_append_sheet(wb, ws, name); };
  add('Overview', XLSX.utils.aoa_to_sheet([
    ['Company', companyProfile?.company_name || 'Sensoper Controls & Renewables'], ['Project', ref], ['Status', statusLabel(project.status)], ['Made by', project.created_by_name || ''], ['Project date', project.project_date || String(project.created_at || '').slice(0, 10)], [],
    ['Customer', project.customer?.name || ''], ['Phone', project.customer?.phone || ''], ['Email', project.customer?.email || ''], ['GSTIN', project.customer?.gstin || ''], ['Address', project.customer?.address || ''], [],
    ['Site address', project.location?.address || ''], ['GPS', project.location?.latitude && project.location?.longitude ? `${project.location.latitude}, ${project.location.longitude}` : ''], ['Roof', project.mounting?.roof_type || ''], ['Structure', project.mounting?.structure_type || ''], ['Tilt', project.mounting?.tilt_angle ?? ''], [],
    ['Service type', el.service_type || ''], ['Phase', el.connection_phase || ''], ['Sanctioned load (kW)', el.sanction_load_kw ?? ''], ['Connected load (kW)', el.connected_load_kw ?? load.connected_load ?? ''], ['Units a month', el.monthly_consumption_units ?? load.monthly_units ?? ''], ['EB tariff (₹ a unit)', el.eb_tariff ?? ''],
    ['System', project.solar_system?.system_type || ''], ['Size (kW)', ce.system_size_kw || ''], [],
    ['Before GST (₹)', p.beforeGst], ['GST (₹)', p.gst], ['Round off (₹)', p.roundOff], ['PRICE, with GST (₹)', p.price], ['Subsidy (₹)', p.subsidy], ['Subsidy is paid to', p.subsidy ? (p.subsidyToUs ? 'us' : 'the customer') : ''], ['Cost to the customer after the subsidy (₹)', p.net], ['Our margin (₹)', ce.margin_total ?? ce.total_margin ?? ''],
  ]), [38, 50]);
  const items = ce.items_breakdown || project.selected_items || [];
  if (items.length) add('Materials', XLSX.utils.json_to_sheet(items.map((i) => ({ Item: i.name, Category: String(i.category || '').replace(/_/g, ' '), Code: i.sku_code || '', Quantity: i.quantity, 'Cost of one (₹)': i.unit_price || 0, 'Margin %': i.margin_percentage ?? '',
    'Price of one (₹)': i.sell_unit_price ?? Math.round((i.unit_price || 0) * (1 + (i.margin_percentage || 0) / 100) * 100) / 100, 'GST %': i.gst_percentage ?? '', 'Amount before GST (₹)': i.sell_amount ?? ((i.amount ?? (i.unit_price || 0) * i.quantity) + (i.margin_amount || 0)) }))), [34, 20, 16, 10, 14, 10, 14, 8, 20]);
  const other = ce.manual_costs || project.manual_costs || [];
  if (other.length) add('Other costs', XLSX.utils.json_to_sheet(other.map((c) => ({ Description: c.description, 'Cost (₹)': c.amount || 0, 'Margin (₹)': c.margin_amount || 0, 'GST %': c.gst_pct ?? '' }))), [40, 14, 14, 8]);
  saveAs(new Blob([XLSX.write(wb, { bookType: 'xlsx', type: 'array' })], { type: 'application/octet-stream' }), `Project-${ref}-${localDate()}.xlsx`);
}
