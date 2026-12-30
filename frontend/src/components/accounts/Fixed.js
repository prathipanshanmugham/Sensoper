/* Accounts → Fixed costs: rent, EB, software, insurance and the like. What is to be paid or was never entered, renewals to come, the
 * list, and what all of it takes each month. A payment is an ordinary expense, so it counts once everywhere (backend/fixed_costs.py). */
import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ChevronRight, Plus, Repeat } from 'lucide-react';
import { toast } from 'sonner';
import { fixedAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Card, Chip, Empty, Loading, Tile, errText, fmtDate, inrShort, todayISO } from '../kit/PageBits';
import { money } from './bits';
import { CostForm, PayForm } from './FixedForms';
import FixedSheet from './FixedSheet';

const D = { day: 'numeric', month: 'short' }, DY = { day: 'numeric', month: 'short', year: 'numeric' };
const DOT = { paid: 'bg-emerald-500', part: 'bg-amber-400', late: 'bg-rose-500', due: 'bg-amber-400', skipped: 'bg-slate-300' };
const n = (c, one, many = `${one}s`) => `${c} ${c === 1 ? one : many}`;
export const when = (d) => (d === 0 ? 'today' : d === 1 ? 'tomorrow' : d > 0 ? `in ${d} days` : d === -1 ? 'yesterday' : `${-d} days ago`);
const months = (days) => { const y = todayISO().slice(0, 4), l = days.map((d) => (d.due.startsWith(y) ? d.label.split(' ')[0] : d.label)); return l.length > 4 ? `${l.slice(0, 3).join(', ')} and ${l.length - 3} more` : l.join(', '); };
/** One press is enough when nothing has to be asked: one due day around today, a known amount and way of paying. */
const quick = (v) => v.open.length === 1 && !v.varies && !!v.paid_by && v.open[0].state !== 'part' && v.open[0].days >= -7;

function ToPay({ v, may, busy, onQuick, onPay, onLink, onOpen }) {
  const late = v.open.filter((d) => d.state === 'late'), next = v.open.find((d) => d.state === 'due'), d = v.open[0], maybe = v.open.filter((x) => x.maybe);
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3" data-testid={`fixed-topay-${v.id}`}>
      <button type="button" onClick={() => onOpen(v.id)} className="flex min-w-0 flex-1 basis-full items-start gap-3 text-left sm:basis-0">
        <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{v.name}{v.branch ? `, ${v.branch}` : ''}</span>
          <span className={`block text-xs ${late.length ? 'text-rose-700' : 'text-slate-500'}`}>{v.open.length === 1 ? (d.state === 'part' ? `${money(d.paid)} paid, the rest was due on ${fmtDate(d.due, D)}` : `Due ${fmtDate(d.due, D)}, ${when(d.days)}`) : late.length ? `Missed: ${months(late)}` : `Due ${v.open.map((x) => fmtDate(x.due, D)).join(' and ')}`}</span>
          {v.open.length > 1 && late.length > 0 && next && <span className="block text-xs text-slate-500">Next due {fmtDate(next.due, D)}, {when(next.days)}</span>}</span>
        <span className="shrink-0 text-right"><span className="block text-sm font-semibold tabular-nums text-slate-900">{v.varies ? 'About ' : ''}{money(v.open_amount)}</span>{v.open.length > 1 && <span className="block text-xs text-slate-500">{v.open.length} × {money(v.amount)}</span>}</span>
      </button>
      {maybe.map((x) => <div key={x.due} className="flex basis-full flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-sky-50 px-3 py-2 text-xs text-sky-900 sm:order-last" data-testid={`fixed-maybe-${x.due}`}><span className="min-w-0 flex-1 basis-48">{money(x.maybe.amount)} for “{x.maybe.what}” was entered on {fmtDate(x.maybe.day, D)}. Was that {x.label}?</span>{may && <button type="button" onClick={() => onLink(v.id, x)} className="h-9 rounded-md border border-sky-300 bg-white px-3 font-medium text-sky-900 hover:bg-sky-100" data-testid={`fixed-maybe-yes-${x.due}`}>Yes, that was it</button>}</div>)}
      {may && <div className="flex flex-wrap gap-2 sm:w-[17rem] sm:justify-end">{quick(v) ? <>
        <Button className="h-10 bg-emerald-600 px-4 text-white hover:bg-emerald-700" disabled={busy} onClick={() => onQuick(v)} data-testid={`fixed-paid-${v.id}`}>Paid today</Button>
        <Button variant="ghost" className="h-10 px-2 text-slate-600" onClick={() => onPay(v)} data-testid={`fixed-other-${v.id}`}>Other day or amount</Button></>
        : <Button variant="outline" className="h-10 px-4" onClick={() => onPay(v)} data-testid={`fixed-paid-${v.id}`}>{v.open.length > 1 ? 'Enter what was paid' : 'Paid'}</Button>}</div>}
    </li>
  );
}

