/* Company health score: one number out of 100, the five parts it is made of, and what pulls it down. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Activity, ChevronRight, SlidersHorizontal } from 'lucide-react';
import { toast } from 'sonner';
import { healthAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Card, Chip, Loading, PageHeader, errText } from '../components/kit/PageBits';
import { LocationScopeSelect, useLocationScope } from '../components/LocationScope';
import { money } from '../components/accounts/bits';
import TargetsDialog from '../components/health/TargetsDialog';

const TONE = { strong: ['Strong', 'green'], healthy: ['Healthy', 'green'], attention: ['Needs attention', 'amber'], critical: ['Weak', 'red'] };
const PARTS = { sales_growth: 'Sales and growth', profitability: 'Profit', cash_collections: 'Collecting money', operations: 'Work and stock', team_compliance: 'Team' };
const pct = (v) => (v == null ? '—' : `${v}%`);
// every measure: the facts behind it, and where to work on it
const FACT = {
  'Sales against the target so far': [(m) => `${money(m.this_month_revenue)} sold this month. By today it should be ${money(m.target_so_far)}.`, '/dashboard/leads'],
  'Growth on last month': [(m) => (m.mom_growth_pct == null ? 'Nothing was sold in the same days of last month.' : `${m.mom_growth_pct > 0 ? '+' : ''}${m.mom_growth_pct}% on the ${money(m.last_month_same_days)} sold in the same days of last month.`), '/dashboard/ceo-report'],
  'Quotations won': [(m) => `${pct(m.conversion_6m_pct)} of ${m.decided_6m} decided in six months.`, '/dashboard/quotations'],
  'Quotations waiting, against a month\'s target': [(m) => `${money(m.pipeline_value)} waiting for the customer’s answer.`, '/dashboard/quotations'],
  'Margin against the target': [(m) => `${pct(m.avg_margin_pct)} on average. You want ${m.target_margin_pct}%.`, '/dashboard/alerts'],
  'Sales below the lowest margin': [(m) => `${pct(m.below_min_margin_pct)} of the sales.`, '/dashboard/alerts'],
  'Sales with a known cost': [(m) => `${pct(m.cost_known_pct)}. The profit of the rest can’t be judged.`, '/dashboard/data-check'],
  'Average sale': [(m) => `${money(m.avg_ticket_size)} each.`, '/dashboard/sales'],
  'Overdue share': [(m) => `${money(m.overdue)} of the ${money(m.outstanding)} due is late.`, '/dashboard/credits?section=dues'],
  'Days of sales owed': [(m) => (m.days_of_sales_owed == null ? 'No sales in three months.' : `Customers owe as much as we sell in ${Math.round(m.days_of_sales_owed)} days.`), '/dashboard/credits?section=dues'],
  'Owed by the biggest customer': [(m) => `${pct(m.top_debtor_share_pct)} of all dues.`, '/dashboard/credits?section=dues'],
  'Projects finished on time': [(m) => (m.finished_6m ? `${pct(m.on_time_delivery_pct)} of ${m.finished_6m} within ${m.limit_days} days.` : 'None finished in six months.'), '/dashboard/projects'],
  'Approvals waiting over 3 days': [(m) => `${m.waiting_over_3_days} of ${m.pending_approvals} waiting.`, '/dashboard/approvals'],
  'Stock items running low': [(m) => `${m.low_stock_items} at or below their warning level.`, '/dashboard/inventory?show=low'],
  'Goods sent back to brands': [(m) => `${m.returns_6m} in six months.`, '/dashboard/returns'],
  'Sales resting on one person': [(m) => `${pct(m.top_staff_revenue_share_pct)} of sales come from one person.`, '/dashboard/ceo-report'],
  'Daily reports sent': [(m) => (m.daily_reports_due ? `${m.daily_reports_sent} of ${m.daily_reports_due} in 30 days.` : 'Nobody has to send one.'), '/dashboard/daily-report?tab=team'],
  'Audits closed': [(m) => (m.audits_30d ? `${m.audits_closed_30d} of ${m.audits_30d} in 30 days.` : 'No audit in 30 days.'), '/dashboard/audits'],
};
const color = (v) => (v == null ? 'bg-slate-200' : v >= 65 ? 'bg-emerald-600' : v >= 50 ? 'bg-amber-500' : 'bg-rose-500');
const Bar = ({ v, className = 'h-2' }) => <span className={`block overflow-hidden rounded-full bg-slate-100 ${className}`}><span className={`block h-full rounded-full ${color(v)}`} style={{ width: `${Math.max(v || 0, v == null ? 0 : 2)}%` }} /></span>;

export default function HealthScorePage() {
  const { isAdmin } = useAuth();
  const scope = useLocationScope('ceo_location_scope');
  const [d, setD] = useState(null);
  const [past, setPast] = useState([]);
  const [targets, setTargets] = useState(false);
  const closeTargets = useCallback(() => setTargets(false), []);
  const load = useCallback(() => { if (scope.ready) healthAPI.score(scope.locationId ? { location_id: scope.locationId } : {}).then((r) => setD(r.data)).catch((e) => toast.error(errText(e, 'Could not work out the score'))); }, [scope.ready, scope.locationId]);
  useEffect(() => { load(); }, [load]);
  // the score is kept once a month, so the page can show how it moved
  useEffect(() => { healthAPI.snapshot().catch(() => {}).then(() => healthAPI.getHistory(12)).then((r) => setPast(r.data || [])).catch(() => {}); }, []);
  if (!d) return <Loading />;
  const [word, tone] = TONE[d.band] || [d.verdict, 'slate'];
  const line = (name, part) => { const f = FACT[name]; return f ? [f[0](d.pillars[part].metrics), f[1]] : ['', null]; };
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="health-page">
      <PageHeader icon={Activity} title="Company health score">
        <div className="w-full sm:w-56"><LocationScopeSelect scope={scope} testIdPrefix="health-location" className="h-11" /></div>
        {isAdmin && <Button variant="outline" className="h-11" onClick={() => setTargets(true)} data-testid="health-targets"><SlidersHorizontal className="mr-1.5 h-4 w-4" />Targets</Button>}
      </PageHeader>
      <Card testid="health-score">
        <div className="grid gap-6 md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
          <div>
            <p className="flex flex-wrap items-baseline gap-2"><span className="font-['Outfit'] text-5xl font-semibold tabular-nums tracking-tight text-slate-900" data-testid="health-number">{Math.round(d.score)}</span><span className="text-sm text-slate-500">out of 100</span><Chip tone={tone}>{word}</Chip></p>
            <Bar v={d.score} className="mt-3 h-3" />
            <p className="mt-2 text-xs text-slate-500">50 needs attention, 65 is healthy, 80 is strong. Measured against {d.target_used.source === 'location' ? 'the branch’s' : 'the company’s'} target of {money(d.target_used.monthly_revenue_target)} a month.</p>
            {past.length > 1 && !scope.locationId && <div className="mt-4" data-testid="health-history"><p className="text-xs text-slate-500">Each month</p><div className="mt-1 flex h-16 items-end gap-1.5">{past.map((m) => <span key={m.month} className="flex min-w-0 flex-1 flex-col items-center gap-1" title={`${m.month}: ${Math.round(m.score)}`}><span className="text-[10px] tabular-nums text-slate-600">{Math.round(m.score)}</span><span className={`w-full max-w-[28px] rounded-t-[4px] ${color(m.score)}`} style={{ height: `${Math.max(m.score * 0.36, 2)}px` }} /><span className="text-[10px] text-slate-500">{new Date(`${m.month}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'short' })}</span></span>)}</div></div>}
          </div>
          <div><p className="text-sm font-semibold text-slate-900">What pulls it down most</p>
            <ol className="mt-1 divide-y divide-slate-100">{d.dragging.map((x) => { const [text, to] = line(x.name, x.pillar); return <li key={x.name}><Link to={to || '#'} className="flex items-start gap-2 py-2 text-sm hover:bg-slate-50"><span className="min-w-0 flex-1"><span className="block text-slate-900">{x.name.replace(/, against.*$/, '')}</span><span className="block text-xs text-slate-500">{text}</span></span><ChevronRight className="mt-1 h-4 w-4 shrink-0 text-slate-300" /></Link></li>; })}</ol>
          </div>
        </div>
      </Card>
      <div className="grid gap-4 md:grid-cols-2">{Object.entries(PARTS).map(([k, title]) => { const p = d.pillars[k]; if (!p) return null; return (
        <Card key={k} title={title} sub={p.weight ? `${p.weight}% of the score` : 'Not part of the score'} testid={`pillar-${k}`} action={<span className="font-['Outfit'] text-2xl font-semibold tabular-nums text-slate-900">{p.score == null ? '—' : Math.round(p.score)}</span>}>
          <ul className="space-y-3">{p.components.map((c) => { const [text, to] = line(c.name, k); return (
            <li key={c.name}><Link to={to || '#'} className="block rounded-md hover:bg-slate-50"><span className="flex items-baseline justify-between gap-3 text-sm"><span className="min-w-0 text-slate-800">{c.name.replace(/, against.*$/, '')}</span><span className="shrink-0 tabular-nums text-slate-600">{c.score == null ? 'Not counted' : Math.round(c.score)}</span></span><span className="mt-1 block"><Bar v={c.score} className="h-1.5" /></span><span className="mt-1 block text-xs text-slate-500">{text}</span></Link></li>); })}</ul>
        </Card>); })}</div>
      <TargetsDialog open={targets} onClose={closeTargets} onSaved={load} />
    </div>
  );
}
