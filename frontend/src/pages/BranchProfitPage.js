/* Branch profit: what each branch sold, what that cost, what the branch spent to run, and what is left. */
import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ChevronRight, Download, Store } from 'lucide-react';
import { toast } from 'sonner';
import { ownerAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Empty, Loading, PageHeader, Tile, Tiles, errText } from '../components/kit/PageBits';
import { Line, Records, rupees, tone, useSpan } from '../components/owner/bits';
import { compact } from './CeoReport';

const STREAM = { sales: 'Direct sales', projects: 'Solar projects', online: 'Online orders', amc: 'Maintenance contracts' };

/** Left over against the best and the worst branch: to the right of the line it earned, to the left it cost. */
function Bar({ value, up, down }) {
  const whole = up + down || 1, zero = (down / whole) * 100, w = (Math.abs(value) / whole) * 100;
  return (
    <span className="relative block h-2 w-full overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
      <span className={`absolute top-0 h-2 ${value < 0 ? 'rounded-l-full bg-rose-500' : 'rounded-r-full bg-emerald-600'}`} style={{ width: `${Math.max(value ? 1 : 0, w)}%`, left: `${value < 0 ? zero - w : zero}%` }} />
      {down > 0 && <span className="absolute top-0 h-2 w-px bg-slate-500" style={{ left: `${zero}%` }} />}
    </span>
  );
}

function Detail({ b, shared, admin }) {
  return (
    <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4 pb-[max(1rem,env(safe-area-inset-bottom))]" data-testid="branch-detail">
      <ul>
        <Line label="Sold, without GST" value={b.net} note={`${rupees(b.sales)} with GST, ${b.count} ${b.count === 1 ? 'sale' : 'sales'}${b.projects ? `, ${b.projects} of them ${b.projects === 1 ? 'a project' : 'projects'}` : ''}`} />
        <Line label="What the goods and sites cost" value={b.net - b.unknown - b.gross} minus />
        {b.unknown > 0 && <Line label="Sales whose cost isn’t known" value={b.unknown} minus note="Left out until the cost is entered" link={admin ? '/dashboard/data-check?group=costs' : undefined} />}
        <Line label={b.margin_pct != null ? `Gross profit, ${b.margin_pct}%` : 'Gross profit'} value={b.gross} sum />
        {b.kinds.map((k) => <Line key={k.key} label={k.key === 'operational_expense' ? 'Rent, travel and other running costs' : k.label} value={k.value} minus />)}
        <Line label="Left over" value={b.result} sum />
        {b.share > 0 && shared && <><Line label="Its part of the shared costs" value={b.share} minus note="By its part of the sales" /><Line label="Left after shared costs" value={b.after_share} sum /></>}
      </ul>
      {b.streams.length > 1 && <section><h3 className="text-sm font-semibold text-slate-900">What it sold, with GST</h3><Records rows={b.streams.map((s) => ({ who: STREAM[s.key] || s.key, amount: s.value }))} /></section>}
      <section><h3 className="text-sm font-semibold text-slate-900">Profit of each sale</h3><Records rows={b.lines.map((x) => ({ who: x.customer, what: `${x.ref || ''}${x.profit == null ? `, sold for ${rupees(x.net)}` : ''}`.replace(/^, /, ''), day: x.day, amount: x.profit, link: x.link }))} empty="Nothing sold in this period." testid="branch-sales" />
        {b.lines.some((x) => x.profit == null) && <p className="text-xs text-slate-500">Without an amount: the cost isn’t known.</p>}</section>
      <section><h3 className="text-sm font-semibold text-slate-900">What it spent</h3><Records rows={b.spent.map((x) => ({ who: x.what, what: x.kind, day: x.day, amount: x.amount }))} empty="Nothing entered in this period." testid="branch-spent" /></section>
      <dl className="grid grid-cols-2 gap-3 border-t border-slate-200 pt-4 text-sm"><div><dt className="text-xs text-slate-500">Money received</dt><dd className="font-semibold tabular-nums">{rupees(b.collected)}</dd></div><div><dt className="text-xs text-slate-500">Customers owe today</dt><dd className="font-semibold tabular-nums">{rupees(b.owed)}{b.late > 0 && <span className="block text-xs font-normal text-rose-700">{rupees(b.late)} of it late</span>}</dd></div></dl>
    </div>
  );
}

