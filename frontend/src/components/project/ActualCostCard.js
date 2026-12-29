/* What the project really cost against its quotation: goods sent to the site, subcontractors, and money spent for it.
 * Admins see the profit; whoever works in Accounts sees and enters the site's costs. Worked out in backend/project_costs.py. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, Loader2, Lock, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { projectCostsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import { Card, Chip, box, errText, fmtDate } from '../kit/PageBits';
import { money, num } from '../accounts/bits';
import { SpendDialog } from '../accounts/MoneyDialogs';

const round = (v) => money(Math.round(v));
const DAY = { day: 'numeric', month: 'short' };
const list = (rows) => rows.map((m) => (m.cost == null ? m.what : `${m.what} ${round(m.cost)}`)).join(', ');

function OwnDay({ d, onSaved }) {
  const [v, setV] = useState(d.own_day_cost ? String(d.own_day_cost) : '');
  const [busy, setBusy] = useState(false);
  const save = async () => { setBusy(true); try { await projectCostsAPI.settings({ own_day_cost: num(v) || 0 }); toast.success(num(v) > 0 ? 'Our own team’s days count now' : 'Our own team’s days are left out'); onSaved(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); } };
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 text-sm text-slate-600">
      <span>Our own people were here {d.own_days} day{d.own_days === 1 ? '' : 's'} (site diary). One person’s day costs ₹</span>
      <input type="number" min="0" step="any" inputMode="decimal" value={v} onChange={(e) => setV(e.target.value)} aria-label="Cost of one person's day" className={box('h-9 w-24 px-2 text-right')} data-testid="own-day-cost" />
      <Button variant="outline" size="sm" className="h-9" disabled={busy || (num(v) || 0) === d.own_day_cost} onClick={save}>{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button>
    </div>
  );
}

function Lines({ rows }) {
  return <ul className="space-y-1.5 border-b border-slate-100 bg-slate-50 px-3 py-2 text-xs">{rows.map((x, i) => (
    <li key={i} className="flex items-start gap-2"><span className="min-w-0 flex-1 text-slate-700">{x.qty && x.part === 'material' ? `${x.qty.toLocaleString('en-IN')} × ` : ''}{x.link ? <Link to={x.link} className="hover:underline">{x.what}</Link> : x.what}<span className="block text-slate-500">{[x.from, x.day && fmtDate(x.day, DAY)].filter(Boolean).join(', ')}</span></span><span className="shrink-0 tabular-nums text-slate-900">{x.cost == null ? <span className="text-amber-800">No cost on the item</span> : round(x.cost)}</span></li>))}</ul>;
}

export default function ActualCostCard({ project }) {
  const { isAdmin, can } = useAuth();
  const [d, setD] = useState(null);
  const [why, setWhy] = useState('');
  const [open, setOpen] = useState('');
  const [spend, setSpend] = useState(false);
  const { id } = project, name = project.customer?.name, books = can('module_credits');
  const load = useCallback(() => (isAdmin ? projectCostsAPI.actual(id) : projectCostsAPI.site(id)).then((r) => { setD(r.data); setWhy(''); }).catch((e) => setWhy(errText(e, 'Could not work it out'))), [id, isAdmin]);
  useEffect(() => { if (isAdmin || books) load(); }, [load, isAdmin, books]);
  useLiveRefresh(['money', 'deliveries', 'purchases', 'partners', 'inventory', 'projects'], () => { if (isAdmin || books) load(); });
  if (!isAdmin && !books) return null;
  const add = can('module_credits', 'create') && <Button variant="outline" className="h-10" onClick={() => setSpend(true)} data-testid="site-cost-add"><Plus className="mr-1.5 h-4 w-4" />Add a cost</Button>;
  const dialog = <SpendDialog open={spend} project={{ id, label: name || project.reference_number }} onClose={() => setSpend(false)} onDone={load} />;
  if (!isAdmin) return (
    <Card title="Spent for this site" sub="Transport, labour, fees and other costs entered in Accounts" action={add} testid="site-costs-card">
      {why ? <p className="text-sm text-rose-700">{why}</p> : !d ? null : d.rows.length === 0 ? <p className="text-sm text-slate-600">Nothing entered yet.</p> : <ul className="divide-y divide-slate-100 text-sm">{d.rows.map((r) => <li key={r.id} className="flex items-start gap-3 py-2"><span className="min-w-0 flex-1">{r.what || r.type_label}<span className="block text-xs text-slate-500">{[r.type_label, fmtDate(r.day, DAY), r.by].filter(Boolean).join(', ')}</span></span><span className="tabular-nums">{money(r.amount)}</span></li>)}<li className="flex justify-between py-2 font-semibold"><span>Total</span><span className="tabular-nums">{money(d.total)}</span></li></ul>}
      {dialog}
    </Card>
  );
  const gap = d && d.quoted_profit != null ? Math.round(d.profit - d.quoted_profit) : null;
  return (
    <Card title={<span className="flex items-center gap-1.5">Real cost and profit<Lock className="h-3.5 w-3.5 text-slate-400" /></span>} sub={d && !d.finished ? 'So far. The job isn’t finished.' : 'Only admins see this'} action={add} testid="actual-cost-card">
      {why ? <p className="text-sm text-rose-700">{why}</p> : !d ? null : <>
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className={`font-['Outfit'] text-2xl font-semibold tabular-nums ${d.profit < 0 ? 'text-rose-700' : 'text-slate-900'}`} data-testid="actual-profit">{d.not_known.length ? 'Not known yet' : round(d.profit)}</span>
          {!d.not_known.length && d.margin_pct != null && <span className="text-sm text-slate-600">{d.margin_pct}% of {round(d.price)}</span>}
          {!d.not_known.length && gap != null && Math.abs(gap) >= 1 && <Chip tone={gap < 0 ? 'amber' : 'green'}>{round(Math.abs(gap))} {gap < 0 ? 'less' : 'more'} than quoted</Chip>}
        </div>
        {d.not_known.length > 0 && <p className="mt-1 text-sm text-amber-900">Nobody has entered what this cost: {d.not_known.slice(0, 5).join(', ')}.</p>}
        {d.missing.some((m) => m.cost != null) && <p className="mt-1 text-sm text-slate-600" data-testid="actual-missing">{d.finished ? 'Nothing is entered for these' : 'Still to come'}, so {d.missing.length === 1 ? 'it counts' : 'they count'} at the quoted cost: {list(d.missing.filter((m) => m.cost != null))}.</p>}
        <div className="mt-3 overflow-hidden rounded-lg border border-slate-200 text-sm">
          <div className="grid grid-cols-[minmax(0,1fr)_5.5rem_5.5rem_1.25rem] gap-2 border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-500"><span>Before GST</span><span className="text-right">Quoted</span><span className="text-right">Real</span><span /></div>
          {d.parts.map((p) => { const rows = d.lines.filter((x) => x.part === p.key), on = open === p.key; return (
            <div key={p.key}>
              <button type="button" disabled={!rows.length} onClick={() => setOpen(on ? '' : p.key)} aria-expanded={on} className="grid w-full grid-cols-[minmax(0,1fr)_5.5rem_5.5rem_1.25rem] items-center gap-2 border-b border-slate-100 px-3 py-2 text-left enabled:hover:bg-slate-50" data-testid={`actual-${p.key}`}>
                <span className="text-slate-800">{p.label}</span><span className="text-right tabular-nums text-slate-600">{p.quoted > 0 ? round(p.quoted) : p.quoted_known ? '—' : 'Not known'}</span>
                <span className={`text-right tabular-nums ${p.quoted_known && p.quoted > 0 && p.actual > p.quoted * 1.02 ? 'font-medium text-amber-800' : 'text-slate-900'}`}>{p.actual > 0 ? round(p.actual) : p.missing > 0 ? 'Not entered' : '—'}</span><ChevronDown className={`h-4 w-4 text-slate-400 transition-transform ${on ? 'rotate-180' : ''} ${rows.length ? '' : 'invisible'}`} />
              </button>
              {on && <Lines rows={rows} />}
            </div>); })}
          <div className="grid grid-cols-[minmax(0,1fr)_5.5rem_5.5rem_1.25rem] gap-2 px-3 py-2 font-semibold"><span>Total cost</span><span className="text-right tabular-nums">{d.quoted_known ? round(d.quoted_cost) : '—'}</span><span className="text-right tabular-nums" data-testid="actual-total">{round(d.actual_cost)}</span><span /></div>
        </div>
        {d.own_days > 0 && <OwnDay d={d} onSaved={load} />}
      </>}
      {dialog}
    </Card>
  );
}
