/* Reports: pick one, pick the period, read it, download it. The same figures as the pages they come from. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ArrowLeft, BarChart3, ChevronRight, Download, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { ecommerceAPI, reportsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../components/ui/dropdown-menu';
import { Card, Empty, PageHeader, PillTabs, box, errText, todayISO } from '../components/kit/PageBits';
import { LocationScopeSelect, useLocationScope } from '../components/LocationScope';
import { periodDates } from '../components/accounts/bits';
import { SYSTEM } from '../components/project/SiteTab';
import { heading, isNumber, show } from '../lib/reportFormat';

const GROUPS = [
  ['Sales', [['sales_revenue', 'Sales and revenue', 'What was sold, by whom, and where customers came from'], ['marketing', 'Marketing', 'Leads and won customers from each channel, and what each cost'], ['ecommerce', 'Online orders', 'Marketplace sales, commission and returns']]],
  ['Money', [['profit_leakage', 'Profit', 'Profit of each sale, and where money is lost'], ['project_costs', 'Project profit, actual', 'What each project really cost: material, labour, transport, other'], ['odoo_match', 'Match with Odoo', 'Bills, payments and items that differ between Odoo and here'], ['branch_profit', 'Branch profit', 'Sales, cost and running costs of each branch, and what is left'], ['customer_credit', 'What customers owe', 'By customer and age, promises to pay, calls made'], ['expenses', 'All spending', 'Every expense, by type and month'], ['operational_expense', 'Running costs', 'Petrol, rent, tools and other running costs'], ['fixed_costs', 'Fixed costs', 'Rent, EB, software: what each takes, what was paid and missed'], ['compliance_tax', 'GST', 'Tax invoices, purchases and GST month by month']]],
  ['Projects and service', [['project_execution', 'Projects', 'How far each is, days taken, on time or late'], ['subsidy_papers', 'Subsidy and net meter', 'The step each is at, whose turn it is, how long it waits'], ['excess_material', 'Material, quoted and taken', 'What each job used against its estimate, damaged and missing'], ['customer_satisfaction', 'Customer feedback', 'What customers said after the job'], ['amc', 'Maintenance contracts', 'Billed, collected, visits and renewals'], ['customer_support', 'Support requests', 'How fast they are answered and fixed'], ['reading_analysis', 'Generation readings', 'Units made against units expected'], ['partner_performance', 'Subcontractors', 'On time, quality, and what is due to them'], ['audit', 'Site audits', 'Points checked, problems found, deadlines']]],
  ['Stock and buying', [['inventory_material', 'Stock', 'What we hold, what is low, what doesn’t move'], ['serial_numbers', 'Serial numbers', 'Every panel and inverter: where it is, DCR, warranty, claims'], ['inbound', 'Purchases', 'Orders placed, received and checked'], ['outbound', 'Deliveries', 'What was sent out, and what arrived'], ['brand_returns', 'Brand returns', 'Goods sent back, by supplier and reason'], ['assets', 'Assets', 'What the company owns and who has it'], ['tools', 'Tools', 'Tools, who has them, repair cost']]],
  ['People', [['team_performance', 'Team', 'Sales, visits, installations and calls of each person'], ['employee_performance', 'Employees', 'Daily reports, days present and monthly marks']]],
];
const NAME = Object.fromEntries(GROUPS.flatMap(([, l]) => l.map(([id, name]) => [id, name])));
const PERIODS = [['all', 'Everything so far'], ['month', 'This month'], ['last', 'Last month'], ['fy', 'Financial year'], ['dates', 'Pick dates']];
const BY_SYSTEM = ['sales_revenue', 'profit_leakage', 'project_costs', 'project_execution', 'customer_satisfaction'];
const TAB = { sales: 'Sales', by_person: 'By person', lead_sources: 'Where they came from', quotations: 'Quotations', profit: 'Each sale', material_variance: 'Material used', credit_interest: 'Interest on late bills', credit_by_customer: 'By customer', stock_levels: 'All stock', low_stock: 'Running low', movement: 'What moves', material_usage: 'Used on projects', ageing: 'By customer and age', promises: 'Promises to pay', calls: 'Calls and visits', to_collect: 'All bills', late: 'Late', running_projects: 'Running projects', finished: 'Finished projects', received: 'Money received', returns: 'Credit notes', paid: 'Paid to suppliers', out: 'Installed and sold', in_store: 'In the store', claims: 'Warranty claims', warranty_ending: 'Warranty ends in 90 days', each_item: 'Each project, item by item', per_kw: 'Per kW', home_dates: 'Dates, with subsidy', meter_dates: 'Dates, net meter only', all: 'All', list: 'The list', due_days: 'Each due day', branches: 'Branches', costs: 'What each spent', by_type: 'By type', by_month: 'By month', tax_invoices: 'Tax invoices', purchases: 'Purchases', projects: 'Projects', support_ratings: 'Support ratings', channels: 'Channels', leads: 'Leads', items: 'Items' };
const MORE = [['platform_rows', 'By marketplace'], ['supplier_rows', 'By supplier'], ['reason_rows', 'By reason'], ['item_rows', 'By item'], ['by_category', 'By kind of problem'], ['by_priority', 'By urgency'], ['by_district', 'By district'], ['top_recurring', 'Problems that come back'], ['technician_rows', 'By technician'], ['monthly_rows', 'By month'], ['best_skus', 'Sold best'], ['worst_skus', 'Sold least']];
const asRows = (v) => (Array.isArray(v) ? v : v && typeof v === 'object' ? Object.entries(v).map(([name, x]) => (x && typeof x === 'object' ? { name, ...x } : { name, count: x })) : []);

function Table({ rows, testid }) {
  const [all, setAll] = useState(false);
  useEffect(() => { setAll(false); }, [rows]);
  const cols = Object.keys(rows[0] || {}).filter((c) => !['id', 'has_feedback', 'project_id'].includes(c)), nums = Object.fromEntries(cols.map((c) => [c, isNumber(rows, c)]));
  return (
    <div data-testid={testid}><div className="overflow-x-auto"><table className="w-full text-sm">
      <thead><tr className="border-b border-slate-200 text-xs text-slate-500">{cols.map((c) => <th key={c} scope="col" className={`whitespace-nowrap px-3 py-2 font-medium ${nums[c] ? 'text-right' : 'text-left'}`}>{heading(c)}</th>)}</tr></thead>
      <tbody className="divide-y divide-slate-100">{(all ? rows : rows.slice(0, 100)).map((r, i) => <tr key={i} className="hover:bg-slate-50">{cols.map((c) => { const t = show(c, r[c]); return <td key={c} className={`px-3 py-2 align-top text-slate-800 ${nums[c] ? 'whitespace-nowrap text-right tabular-nums' : typeof t === 'string' && t.length > 28 ? 'min-w-[14rem]' : 'whitespace-nowrap'}`}>{t}</td>; })}</tr>)}</tbody></table></div>
      {rows.length > 100 && !all && <div className="p-3 text-center"><Button variant="outline" className="h-10" onClick={() => setAll(true)}>Show all {rows.length}</Button></div>}</div>
  );
}

export default function ReportsPage() {
  const { can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const scope = useLocationScope('reports_location_scope');
  const id = NAME[sp.get('type')] ? sp.get('type') : '';
  const tab = sp.get('tab') || '';
  const [period, setPeriod] = useState('fy');
  const [dates, setDates] = useState({ from: '', to: '' });
  const [more, setMore] = useState({});           // filters only some reports have
  const [platforms, setPlatforms] = useState([]);
  const [r, setR] = useState(null);
  const [busy, setBusy] = useState(false);
  const go = useCallback((type, t) => setSp(type ? { type, ...(t ? { tab: t } : {}) } : {}), [setSp]);
  useEffect(() => { setMore({}); if (id === 'ecommerce') ecommerceAPI.platforms.list().then((x) => setPlatforms(x.data || [])).catch(() => {}); }, [id]);
  const range = useMemo(() => { if (period === 'all') return {}; if (period === 'dates') return { date_from: dates.from || undefined, date_to: dates.to || undefined }; const [date_from, date_to] = periodDates(period); return { date_from, date_to }; }, [period, dates]);
  const waiting = period === 'dates' && !(dates.from && dates.to);
  useEffect(() => {
    if (!id || !scope.ready || waiting) { if (!id) setR(null); return undefined; }
    let off = false;
    setBusy(true);
    const t = setTimeout(() => reportsAPI.get(id, { ...range, ...Object.fromEntries(Object.entries(more).filter(([, v]) => v)), ...(tab ? { tab } : {}), ...(scope.locationId ? { location_id: scope.locationId } : {}) })
      .then((x) => { if (!off) setR({ ...x.data, for: id }); }).catch((e) => { if (!off) { toast.error(errText(e, 'Could not make the report')); setR(null); } }).finally(() => { if (!off) setBusy(false); }), 150);
    return () => { off = true; clearTimeout(t); };
  }, [id, tab, range, more, scope.ready, scope.locationId, waiting]);

  if (!id) return (
    <div className="mx-auto max-w-5xl space-y-5 px-4 py-5" data-testid="reports-page">
      <PageHeader icon={BarChart3} title="Reports" />
      <div className="grid items-start gap-4 md:grid-cols-2" data-testid="report-cards">{GROUPS.map(([name, list]) => <Card key={name} title={name} className="!pb-0"><ul className="-mx-5 divide-y divide-slate-100">{list.map(([k, l, about]) => <li key={k}><button type="button" onClick={() => go(k)} className="flex w-full items-center gap-3 px-5 py-3 text-left hover:bg-slate-50" data-testid={`report-btn-${k}`}><span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">{l}</span><span className="block text-xs text-slate-500">{about}</span></span><ChevronRight className="h-4 w-4 shrink-0 text-slate-300" /></button></li>)}</ul></Card>)}</div>
    </div>
  );

  const d = r?.for === id ? r : null, rows = d?.rows || [], extras = d ? MORE.map(([k, title]) => [k, title, asRows(d[k])]).filter(([, , x]) => x.length) : [];
  const today = id === 'customer_credit' && !['promises', 'calls'].includes(d?.tab);          // what is owed is owed whenever it was billed
  const when = today ? 'As it stands today' : period === 'dates' ? `${show('date', dates.from)} to ${show('date', dates.to)}` : PERIODS.find(([k]) => k === period)[1];
  const sheets = () => [[TAB[d.tab] || 'Rows', rows], ...extras.map(([, title, x]) => [title, x])].filter(([, x]) => x.length);
  const cols = (x) => Object.keys(x[0]).filter((c) => !['id', 'has_feedback', 'project_id'].includes(c));
  const file = `${NAME[id].replace(/[^A-Za-z]+/g, '_')}_${todayISO()}`;
  const excel = async () => {
    const XLSX = await import('xlsx'); const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([[NAME[id]], [`${when}, ${scope.locationLabel}`], [], ...Object.entries(d.summary || {}).map(([k, v]) => [heading(k), v])]), 'Summary');
    sheets().forEach(([title, x]) => XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([cols(x).map(heading), ...x.map((row) => cols(x).map((c) => (row[c] !== null && typeof row[c] === 'object' ? show(c, row[c]) : row[c] ?? '')))]), title.slice(0, 30)));
    XLSX.writeFile(wb, `${file}.xlsx`);
  };
  const pdf = async () => {
    const [{ default: jsPDF }, { default: autoTable }, { loadUnicodeFont }] = await Promise.all([import('jspdf'), import('jspdf-autotable'), import('../utils/pdfFont')]);
    const doc = new jsPDF({ orientation: 'landscape', compress: true }); const F = await loadUnicodeFont(doc);
    doc.setFont(F, 'bold'); doc.setFontSize(16); doc.text(NAME[id], 14, 16); doc.setFont(F, 'normal'); doc.setFontSize(9); doc.setTextColor(90, 90, 90); doc.text(`${when}, ${scope.locationLabel}. Made ${new Date().toLocaleDateString('en-IN')}`, 14, 22); doc.setTextColor(30, 30, 30);
    let y = 27; const sum = Object.entries(d.summary || {});
    if (sum.length) { autoTable(doc, { startY: y, body: [sum.map(([k]) => heading(k)), sum.map(([k, v]) => String(show(k, v)))], theme: 'plain', styles: { font: F, fontSize: 9, cellPadding: 1.2 } }); y = doc.lastAutoTable.finalY + 5; }
    sheets().forEach(([title, x], i) => { if (i || x.length > 1) { doc.setFontSize(10); if (y > 185) { doc.addPage(); y = 16; } doc.text(title, 14, y + 2); y += 4; } const c = cols(x); autoTable(doc, { startY: y, head: [c.map(heading)], body: x.map((row) => c.map((k) => String(show(k, row[k])))), styles: { font: F, fontSize: 7.5, cellPadding: 1.4 }, headStyles: { font: F, fillColor: [60, 130, 30] }, columnStyles: Object.fromEntries(c.map((k, n) => [n, { halign: isNumber(x, k) ? 'right' : 'left' }])), didParseCell: (cell) => { if (cell.section === 'head' && isNumber(x, c[cell.column.index])) cell.cell.styles.halign = 'right'; } }); y = doc.lastAutoTable.finalY + 7; });
    doc.save(`${file}.pdf`);
  };
  const top = Math.max(1, ...(d?.chart_data || []).map((x) => Math.abs(x.value) || 0)), kinds = { sales_revenue: 'revenue', profit_leakage: 'value', project_costs: 'value', branch_profit: 'value', odoo_match: 'count', serial_numbers: 'count', subsidy_papers: 'count', inventory_material: 'value', customer_credit: 'value', team_performance: 'revenue', employee_performance: 'revenue', compliance_tax: 'value', expenses: 'amount', operational_expense: 'amount', fixed_costs: 'amount', excess_material: 'value' };
  const pick = (k) => (e) => { const v = e.target.value; setMore((x) => ({ ...x, [k]: v })); };
  const words = (k, label) => <input value={more[k] || ''} onChange={pick(k)} placeholder={label} aria-label={label} className={box('sm:w-44')} data-testid={`filter-${k}`} />;
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="reports-page">
      <button type="button" onClick={() => go('')} className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800" data-testid="all-reports"><ArrowLeft className="h-4 w-4" />All reports</button>
      <div className="flex flex-wrap items-center justify-between gap-3"><h1 className="font-['Outfit'] text-2xl font-semibold tracking-tight text-slate-900" data-testid="reports-title">{NAME[id]}</h1>
        {d && can('module_reports', 'export') && <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" className="h-11" data-testid="report-download"><Download className="mr-1.5 h-4 w-4" />Download</Button></DropdownMenuTrigger><DropdownMenuContent align="end"><DropdownMenuItem onSelect={excel} data-testid="export-excel-btn">Excel</DropdownMenuItem><DropdownMenuItem onSelect={pdf} data-testid="export-pdf-btn">PDF</DropdownMenuItem></DropdownMenuContent></DropdownMenu>}</div>
      <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap [&_select]:w-full sm:[&_select]:w-auto" data-testid="filters-card">
        {today ? <p className="col-span-2 flex h-11 items-center text-sm text-slate-600" data-testid="as-of-today">As it stands today</p> : <select value={period} onChange={(e) => setPeriod(e.target.value)} aria-label="Period" className={box('w-auto pr-8')} data-testid="filter-period">{PERIODS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>}
        {!today && period === 'dates' && <><input type="date" value={dates.from} onChange={(e) => setDates((x) => ({ ...x, from: e.target.value }))} aria-label="From" className={box('w-auto')} data-testid="filter-date-from" /><input type="date" value={dates.to} min={dates.from || undefined} onChange={(e) => setDates((x) => ({ ...x, to: e.target.value }))} aria-label="To" className={box('w-auto')} data-testid="filter-date-to" /></>}
        {scope.locations.length > 1 && <div className="sm:w-52"><LocationScopeSelect scope={scope} testIdPrefix="report-location" className="h-11" /></div>}
        {BY_SYSTEM.includes(id) && <select value={more.system_type || ''} onChange={pick('system_type')} aria-label="Kind of system" className={box('w-auto pr-8')} data-testid="filter-system-type"><option value="">Every kind of sale</option>{Object.entries(SYSTEM).map(([k, l]) => <option key={k} value={k}>{l} projects only</option>)}</select>}
        {id === 'inventory_material' && d?.tab === 'movement' && <select value={more.movement_type || ''} onChange={pick('movement_type')} aria-label="How it moves" className={box('w-auto pr-8')} data-testid="filter-movement-type"><option value="">Everything</option><option value="fast">Fast</option><option value="slow">Slow</option><option value="not moving">Not moving</option></select>}
        {id === 'ecommerce' && platforms.length > 0 && <select value={more.platform_id || ''} onChange={pick('platform_id')} aria-label="Marketplace" className={box('w-auto pr-8')} data-testid="filter-platform"><option value="">Every marketplace</option>{platforms.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}
        {['partner_performance', 'customer_support'].includes(id) && words('district', 'District')}{id === 'partner_performance' && words('speciality', 'Kind of work')}{id === 'brand_returns' && words('supplier', 'Supplier')}{['brand_returns', 'ecommerce'].includes(id) && words('category', 'Category')}
      </div>
      {waiting ? <Empty icon={BarChart3} title="Pick the two dates" /> : !d ? <div className="flex justify-center py-16"><Loader2 className="h-7 w-7 animate-spin text-emerald-600" /></div> : (
        <div className={`space-y-4 transition-opacity ${busy ? 'opacity-60' : ''}`} data-testid="report-results">
          {Object.keys(d.summary || {}).length > 0 && <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6" data-testid="report-summary">{Object.entries(d.summary).map(([k, v]) => <div key={k} className="rounded-xl border border-slate-200 bg-white p-3"><dt className="text-xs text-slate-500">{heading(k)}</dt><dd className="mt-0.5 break-words font-['Outfit'] text-lg font-semibold tabular-nums text-slate-900">{show(k, v)}</dd></div>)}</dl>}
          {d.chart_data?.length > 1 && <Card testid="report-chart"><ul className="space-y-2.5">{d.chart_data.map((x, i) => <li key={x.name + i}><p className="mb-1 flex justify-between gap-3 text-sm"><span className="min-w-0 truncate text-slate-700">{show('status', x.name)}</span><span className="shrink-0 font-medium tabular-nums text-slate-900">{show(kinds[id] || 'number', x.value)}</span></p><span className="block h-2 rounded-r bg-slate-100"><span className={`block h-2 rounded-r ${x.value < 0 ? 'bg-rose-500' : 'bg-[#257de0]'}`} style={{ width: `${x.value ? Math.max(1.5, (Math.abs(x.value) / top) * 100) : 0}%` }} /></span></li>)}</ul></Card>}
          {d.tabs?.length > 1 && <PillTabs tabs={d.tabs.map((t) => [t, TAB[t] || heading(t)])} value={d.tab} onChange={(t) => go(id, t)} label="Parts of the report" testid="report-tab" />}
          {rows.length > 0 ? <Card className="!p-0 overflow-hidden"><Table rows={rows} testid="report-table" /></Card> : !extras.length && <Empty icon={BarChart3} title="Nothing in this period" text={period === 'all' ? undefined : 'Choose a longer period to see more.'} />}
          {extras.map(([k, title, x]) => <Card key={k} title={title} className="!px-0 !pb-0"><Table rows={x} testid={`report-${k}`} /></Card>)}
        </div>
      )}
    </div>
  );
}