export default function BranchProfitPage() {
  const { isAdmin } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [params, picker] = useSpan('branches', 'this_fy');
  const [d, setD] = useState(null);
  const [shared, setShared] = useState(false);
  const open = sp.get('branch');
  const go = (id) => { const n = new URLSearchParams(window.location.search); if (id) n.set('branch', id); else n.delete('branch'); setSp(n, { replace: true }); };
  const load = useCallback(() => { if (params) ownerAPI.branches(params).then((r) => setD(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the branches')); setD((x) => x || false); }); }, [params]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['sales', 'projects', 'accounts'], load);
  if (d === null) return <Loading />;
  if (!d) return <div className="p-4"><Empty icon={Store} title="Could not load the branches" /></div>;
  const t = d.total, none = d.none, rows = [...d.branches, ...(none ? [none] : [])], left = (b) => (shared && b.after_share != null ? b.after_share : b.result);
  const canShare = !!none?.costs && d.branches.some((b) => b.share > 0), list = shared && none ? d.branches : rows;
  const up = Math.max(0, ...list.map(left)), down = Math.max(0, ...list.map((b) => -left(b)));
  const row = rows.find((b) => (b.id || 'none') === open);
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="branch-profit-page">
      <PageHeader icon={Store} title="Branch profit" sub={d.period.label}>{picker}<Button asChild variant="outline" className="h-11"><Link to="/dashboard/reports?type=branch_profit"><Download className="mr-1.5 h-4 w-4" />Excel or PDF</Link></Button></PageHeader>
      <Tiles>
        <Tile label="Sold, without GST" value={compact(t.net)} sub={`${t.count} ${t.count === 1 ? 'sale' : 'sales'}`} testid="bp-net" />
        <Tile label="Gross profit" value={compact(t.gross)} sub={t.margin_pct != null ? `${t.margin_pct}% of what was sold` : 'No cost is known yet'} testid="bp-gross" />
        <Tile label="Running costs" value={compact(t.costs)} sub="Salaries, rent, travel, interest" testid="bp-costs" />
        <Tile label="Left over" value={compact(t.result)} tone={t.result < 0 ? 'bad' : 'good'} sub={t.result < 0 ? 'Costs were more than the profit' : 'After running costs'} testid="bp-result" />
      </Tiles>
      {none && (none.count > 0 || none.costs > 0) && isAdmin && (
        <Link to="/dashboard/data-check?group=company" className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950 hover:border-amber-300" data-testid="bp-none">
          <span className="flex-1">{[none.count > 0 && `${none.count} ${none.count === 1 ? 'sale' : 'sales'} for ${rupees(none.sales)}`, none.costs > 0 && `${rupees(none.costs)} of costs`].filter(Boolean).join(' and ')} {none.count + (none.costs > 0 ? 1 : 0) === 1 && !none.costs ? 'has' : 'have'} no branch. <span className="font-medium underline">Give them one</span></span><ChevronRight className="mt-0.5 h-4 w-4 shrink-0" />
        </Link>)}
      {list.length === 0 ? <Empty icon={Store} title="No branch yet" text="Add your branches under Settings, Branches." /> : (
        <Card className="!p-0" testid="bp-list">
          {canShare && <label className="flex min-h-[44px] items-center gap-3 border-b border-slate-100 px-4 text-sm text-slate-800"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={shared} onChange={(e) => setShared(e.target.checked)} data-testid="bp-share" />Share out the {rupees(none.costs)} of costs that belong to no branch, by sales</label>}
          <div className="hidden grid-cols-[minmax(0,1.3fr)_repeat(4,minmax(0,1fr))_1rem] gap-3 border-b border-slate-100 px-4 py-2 text-xs font-medium text-slate-500 md:grid"><span>Branch</span><span className="text-right">Sold</span><span className="text-right">Gross profit</span><span className="text-right">Running costs</span><span className="text-right">Left over</span><span /></div>
          <ul className="divide-y divide-slate-100">{list.map((b) => (
            <li key={b.id || 'none'}><button type="button" onClick={() => go(b.id || 'none')} className="block w-full px-4 py-3 text-left hover:bg-slate-50" data-testid={`bp-${b.name}`}>
              <span className="grid grid-cols-[minmax(0,1fr)_auto_1rem] items-baseline gap-x-3 md:grid-cols-[minmax(0,1.3fr)_repeat(4,minmax(0,1fr))_1rem]">
                <span className={`truncate text-sm font-semibold ${b.id ? 'text-slate-900' : 'text-slate-600'}`}>{b.name}</span>
                <span className="hidden text-right text-sm tabular-nums text-slate-700 md:block">{rupees(b.net)}</span>
                <span className="hidden text-right text-sm tabular-nums text-slate-700 md:block">{rupees(b.gross)}{b.margin_pct != null && <span className="block text-xs text-slate-500">{b.margin_pct}%</span>}</span>
                <span className="hidden text-right text-sm tabular-nums text-slate-700 md:block">{rupees(shared ? b.costs + (b.share || 0) : b.costs)}</span>
                <span className={`text-right text-base font-semibold tabular-nums md:text-sm ${tone(left(b))}`}>{rupees(left(b))}</span><ChevronRight className="h-4 w-4 self-center text-slate-300" />
              </span>
              <span className="mt-2 block"><Bar value={left(b)} up={up} down={down} /></span>
              <span className="mt-1.5 block text-xs text-slate-500 md:hidden">Sold {compact(b.net)}, gross profit {compact(b.gross)}, costs {compact(shared ? b.costs + (b.share || 0) : b.costs)}</span>
              {b.unknown > 0 && <span className="mt-1 block text-xs text-amber-800">{compact(b.unknown)} of its sales have no cost yet, so their profit isn’t in here</span>}
            </button></li>))}</ul>
        </Card>)}
      <p className="text-xs text-slate-500">A sale belongs to the branch it was made for, a salary to the branch of the person, an expense to the branch chosen when it was entered. A project counts with its real cost; what nobody has entered yet counts as quoted.</p>
      <Sheet open={!!row} onOpenChange={(o) => !o && go(null)}>
        <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="branch-sheet">
          <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="pr-6 font-['Outfit']">{row?.name}</SheetTitle><SheetDescription className="text-xs">{d.period.label}</SheetDescription></SheetHeader>
          {row && <Detail b={row} shared={canShare} admin={isAdmin} />}
        </SheetContent>
      </Sheet>
    </div>
  );
}
