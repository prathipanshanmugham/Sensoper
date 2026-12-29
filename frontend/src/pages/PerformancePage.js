/* Team performance: what each person sold, whom they visited and called, and the installations they were part of. Everything is
 * counted from the records; the monthly mark is the only thing a manager gives. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ChevronRight, Download, Trophy } from 'lucide-react';
import { toast } from 'sonner';
import { ownerAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { LocationScopeSelect, useLocationScope } from '../components/LocationScope';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Empty, Loading, PageHeader, PillTabs, Stars, Tile, Tiles, errText } from '../components/kit/PageBits';
import { Records, rupees, useSpan } from '../components/owner/bits';
import MarkDialog from '../components/people/MarkDialog';
import { compact } from './CeoReport';

// [key, tab, the figure, how it is written, the word under it]
const MEASURES = [
  ['sales_value', 'Sales', (p) => p.sales_value, (p) => compact(p.sales_value), (p) => `${p.sales} ${p.sales === 1 ? 'sale' : 'sales'}`],
  ['visits', 'Visits', (p) => p.visits, (p) => p.visits, (p) => [p.site_visits && `${p.site_visits} site`, p.lead_visits && `${p.lead_visits} to leads`, p.service_visits && `${p.service_visits} service`].filter(Boolean).join(', ')],
  ['installs', 'Installations', (p) => p.installs, (p) => p.installs, (p) => (p.installs_kw ? `${p.installs_kw} kW` : '')],
  ['calls', 'Calls', (p) => p.calls + p.asked_money, (p) => p.calls + p.asked_money, (p) => (p.asked_money ? `${p.asked_money} for money` : '')],
  ['reports', 'Daily reports', (p) => p.reports, (p) => (p.reports_due ? `${p.reports} of ${p.reports_due}` : p.reports), (p) => (p.present ? `${p.present} days present` : '')],
];
const ROLE = { admin: 'Admin', manager: 'Manager', staff: 'Staff', left: 'No login here' };
const KINDS = [['', 'All'], ['sale', 'Sales'], ['visit', 'Visits'], ['install', 'Installations'], ['call', 'Calls']];
const month = (m, long) => new Date(`${m}-01T00:00:00`).toLocaleDateString('en-IN', long ? { month: 'long', year: 'numeric' } : { month: 'short' });

function Months({ rows }) {
  const top = Math.max(1, ...rows.map((m) => m.sales_value));
  return (
    <div className="grid grid-cols-6 gap-2" role="img" aria-label={rows.map((m) => `${month(m.month, true)}: ${rupees(m.sales_value)}, ${m.installs} installations`).join('; ')} data-testid="perf-months">
      {rows.map((m) => (
        <div key={m.month} className="flex min-w-0 flex-col items-center" title={`${month(m.month, true)}: ${rupees(m.sales_value)}`}>
          <span className="flex h-20 w-full flex-col justify-end"><span className="mb-1 block text-center text-[11px] tabular-nums text-slate-600">{m.sales_value ? compact(m.sales_value).replace('₹', '') : ''}</span><span className="mx-auto block w-6 rounded-t bg-[#257de0]" style={{ height: `${m.sales_value ? Math.max(3, (m.sales_value / top) * 56) : 1}px` }} /></span>
          <span className="mt-1 w-full border-t border-slate-200 pt-1 text-center text-xs text-slate-600">{month(m.month)}</span>
          <span className="text-center text-[11px] text-slate-500">{m.installs ? `${m.installs} done` : ''}</span>
        </div>))}
    </div>
  );
}

function Person({ id, params, canMark, onMark, tick }) {
  const [p, setP] = useState(null);
  const [kind, setKind] = useState('');
  useEffect(() => { let off = false; setP(null); if (id && params) ownerAPI.person(id, params).then((r) => { if (!off) setP(r.data); }).catch((e) => { if (!off) { toast.error(errText(e, 'Could not load this person')); setP(false); } }); return () => { off = true; }; }, [id, params, tick]);
  if (p === null) return <Loading />;
  if (!p) return <Empty title="Could not load this person" />;
  const list = p.list.filter((x) => !kind || x.kind === kind), known = new Set(p.list.map((x) => x.kind));
  const facts = [['Sales', rupees(p.sales_value), `${MEASURES[0][4](p)}${p.profit > 0 ? `, profit ${rupees(p.profit)}` : ''}`], ['Visits', p.visits, MEASURES[1][4](p)], ['Installations', p.installs, [p.installs_kw && `${p.installs_kw} kW`, p.installs_sold && `${p.installs_sold} sold by them`].filter(Boolean).join(', ')], ['Calls', p.calls + p.asked_money, MEASURES[3][4](p)],
    ['Leads', p.leads, [p.leads_won && `${p.leads_won} won`, p.late_leads && `${p.late_leads} to call are late`].filter(Boolean).join(', ')], ['Quotations', p.quotes, p.win_rate != null ? `${p.win_rate}% won` : ''], ['Days present', p.present, ''], ['Daily reports', p.reports_due ? `${p.reports} of ${p.reports_due}` : p.reports, '']];
  return (
    <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4 pb-[max(1rem,env(safe-area-inset-bottom))]" data-testid="perf-person">
      <dl className="grid grid-cols-2 gap-x-4 gap-y-3">{facts.map(([l, v, sub]) => <div key={l}><dt className="text-xs text-slate-500">{l}</dt><dd className="text-lg font-semibold tabular-nums text-slate-900">{v}</dd>{sub && <dd className="text-xs text-slate-500">{sub}</dd>}</div>)}</dl>
      <section><h3 className="mb-2 text-sm font-semibold text-slate-900">Last six months</h3><Months rows={p.months} /></section>
      <section className="flex items-center justify-between gap-3 border-y border-slate-100 py-3"><div><h3 className="text-sm font-semibold text-slate-900">Mark for the month</h3>{p.mark ? <><Stars value={p.mark.score} size="lg" /><p className="text-xs text-slate-500">{month(p.mark.period, true)}{p.mark.by ? `, by ${p.mark.by}` : ''}{p.mark.notes ? `. ${p.mark.notes}` : ''}</p></> : <p className="text-xs text-slate-500">None yet in this period</p>}</div>
        {canMark && p.role !== 'left' && <Button variant="outline" className="h-11" onClick={() => onMark(p)} data-testid="perf-mark">Give a mark</Button>}</section>
      <section><h3 className="text-sm font-semibold text-slate-900">What they did</h3>
        {known.size > 1 && <div className="my-2"><PillTabs tabs={KINDS.filter(([k]) => !k || known.has(k))} value={kind} onChange={setKind} label="Kind" testid="perf-kind" /></div>}
        <Records rows={list.map((x) => ({ who: x.what, day: x.day, amount: x.amount, link: x.link }))} empty="Nothing is entered for this period." limit={12} testid="perf-list" /></section>
    </div>
  );
}

export default function PerformancePage() {
  const { user, isAdmin, isManager } = useAuth();
  const [sp, setSp] = useSearchParams();
  const scope = useLocationScope('performance_scope');
  const [params, picker] = useSpan('team', 'this_month');
  const [d, setD] = useState(null);
  const [by, setBy] = useState('sales_value');
  const [mark, setMark] = useState(null);
  const [tick, setTick] = useState(0);
  const open = sp.get('person');
  const go = (id) => setSp(id ? { person: id } : {}, { replace: true });
  const load = useCallback(() => { if (params && scope.ready) ownerAPI.team({ ...params, location_id: scope.locationId || undefined }).then((r) => setD(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the team')); setD((x) => x || false); }); }, [params, scope.ready, scope.locationId]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['sales', 'projects', 'leads'], load);
  const m = MEASURES.find(([k]) => k === by);
  const rows = useMemo(() => [...(d?.rows || [])].sort((a, b) => m[2](b) - m[2](a) || b.sales_value - a.sales_value || a.name.localeCompare(b.name)), [d, m]);
  if (d === null) return <Loading />;
  if (!d) return <div className="p-4"><Empty icon={Trophy} title="Could not load the team" /></div>;
  const t = d.total, top = Math.max(1, ...rows.map(m[2])), person = rows.find((x) => x.id === open);
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="performance-page">
      <PageHeader icon={Trophy} title="Team performance" sub={d.period.label}>{picker}{scope.locations.length > 1 && <div className="min-w-[9rem] flex-1 sm:w-48 sm:flex-none"><LocationScopeSelect scope={scope} testIdPrefix="perf-branch" className="h-11" /></div>}<Button asChild variant="outline" className="h-11"><Link to="/dashboard/reports?type=team_performance"><Download className="mr-1.5 h-4 w-4" />Excel or PDF</Link></Button></PageHeader>
      <Tiles>
        <Tile label="Sales" value={compact(t.sales_value)} sub={`${t.sales} ${t.sales === 1 ? 'sale' : 'sales'}`} testid="perf-sales" />
        <Tile label="Visits" value={t.visits} sub={`${t.calls} calls`} testid="perf-visits" />
        <Tile label="Installations finished" value={t.installs} sub={t.installs_kw ? `${t.installs_kw} kW` : 'None in this period'} testid="perf-installs" />
        <Tile label="Lead follow-ups late" value={t.late_leads} tone={t.late_leads ? 'warn' : undefined} sub={t.late_leads ? 'Today, over the whole team' : 'Nobody is waiting'} testid="perf-late" />
      </Tiles>
      <PillTabs tabs={MEASURES.map(([k, l]) => [k, l])} value={by} onChange={setBy} label="Order by" testid="perf-by" />
      {rows.length === 0 ? <Empty icon={Trophy} title="Nobody to show" /> : (
        <Card className="!p-0" testid="perf-rows"><ul className="divide-y divide-slate-100">{rows.map((p) => {
          const v = m[2](p), body = <>
            <span className="flex items-baseline gap-3"><span className="min-w-0 flex-1"><span className="flex flex-wrap items-baseline gap-x-2"><span className="text-sm font-semibold text-slate-900">{p.name}</span><span className="text-xs text-slate-500">{p.job || ROLE[p.role]}</span>{p.mark && <span className="self-center"><Stars value={p.mark.score} /></span>}</span></span>
              <span className="shrink-0 text-right"><span className="block text-base font-semibold tabular-nums text-slate-900">{m[3](p)}</span></span>{p.id && <ChevronRight className="h-4 w-4 shrink-0 self-center text-slate-300" />}</span>
            <span className="mt-1.5 block h-1.5 rounded-full bg-slate-100" aria-hidden="true"><span className="block h-1.5 rounded-full bg-[#257de0]" style={{ width: `${v > 0 ? Math.max(1.5, (v / top) * 100) : 0}%` }} /></span>
            <span className="mt-1.5 flex flex-wrap gap-x-4 gap-y-0.5 text-xs tabular-nums text-slate-600">{[m[4](p), by !== 'sales_value' && p.sales_value > 0 && `${compact(p.sales_value)} sold`, by !== 'visits' && p.visits > 0 && `${p.visits} ${p.visits === 1 ? 'visit' : 'visits'}`, by !== 'installs' && p.installs > 0 && `${p.installs} ${p.installs === 1 ? 'installation' : 'installations'}`, by !== 'calls' && p.calls + p.asked_money > 0 && `${p.calls + p.asked_money} calls`].filter(Boolean).map((x) => <span key={x}>{x}</span>)}
              {p.late_leads > 0 && <span className="text-amber-800">{p.late_leads} late to call</span>}{p.reports_due > 0 && p.reports < p.reports_due && by === 'reports' && <span className="text-amber-800">{p.reports_due - p.reports} missing</span>}</span></>;
          return <li key={p.key}>{p.id ? <button type="button" onClick={() => go(p.id)} className="block w-full px-4 py-3 text-left hover:bg-slate-50" data-testid={`perf-${p.id}`}>{body}</button> : <span className="block px-4 py-3">{body}</span>}</li>;
        })}</ul></Card>)}
      <p className="text-xs text-slate-500">Counted from what was entered: a site visit is a project started from the site, a visit to a lead or for service counts as well. An installation counts for its team, whoever wrote its site diary, and the person who sold it.</p>
      <Sheet open={!!open} onOpenChange={(o) => !o && go(null)}>
        <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="perf-sheet">
          <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="pr-6 font-['Outfit']">{person?.name || 'Performance'}</SheetTitle><SheetDescription className="text-xs">{[person && (person.job || ROLE[person.role]), d.period.label].filter(Boolean).join(', ')}</SheetDescription></SheetHeader>
          {open && <Person id={open} params={params} tick={tick} canMark={(isAdmin || isManager) && open !== user?.id && (isAdmin || person?.role !== 'admin')} onMark={(p) => setMark({ id: p.id, name: p.name })} />}
        </SheetContent>
      </Sheet>
      <MarkDialog user={mark} onClose={() => setMark(null)} onDone={() => { load(); setTick((x) => x + 1); }} />
    </div>
  );
}