function Row({ v, onOpen }) {
  const late = v.open.filter((d) => d.state === 'late').length;
  return (
    <li><button type="button" onClick={() => onOpen(v.id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`fixed-row-${v.id}`}>
      <span className="min-w-0 flex-1"><span className={`block truncate text-sm font-medium ${v.stopped ? 'text-slate-500' : 'text-slate-900'}`}>{v.name}{v.branch ? <span className="font-normal text-slate-500">, {v.branch}</span> : null}</span>
        <span className="block text-xs text-slate-500">{v.kind_label}{!v.stopped && v.next_due ? `, next ${fmtDate(v.next_due, v.next_due.slice(0, 4) === todayISO().slice(0, 4) ? D : DY)}` : ''}</span>
        {v.recent.length > 0 && <span className="mt-1.5 flex gap-1" role="img" aria-label={`Of the last ${v.recent.length}: ${v.recent.filter((d) => d.state === 'paid').length} paid`}>{v.recent.map((d) => <span key={d.due} title={d.label} className={`h-2 w-3 rounded-sm ${DOT[d.state]}`} />)}</span>}</span>
      <span className="shrink-0 text-right"><span className="block text-sm font-semibold tabular-nums text-slate-900">{v.varies ? '≈ ' : ''}{money(v.amount)}</span><span className="block text-xs text-slate-500">{v.every_label}</span>
        <Chip className="mt-1" tone={v.stopped ? 'slate' : late ? 'red' : v.state === 'due' ? 'amber' : 'green'}>{late ? `${late} missed` : v.stopped ? 'Stopped' : v.state === 'due' ? 'To pay' : 'Up to date'}</Chip></span>
      <ChevronRight className="h-4 w-4 shrink-0 text-slate-300" />
    </button></li>
  );
}

/** What goes out whatever is sold, and the sales needed to cover it. Admins only: salaries and loans are in it. */
function EveryMonth({ m }) {
  const all = m.parts.length > 1;
  return (
    <Card title="Goes out every month" sub="Whatever is sold" testid="fixed-every-month">
      <dl className="divide-y divide-slate-100 text-sm">
        {m.parts.map((p) => <div key={p.key} className="flex items-baseline justify-between gap-3 py-2"><dt className="text-slate-700">{p.label}{p.note && <span className="block text-xs text-slate-500">{p.note}</span>}</dt><dd className="shrink-0 tabular-nums text-slate-900">{money(p.amount)}</dd></div>)}
        {all && <div className="flex items-baseline justify-between gap-3 py-2 font-semibold text-slate-900"><dt>Together</dt><dd className="tabular-nums">{money(m.total)}</dd></div>}
      </dl>
      <div className="mt-2 rounded-lg bg-slate-50 px-3 py-2.5 text-sm text-slate-700" data-testid="fixed-sales-needed">
        {m.sales_for_all ? <><p className="font-['Outfit'] text-lg font-semibold tabular-nums text-slate-900">About {inrShort(m.sales_for_all)} of sales a month</p><p>are needed to cover {all ? `all of it, before GST. The fixed costs alone need ${inrShort(m.sales_for_fixed)}` : 'the fixed costs, before GST'}. That is at this year’s gross margin of {m.margin_pct}%{m.known < m.sold - 1 ? `, known so far for ${inrShort(m.known)} of the ${inrShort(m.sold)} sold` : ''}.</p></>
          : <p>{m.margin_pct == null ? 'The sales needed to cover this can be worked out once the cost of what was sold is known.' : `This year’s sales have left no gross profit (${m.margin_pct}%), so no amount of sales covers this at these prices.`} <Link to="/dashboard/data-check" className="font-medium text-emerald-700 hover:underline">See Data check</Link></p>}
      </div>
      {m.missing.length > 0 && <p className="mt-2 text-xs text-slate-500">{m.missing.includes('salaries') && <>No salaries are in this: Payroll has no month that is approved. </>}{m.missing.includes('overdraft') && <>The overdraft’s interest isn’t in this until somebody enters how much of it is used. <Link to="/dashboard/loans" className="font-medium text-emerald-700 hover:underline">Enter it</Link></>}</p>}
    </Card>
  );
}

export default function Fixed({ refresh, onChanged }) {
  const { can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState('');
  const [form, setForm] = useState(null);          // { cost } to change, { from } a suggestion, {} a new one
  const [pay, setPay] = useState(null);            // { cost, due }
  const [busy, setBusy] = useState(false);
  const may = can('module_credits', 'create'), id = sp.get('cost') || '';
  const load = useCallback(() => fixedAPI.list().then((r) => { setD(r.data); setFailed(''); }).catch((e) => setFailed(errText(e, 'Could not load the fixed costs'))), []);
  useEffect(() => { load(); }, [load, refresh]);
  const open = useCallback((x) => setSp((p) => { const q = new URLSearchParams(p); if (x) q.set('cost', x); else q.delete('cost'); return q; }), [setSp]);
  const close = useCallback(() => open(''), [open]);
  const changed = () => (onChanged || load)();          // the page asks again for every tab, this one too
  const undo = async (cost, entry) => { try { toast.success((await fixedAPI.undo(cost, entry)).data.message); } catch (e) { toast.error(errText(e, 'Could not undo it')); } changed(); };
  const payNow = async (v) => {
    setBusy(true);
    try {
      const r = await fixedAPI.pay(v.id, { payments: [{ due: v.open[0].due, amount: v.open[0].left }] });
      toast.success(r.data.message, { duration: 8000, action: { label: 'Undo', onClick: () => undo(v.id, r.data.ids[0]) } });
    } catch (e) { toast.error(errText(e, 'Could not save the payment')); } finally { setBusy(false); changed(); }
  };
  const act = async (what, wrong) => { try { toast.success((await what()).data.message); } catch (e) { toast.error(errText(e, wrong)); } changed(); };
  if (failed && !d) return <Empty icon={Repeat} title={failed}><Button variant="outline" onClick={load}>Try again</Button></Empty>;
  if (!d) return <Loading />;
  const s = d.summary, add = may && <Button onClick={() => setForm({})} variant="outline" className="h-10 shrink-0" data-testid="fixed-add"><Plus className="mr-1 h-4 w-4" />Add</Button>;
  const found = may && d.suggestions.length > 0 && (
    <Card title="Found in your expenses" sub="These look as if they come back. Add one, and its payments come with it." testid="fixed-found">
      <ul className="divide-y divide-slate-100">{d.suggestions.map((x) => <li key={x.key} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5" data-testid="fixed-suggestion"><span className="min-w-0 flex-1 basis-44"><span className="block truncate text-sm font-medium text-slate-900">{x.name}</span><span className="block text-xs text-slate-500">{money(x.amount)}, {x.times === 1 ? `entered once, on ${fmtDate(x.last_on, D)}` : `entered ${x.times} times, last on ${fmtDate(x.last_on, D)}`}</span></span>
        <span className="flex gap-2"><Button size="sm" className="h-9 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setForm({ from: x })} data-testid="fixed-suggestion-add">Add</Button><Button size="sm" variant="ghost" className="h-9 text-slate-600" onClick={() => act(() => fixedAPI.ignore(x.key), 'Could not save that')} data-testid="fixed-suggestion-no">It doesn’t come back</Button></span></li>)}</ul>
    </Card>);
  return (
    <div className="space-y-4" data-testid="fixed-costs">
      {d.costs.length === 0 ? <Empty icon={Repeat} title="No fixed costs yet" text="Rent, EB, internet, software, insurance, the auditor: enter each once. You are reminded before it is due, and see what nobody has entered.">{may && <Button onClick={() => setForm({})} className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" data-testid="fixed-add">Add a fixed cost</Button>}</Empty> : <>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-3">
          <Tile label="Every month" value={money(s.per_month)} sub={`${n(s.count, 'cost')}, ${money(s.per_year)} a year`} testid="fixed-per-month" />
          <Tile label={`Still to pay in ${s.month.label}`} value={money(s.month.left)} sub={s.month.paid > 0 ? `${money(s.month.paid)} is paid` : 'Nothing is paid yet'} testid="fixed-month-left" />
          <div className="col-span-2 sm:col-span-1"><Tile label="Missed" value={s.late ? money(s.late_amount) : 'Nothing'} tone={s.late ? 'bad' : 'good'} sub={s.late ? `${n(s.late, 'payment')} nobody has entered. Until they are in, the profit looks better than it is.` : 'Every due day is paid'} testid="fixed-late" /></div>
        </div>
        <div className="grid items-start gap-4 lg:grid-cols-5">
          <div className="space-y-4 lg:col-span-3">
            {d.to_pay.length > 0 && <Card title="To pay or enter" testid="fixed-to-pay"><ul className="divide-y divide-slate-100">{d.to_pay.map((v) => <ToPay key={v.id} v={v} may={may} busy={busy} onQuick={payNow} onPay={(cost) => setPay({ cost })} onLink={(cost, x) => act(() => fixedAPI.link(cost, x.maybe.id, x.due), 'Could not save that')} onOpen={open} />)}</ul></Card>}
            <Card title="All fixed costs" action={add} className="!px-0 !pb-0 [&>div:first-child]:px-4" testid="fixed-list"><ul className="divide-y divide-slate-100 border-t border-slate-100">{d.costs.map((v) => <Row key={v.id} v={v} onOpen={open} />)}</ul></Card>
          </div>
          <div className="space-y-4 lg:col-span-2">
            {found}
            {d.ahead.length > 0 && <Card title="Coming up" sub="Renewals in the next three months" testid="fixed-ahead"><ul className="divide-y divide-slate-100">{d.ahead.map((a) => <li key={a.id}><button type="button" onClick={() => open(a.id)} className="flex w-full items-baseline gap-3 py-2.5 text-left"><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{a.name}</span><span className="text-xs text-slate-500">{fmtDate(a.due, DY)}, {when(a.days)}</span></span><span className="text-sm tabular-nums text-slate-900">{a.varies ? '≈ ' : ''}{money(a.amount)}</span></button></li>)}</ul></Card>}
            {d.every_month && <EveryMonth m={d.every_month} />}
          </div>
        </div></>}
      {d.costs.length === 0 && found}
      <FixedSheet id={id} refresh={d} onClose={close} onPay={(cost, due) => setPay({ cost, due })} onEdit={(cost) => setForm({ cost })} onChanged={changed} />
      <CostForm open={!!form} cost={form?.cost || null} from={form?.from || null} kinds={d.kinds} every={d.every} onClose={() => setForm(null)} onDone={(r) => { changed(); if (r?.id && !form?.from) open(''); }} />
      <PayForm open={!!pay} cost={pay?.cost || null} due={pay?.due || null} onClose={() => setPay(null)} onDone={changed} />
    </div>
  );
}
