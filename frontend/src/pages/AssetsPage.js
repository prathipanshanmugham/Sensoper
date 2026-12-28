/* Assets & tools: what the company owns, who has it, and which papers run out. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Download, Plus, Search, Wrench } from 'lucide-react';
import { toast } from 'sonner';
import { assetsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { heading, show as say } from '../lib/reportFormat';
import { Button } from '../components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../components/ui/dropdown-menu';
import { Card, Chip, Empty, Loading, PageHeader, Tile, Tiles, box, errText, fmtDate, todayISO } from '../components/kit/PageBits';
import { money } from '../components/accounts/bits';
import AssetForm from '../components/assets/AssetForm';
import AssetSheet from '../components/assets/AssetSheet';
import { KINDS, STATE, kindLabel, paperText } from '../components/assets/bits';

const GONE = ['lost', 'scrapped', 'sold'];
const REPORTS = [['register', 'The whole list'], ['issue_log', 'Who had what'], ['maintenance', 'Services and repairs'], ['compliance', 'Papers that run out'], ['utilisation', 'Days in use'], ['depreciation', 'What they are worth'], ['writeoff', 'Lost, scrapped and sold']];
const SHOW = { ours: ['All we have', (a) => !GONE.includes(a.status)], available: ['In store', (a) => a.status === 'available'], issued: ['With someone', (a) => a.status === 'issued'], late: ['Late to come back', (a) => a.late_back_days > 0], repair: ['Under repair', (a) => ['under_repair', 'in_maintenance'].includes(a.status)], gone: ['Lost, scrapped, sold', (a) => GONE.includes(a.status)] };

export default function AssetsPage() {
  const { user, isAdmin, isManager, can } = useAuth();
  const boss = isAdmin || isManager, canEdit = boss && can('module_assets', 'edit'), canHand = can('module_assets', 'edit');
  const [sp, setSp] = useSearchParams();
  const openId = sp.get('asset') || '', mine = sp.get('show') === 'mine', view = SHOW[sp.get('show')] ? sp.get('show') : 'ours', kind = sp.get('kind') || '';
  const [rows, setRows] = useState(null);
  const [papers, setPapers] = useState([]);
  const [find, setFind] = useState('');
  const [adding, setAdding] = useState(false);
  const go = useCallback((patch) => setSp((p) => { const n = new URLSearchParams(p); Object.entries(patch).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); return n; }, { replace: true }), [setSp]);
  const load = useCallback(() => { assetsAPI.compliance(30).then((r) => setPapers(r.data.items || [])).catch(() => {}); return assetsAPI.list().then((r) => setRows(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the assets')); setRows((x) => x || []); }); }, []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['assets'], load);
  const shown = useMemo(() => { const q = find.trim().toLowerCase(); return (rows || []).filter((a) => (mine ? a.assigned_to === user?.id : q || SHOW[view][1](a)) && (!kind || a.category === kind) && (!q || [a.name, a.asset_code, a.serial_number, a.registration_number, a.assigned_to_name, a.make, a.model].some((x) => String(x || '').toLowerCase().includes(q)))); }, [rows, find, view, kind, mine, user]);
  if (!rows) return <Loading />;
  const ours = rows.filter(SHOW.ours[1]), out = ours.filter((a) => a.status === 'issued'), late = out.filter((a) => a.late_back_days > 0), repair = ours.filter(SHOW.repair[1]), kinds = [...new Set(rows.map((a) => a.category).filter(Boolean))].sort((a, b) => KINDS.findIndex(([k]) => k === a) - KINDS.findIndex(([k]) => k === b));
  const download = async ([type, name]) => {
    try {
      const r = (await assetsAPI.report(type)).data;
      if (!r.rows.length) { toast.message(`${name}: nothing to download yet`); return; }
      const XLSX = await import('xlsx'), cols = Object.keys(r.rows[0]), wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([cols.map(heading), ...r.rows.map((x) => cols.map((c) => (typeof x[c] === 'number' ? x[c] : x[c] == null ? '' : say(c, x[c]))))]), name.slice(0, 30));
      XLSX.writeFile(wb, `${name.replace(/[^A-Za-z]+/g, '_')}_${todayISO()}.xlsx`);
    } catch (e) { toast.error(errText(e, 'Could not make the file')); }
  };
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="assets-page">
      <PageHeader icon={Wrench} title="Assets & tools">
        {boss && can('module_assets', 'create') && <Button className="h-11 flex-1 bg-emerald-600 text-white hover:bg-emerald-700 sm:flex-none" onClick={() => setAdding(true)} data-testid="add-asset-btn"><Plus className="mr-1.5 h-4 w-4" />Add asset</Button>}
        {can('module_assets', 'export') && <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" className="h-11 px-3" aria-label="Download a list" data-testid="asset-reports"><Download className="h-4 w-4" /></Button></DropdownMenuTrigger><DropdownMenuContent align="end">{REPORTS.map((r) => <DropdownMenuItem key={r[0]} onSelect={() => download(r)} data-testid={`asset-report-${r[0]}`}>{r[1]}</DropdownMenuItem>)}</DropdownMenuContent></DropdownMenu>}
      </PageHeader>
      <Tiles>
        <Tile label="We have" value={ours.length} sub={boss ? `Worth ${money(Math.round(ours.reduce((t, a) => t + a.current_book_value, 0)))} now` : undefined} onClick={() => go({ show: '', kind: '' })} testid="asset-kpi-all" />
        <Tile label="With people" value={out.length} sub={late.length ? `${late.length} late to come back` : 'None late'} tone={late.length ? 'warn' : undefined} onClick={() => go({ show: late.length ? 'late' : 'issued' })} testid="asset-kpi-out" />
        <Tile label="Under repair" value={repair.length} onClick={() => go({ show: 'repair' })} testid="asset-kpi-repair" />
        <Tile label="Papers and services" value={papers.length} sub="Due within 30 days" tone={papers.some((p) => p.days_left < 0) ? 'bad' : papers.length ? 'warn' : undefined} testid="asset-kpi-papers" />
      </Tiles>
      {papers.length > 0 && <Card title="Runs out soon" className="!px-0 !pb-0 [&>div:first-child]:px-4" testid="compliance-banner"><ul className="divide-y divide-slate-100">{papers.slice(0, 8).map((p) => <li key={p.asset_id + p.field}><button type="button" onClick={() => go({ asset: p.asset_id })} className="flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left text-sm hover:bg-slate-50"><span className="text-slate-900">{p.what} of {p.name}</span><span className={`shrink-0 text-xs ${p.days_left < 0 ? 'text-rose-700' : 'text-amber-800'}`}>{paperText(p)}</span></button></li>)}</ul></Card>}
      <div className="grid grid-cols-2 gap-2 sm:flex">
        <div className="relative col-span-2 min-w-0 sm:flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Name, code, number or person" aria-label="Find an asset" className={box('pl-9')} data-testid="asset-search" /></div>
        <select value={mine ? 'mine' : view} onChange={(e) => go({ show: e.target.value === 'ours' ? '' : e.target.value })} aria-label="Where" className={box('sm:w-auto pr-8')} data-testid="asset-status-filter">{Object.entries(SHOW).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}<option value="mine">With me</option></select>
        <select value={kind} onChange={(e) => go({ kind: e.target.value })} aria-label="Kind" className={box('sm:w-auto pr-8')} data-testid="asset-category-filter"><option value="">Every kind</option>{kinds.map((k) => <option key={k} value={k}>{kindLabel(k)}</option>)}</select>
      </div>
      {shown.length === 0 ? <Empty icon={Wrench} title={find ? `Nothing matches “${find}”` : rows.length ? 'Nothing here' : 'Nothing entered yet'} text={rows.length ? undefined : 'Add the vehicles and tools first, so you know who has what.'} /> : <Card className="!p-0"><ul className="divide-y divide-slate-100" data-testid="assets-grid">{shown.map((a) => <li key={a.id}><button type="button" onClick={() => go({ asset: a.id })} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`asset-card-${a.id}`}>
        <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{a.name}</span><span className="block text-xs text-slate-500">{[a.asset_code, kindLabel(a.category), a.registration_number || a.serial_number].filter(Boolean).join(', ')}</span></span>
        <span className="shrink-0 text-right"><Chip tone={(STATE[a.status] || [])[1]}>{a.status === 'issued' ? a.assigned_to_name : (STATE[a.status] || [a.status_label])[0]}</Chip>{a.late_back_days > 0 ? <span className="mt-0.5 block text-xs text-rose-700">late by {a.late_back_days} {a.late_back_days === 1 ? 'day' : 'days'}</span> : a.expected_return_date && a.status === 'issued' ? <span className="mt-0.5 block text-xs text-slate-500">back by {fmtDate(a.expected_return_date, { day: 'numeric', month: 'short' })}</span> : null}</span></button></li>)}</ul></Card>}
      <AssetForm open={adding} onClose={() => setAdding(false)} onDone={(id) => { load(); go({ asset: id }); }} />
      <AssetSheet id={openId} canHand={canHand} canEdit={canEdit} canDelete={can('module_assets', 'delete')} onClose={() => go({ asset: '' })} onChanged={load} />
    </div>
  );
}
