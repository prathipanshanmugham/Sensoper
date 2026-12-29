/* Expansion: where the work comes from, district by district, and whether a branch there would pay for itself. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronRight, Download, MapPin } from 'lucide-react';
import { toast } from 'sonner';
import { expansionAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { LocationReviewPanel } from '../components/LocationReviewPanel';
import { Button } from '../components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../components/ui/dropdown-menu';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Chip, Empty, Field, Loading, PageHeader, Tile, Tiles, box, errText, inputCls } from '../components/kit/PageBits';
import { money, num } from '../components/accounts/bits';
import { qty } from '../components/stock/ItemPicker';
import { Facts } from '../components/project/bits';
import { localDate } from '../lib/format';

const BAND = { strong: ['Strong case', 'green'], watch: ['Promising', 'amber'], serve: ['Not yet', 'slate'], no_case: ['No case', 'slate'], here: ['Our branch', 'blue'] };
const PERIOD = [['0', 'Everything so far'], ['12', 'Last 12 months'], ['6', 'Last 6 months']];
const pct = (v) => (v == null ? null : `${v}%`);
const HEAD = ['District', 'State', 'Score', 'Projects', 'Won', 'Sales', 'Margin %', 'Nearest branch (km)'];
const asRow = (d) => [d.district, d.state || '', d.has_branch ? 'Our branch' : d.score, d.metrics.projects, d.metrics.wins, d.metrics.revenue, d.metrics.margin_pct ?? '', d.metrics.nearest_branch_km ?? ''];

/** Would a branch pay? Its costs against what the district brings in now. */
function BranchSums({ d, months }) {
  const m = d.metrics, per = months || 12;
  const [f, setF] = useState({ cost: '', setup: '', margin: '' });
  const [r, setR] = useState(null);
  useEffect(() => { expansionAPI.getConfig().then(({ data }) => { const t = data.thresholds || {}; setF({ cost: String(t.default_branch_monthly_cost ?? 250000), setup: String(t.default_setup_capex ?? 1500000), margin: String(t.target_margin_pct ?? 20) }); }).catch(() => setF({ cost: '250000', setup: '1500000', margin: '20' })); }, [d.district]);
  useEffect(() => {
    if (!(num(f.cost) >= 0) || !(num(f.margin) > 0)) { setR(null); return undefined; }
    const t = setTimeout(() => expansionAPI.simulate({ district: d.district, monthly_branch_cost: num(f.cost), setup_capex: num(f.setup) || 0, target_margin_pct: num(f.margin), current_monthly_projects: m.wins / per, current_avg_ticket: m.avg_ticket || 300000, monthly_run_rate: m.revenue / per }).then((x) => setR(x.data)).catch(() => setR(null)), 300);
    return () => clearTimeout(t);
  }, [f, d.district, m.wins, m.avg_ticket, m.revenue, per]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const box3 = (k, l) => <Field label={l}><input type="number" min="0" step="any" inputMode="decimal" value={f[k]} onChange={set(k)} className={inputCls} data-testid={`sim-${k}`} /></Field>;
  return (
    <div data-testid="be-sim"><p className="text-sm font-semibold text-slate-900">Would a branch pay for itself?</p>
      <div className="mt-2 grid grid-cols-2 gap-3">{box3('cost', 'Its cost each month (₹)')}{box3('setup', 'Cost of opening it (₹)')}{box3('margin', 'Margin on sales (%)')}</div>
      {r && <div className="mt-3 rounded-xl bg-slate-50 p-4 text-sm text-slate-700" data-testid="sim-result"><p>It needs <b className="font-semibold text-slate-900">{money(r.revenue_per_month_needed)}</b> of sales a month, about {qty(r.projects_per_month_needed)} projects. {d.district} brings {money(Math.round(m.revenue / per))} a month now{months ? '' : ', taken over a year'}.</p><p className="mt-1.5 font-medium text-slate-900">{r.months_to_breakeven == null ? `At this pace it would lose ${money(Math.max(r.monthly_margin_needed - r.monthly_margin_now, 0))} a month.` : `The opening cost is back in ${r.months_to_breakeven} months.`}</p></div>}
    </div>
  );
}

export default function ExpansionPage() {
  const { can } = useAuth();
  const [o, setO] = useState(null);
  const [branches, setBranches] = useState([]);
  const [months, setMonths] = useState('0');
  const [state, setState] = useState('all');
  const [open, setOpen] = useState(null);
  const load = useCallback(() => expansionAPI.overview({ months }).then((r) => setO(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the districts')); setO((x) => x || { districts: [], totals: {} }); }), [months]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { expansionAPI.listBranches().then((r) => setBranches(r.data || [])).catch(() => {}); }, []);
  if (!o) return <Loading />;
  const rows = o.districts.filter((d) => state === 'all' || d.state === state), states = [...new Set(o.districts.map((d) => d.state).filter(Boolean))].sort();
  const best = o.districts.find((d) => !d.has_branch && !d.confidence_low && ['strong', 'watch'].includes(d.band));
  const kw = [...rows].filter((d) => d.metrics.kwp_installed + d.metrics.kwp_pipeline > 0).sort((a, b) => b.metrics.kwp_installed + b.metrics.kwp_pipeline - a.metrics.kwp_installed - a.metrics.kwp_pipeline).slice(0, 8);
  const top = Math.max(1, ...kw.map((d) => d.metrics.kwp_installed + d.metrics.kwp_pipeline));
  const excel = async () => { const XLSX = await import('xlsx'); const wb = XLSX.utils.book_new(); XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([HEAD, ...rows.map(asRow)]), 'Districts'); XLSX.writeFile(wb, `districts_${localDate()}.xlsx`); };
  const pdf = async () => {
    const [{ default: jsPDF }, { default: autoTable }, { loadUnicodeFont }] = await Promise.all([import('jspdf'), import('jspdf-autotable'), import('../utils/pdfFont')]);
    const doc = new jsPDF({ orientation: 'landscape', compress: true }); const F = await loadUnicodeFont(doc);
    doc.setFont(F, 'bold'); doc.setFontSize(15); doc.text('Where our work comes from', 14, 16); doc.setFont(F, 'normal'); doc.setFontSize(9); doc.text(`${PERIOD.find(([k]) => k === months)[1]}${state === 'all' ? '' : `, ${state}`}`, 14, 22);
    autoTable(doc, { startY: 27, head: [HEAD], body: rows.map((d) => asRow(d).map((v, i) => (i === 5 ? money(v) : v))), styles: { font: F, fontSize: 9 }, headStyles: { fillColor: [60, 130, 30] } });
    doc.save(`districts_${localDate()}.pdf`);
  };
  const m = open?.metrics;
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="expansion-page">
      <PageHeader icon={MapPin} title="Expansion">
        <select value={months} onChange={(e) => setMonths(e.target.value)} aria-label="Period" className={box('w-auto pr-8')} data-testid="expansion-period">{PERIOD.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        {can('module_expansion', 'export') && rows.length > 0 && <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" className="h-11" data-testid="expansion-export"><Download className="mr-1.5 h-4 w-4" />Download</Button></DropdownMenuTrigger><DropdownMenuContent align="end"><DropdownMenuItem onSelect={excel}>Excel</DropdownMenuItem><DropdownMenuItem onSelect={pdf}>PDF</DropdownMenuItem></DropdownMenuContent></DropdownMenu>}
      </PageHeader>
      <LocationReviewPanel onChanged={load} />
      {o.districts.length === 0 ? <Empty icon={MapPin} title="No district to show yet" text="Projects count here once their district is known. The PIN code on the project form fills it in." /> : <>
        <p className="rounded-xl bg-slate-50 px-4 py-3 text-sm text-slate-800" data-testid="expansion-answer">{best ? <><b className="font-semibold">{best.district}</b> has the best case for the next branch: {best.metrics.projects} projects and {money(best.metrics.revenue)} of sales{best.metrics.nearest_branch_km ? `, ${Math.round(best.metrics.nearest_branch_km)} km from our nearest branch` : ''}.</> : `No district outside our branches has a case yet. One needs at least ${o.min_projects_for_score} projects before it can be judged.`}</p>
        <Tiles>
          <Tile label="Districts with work" value={o.districts.length} sub={`${branches.length} ${branches.length === 1 ? 'branch' : 'branches'} of ours`} testid="tile-districts" />
          <Tile label="Projects" value={o.totals.projects_all_districts || 0} sub="Every quotation made" testid="tile-projects" />
          <Tile label="Solar sales" value={money(o.totals.revenue_all_districts || 0)} sub="Approved projects, with GST" testid="tile-sales" />
          <Tile label="Average margin" value={o.company_avg_margin_pct == null ? '—' : `${o.company_avg_margin_pct}%`} sub="Where the cost is known" testid="tile-margin" />
        </Tiles>
        <Card className="!p-0" testid="expansion-table">
          {states.length > 1 && <div className="border-b border-slate-100 p-3"><select value={state} onChange={(e) => setState(e.target.value)} aria-label="State" className={box('w-auto pr-8')} data-testid="state-filter"><option value="all">Every state</option>{states.map((s) => <option key={s} value={s}>{s}</option>)}</select></div>}
          <ul className="divide-y divide-slate-100">{rows.map((d) => { const [l, tone] = d.confidence_low && !d.has_branch ? ['Too few to judge', 'slate'] : BAND[d.band] || BAND.no_case; return (
            <li key={d.district + d.state}><button type="button" onClick={() => setOpen(d)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`district-row-${d.district}`}>
              <span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-900">{d.district}<Chip tone={tone}>{l}</Chip></span><span className="block text-xs text-slate-500">{[d.state, `${d.metrics.projects} ${d.metrics.projects === 1 ? 'project' : 'projects'}, ${d.metrics.wins} won`, d.metrics.nearest_branch_km ? `${Math.round(d.metrics.nearest_branch_km)} km from a branch` : null].filter(Boolean).join(', ')}</span></span>
              <span className="shrink-0 text-right"><span className="block text-sm font-semibold tabular-nums text-slate-900">{money(d.metrics.revenue)}</span><span className="text-xs text-slate-500">{d.metrics.margin_pct == null ? 'margin not known' : `${d.metrics.margin_pct}% margin`}</span></span><ChevronRight className="hidden h-4 w-4 shrink-0 text-slate-300 sm:block" /></button></li>); })}</ul>
        </Card>
          {kw.length > 0 && <Card title="Solar capacity by district" sub="kW installed, and won but not finished" testid="chart-installed-capacity"><p className="mb-2 flex gap-4 text-xs text-slate-600"><span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-[#257de0]" />Installed</span><span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-[#f47230]" />Won, not finished</span></p>
            <ul className="space-y-2.5">{kw.map((d) => <li key={d.district} title={`${d.district}: ${qty(d.metrics.kwp_installed)} kW installed, ${qty(d.metrics.kwp_pipeline)} kW won`}><p className="mb-1 flex justify-between text-sm"><span className="text-slate-700">{d.district}</span><span className="tabular-nums text-slate-900">{qty(d.metrics.kwp_installed)} + {qty(d.metrics.kwp_pipeline)} kW</span></p><span className="flex h-2 gap-0.5">{d.metrics.kwp_installed > 0 && <span className="rounded-r bg-[#257de0]" style={{ width: `${(d.metrics.kwp_installed / top) * 100}%` }} />}{d.metrics.kwp_pipeline > 0 && <span className="rounded-r bg-[#f47230]" style={{ width: `${(d.metrics.kwp_pipeline / top) * 100}%` }} />}</span></li>)}</ul></Card>}
        <p className="text-xs text-slate-500">Distances need each branch’s position. Branches are kept in <Link to="/dashboard/locations" className="underline">Settings, Locations</Link>.</p>
      </>}
      <Sheet open={!!open} onOpenChange={(x) => !x && setOpen(null)}>
        <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg" data-testid="district-drawer">{open && <>
          <SheetHeader className="text-left"><SheetTitle className="font-['Outfit']">{open.district}</SheetTitle><SheetDescription className="text-xs">{open.state}</SheetDescription></SheetHeader>
          <div className="mt-4 space-y-6">
            <p className="text-sm text-slate-800">{open.verdict}{open.confidence_low && !open.has_branch ? ` There are only ${open.sample_size} projects, too few to be sure.` : ''}</p>
            {!open.has_branch && <div><p className="flex items-baseline justify-between text-sm font-semibold text-slate-900">What speaks for a branch<span className="font-['Outfit'] text-xl tabular-nums">{Math.round(open.score)}<span className="text-xs font-normal text-slate-500"> / 100</span></span></p>
              <ul className="mt-2 space-y-2.5">{open.components.map((c) => <li key={c.name}><p className="flex justify-between text-sm"><span className="text-slate-700">{c.name}</span><span className="tabular-nums text-slate-600">{c.score == null ? 'Not known' : Math.round(c.score)}</span></p><span className="mt-1 block h-1.5 overflow-hidden rounded-full bg-slate-100"><span className="block h-full rounded-full bg-[#257de0]" style={{ width: `${c.score || 0}%` }} /></span></li>)}</ul></div>}
            <Facts rows={[['Enquiries and projects', m.enquiries], ['Quotations won', m.conversion_rate_pct == null ? `${m.wins}` : `${m.wins} (${pct(m.conversion_rate_pct)} of decided)`], ['Sales', money(m.revenue)], ['Average project', m.avg_ticket ? money(m.avg_ticket) : null], ['Margin', pct(m.margin_pct)], ['Growth in six months', m.growth_6m_pct == null ? null : `${m.growth_6m_pct > 0 ? '+' : ''}${m.growth_6m_pct}%`], ['Late payments', m.overdue_pct ? `${m.overdue_pct}% of what is due` : null], ['Installed', m.kwp_installed ? `${qty(m.kwp_installed)} kW` : null], ['Won, not finished', m.kwp_pipeline ? `${qty(m.kwp_pipeline)} kW` : null], ['Pumps', m.hp_pump ? `${qty(m.hp_pump)} HP` : null], ['Nearest branch', m.nearest_branch_km ? `${Math.round(m.nearest_branch_km)} km` : null]]} />
            {!open.has_branch && <BranchSums d={open} months={Number(months)} />}
          </div></>}
        </SheetContent>
      </Sheet>
    </div>
  );
}
