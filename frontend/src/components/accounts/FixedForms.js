/* The two forms of Accounts → Fixed costs: one cost (what, how much, how often, since when), and paying it for one or more due days. */
import { useEffect, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { toast } from 'sonner';
import { fixedAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Field, box, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { AmountInput, Choice, Group, PayMode, money, num, useBranches } from './bits';

const D = { day: 'numeric', month: 'short' }, DY = { day: 'numeric', month: 'short', year: 'numeric' };
const NAME = { rent: 'Office rent', electricity: 'EB', phone: 'Internet', insurance: 'Insurance', auditor: 'Auditor', upkeep: 'Office cleaning', licence: 'Membership', marketing: 'Advertising' };
const LIKE = { software: 'Tally', salary: 'Cleaner’s salary', other: 'What do you call it?' };
const REMIND = { 1: 3, 2: 3, 3: 7, 6: 15, 12: 15 };          // days before, as in backend/fixed_costs.py
const DAYS = [[0, 'On the day itself'], [1, '1 day before'], [3, '3 days before'], [7, 'A week before'], [15, '15 days before'], [30, 'A month before']];

const plus = (iso, n) => { const [y, m, d] = iso.split('-').map(Number), last = new Date(y, m + n, 0), t = `${last.getFullYear()}-${String(last.getMonth() + 1).padStart(2, '0')}`; return `${t}-${String(Math.min(d, last.getDate())).padStart(2, '0')}`; };
/** What a first day and a rhythm come to: { past: how many before today, next: the first one from today on }. */
export function rhythm(first, every, today = todayISO()) {
  if (!/^\d{4}-\d\d-\d\d$/.test(first || '') || first < '2000') return null;
  let i = 0;
  while (i < 1200 && plus(first, i * every) < today) i += 1;
  return { past: i, next: plus(first, i * every) };
}
const nth = (n) => `${n}${n % 10 === 1 && n !== 11 ? 'st' : n % 10 === 2 && n !== 12 ? 'nd' : n % 10 === 3 && n !== 13 ? 'rd' : 'th'}`;
const comes = (first, every) => (every === 1 ? `Every month on the ${nth(Number(first.slice(8)))}` : every === 12 ? `Every year on ${fmtDate(first, D)}` : `Every ${every} months from then on`);

/** `cost`: one that is on the list, to change. `from`: one found in the expenses, with the payments that are in. */
export function CostForm({ open, cost = null, from = null, kinds = [], every = [], onClose, onDone }) {
  const branches = useBranches(open);
  const { user } = useAuth();
  const [f, setF] = useState({});
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));
  useEffect(() => {
    if (!open) return;
    const x = cost || from;
    setMore(!!cost && !!(cost.payee || cost.note));
    setF(x ? { kind: x.kind, name: x.name, amount: String(x.amount), varies: x.varies, every: x.every, first_due: x.first_due, location_id: x.location_id || 'all', paid_by: x.paid_by || '', payee: x.payee || '', remind_days: x.remind_days ?? REMIND[x.every], note: x.note || '', since: 'now' }
      : { kind: 'rent', name: NAME.rent, amount: '', varies: false, every: 1, first_due: '', location_id: user?.branch_id || 'all', paid_by: '', payee: '', remind_days: 3, note: '', since: 'now' });
  }, [open, cost, from]);          // eslint-disable-line react-hooks/exhaustive-deps
  const kind = (k) => setF((x) => { const d = kinds.find((z) => z.key === k) || {}, own = x.name && !Object.values(NAME).includes(x.name); return { ...x, kind: k, name: own ? x.name : NAME[k] || '', ...(cost ? {} : { every: d.every, varies: d.varies, remind_days: REMIND[d.every] }) }; });
  const often = (n) => setF((x) => ({ ...x, every: n, remind_days: x.remind_days === REMIND[x.every] ? REMIND[n] : x.remind_days }));
  const r = rhythm(f.first_due, f.every), average = cost?.varies && f.varies && cost.payments > 0, late = (cost?.open || []).filter((d) => d.state === 'late').length;
  const missing = r ? Math.max(0, r.past - (from?.times || 0)) : 0;
  const save = async () => {
    if (!String(f.name || '').trim()) { toast.error('Say what it is for, like Office rent'); return; }
    if (!(num(f.amount) > 0)) { toast.error('Enter the amount'); return; }
    if (!r) { toast.error('Enter the day it is due'); return; }
    setBusy(true);
    try {
      const body = { name: f.name, kind: f.kind, amount: num(f.amount), varies: !!f.varies, every: f.every, first_due: f.first_due, paid_by: f.paid_by || '', payee: f.payee, note: f.note, remind_days: Number(f.remind_days), ...(branches.length > 1 || cost ? { location_id: f.location_id || 'all' } : {}) };
      const res = cost ? await fixedAPI.change(cost.id, { ...body, from_start: f.since === 'start' }) : await fixedAPI.add({ ...body, entry_ids: from?.entry_ids || [] });
      toast.success(res.data.message); onDone(res.data); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save it')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={open} onClose={onClose} onSave={save} busy={busy} title={cost ? `Change ${cost.name}` : 'Add a fixed cost'} text={cost ? undefined : 'Enter it once. You are reminded before it is due, and one press on Paid puts it in the expenses.'} save={cost ? 'Save' : 'Add it'} testid="fixed-form">
      <div className="grid grid-cols-2 gap-3">
        <Field label="What kind of cost?" className="col-span-2 sm:col-span-1"><select value={f.kind || 'other'} onChange={(e) => kind(e.target.value)} className={inputCls} data-testid="fixed-kind">{kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}</select></Field>
        <Field label="Name *" className="col-span-2 sm:col-span-1"><input value={f.name || ''} onChange={set('name')} placeholder={LIKE[f.kind] || NAME[f.kind]} maxLength={80} className={inputCls} data-testid="fixed-name" /></Field>
      </div>
      {average ? <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700">About {money(cost.amount)} each time: the average of the last bills.</p>
        : <Field label={f.varies ? 'About how much each time? *' : 'Amount *'}><AmountInput value={f.amount ?? ''} onChange={set('amount')} testid="fixed-amount" /></Field>}
      <label className="flex min-h-[2.75rem] items-center gap-2.5 text-sm text-slate-700"><input type="checkbox" checked={!!f.varies} onChange={(e) => set('varies')(e.target.checked)} className="h-5 w-5 rounded accent-emerald-600" data-testid="fixed-varies" />A different amount each time, like an EB bill</label>
      {cost && !average && num(f.amount) !== cost.amount && late > 0 && <Group label={`Is ${money(num(f.amount) || 0)} also right for the ${late === 1 ? 'one' : late} you missed?`}><Choice options={[['now', 'No, from today on'], ['start', 'Yes, for all of them']]} value={f.since} onChange={set('since')} testid="fixed-since" label="From when" /></Group>}
      <Group label="How often does it come?"><Choice options={every.map((e) => [e.key, e.label])} value={f.every} onChange={often} testid="fixed-every" label="How often" /></Group>
      <Field label={cost ? 'Due since *' : 'First due on *'} hint={r ? `${comes(f.first_due, f.every)}. Next: ${fmtDate(r.next, DY)}.${!cost && missing > 0 ? ` ${missing === 1 ? 'One day' : `${missing} days`} before today will show as missed.` : ''}` : 'Pick a day in the past to see what was missed since then.'}><input type="date" value={f.first_due || ''} onChange={set('first_due')} className={inputCls} data-testid="fixed-first" /></Field>
      {branches.length > 1 && <Field label="Which branch is it for?"><select value={f.location_id || 'all'} onChange={set('location_id')} className={inputCls} data-testid="fixed-branch">{branches.map((b) => <option key={b.id} value={b.id}>{b.short}</option>)}<option value="all">All branches share it</option></select></Field>}
      <Group label="Usually paid by" hint={f.paid_by ? undefined : 'Left open, it is asked the first time you pay.'}><PayMode value={f.paid_by} onChange={(v) => setF((x) => ({ ...x, paid_by: x.paid_by === v ? '' : v }))} testid="fixed-mode" label="Usually paid by" /></Group>
      {!more ? <button type="button" onClick={() => setMore(true)} className="flex h-10 items-center gap-1 text-sm font-medium text-slate-600 hover:text-slate-900" data-testid="fixed-more">Reminder, paid to, note<ChevronDown className="h-4 w-4" /></button> : <>
        <Field label="Remind me"><select value={f.remind_days} onChange={set('remind_days')} className={inputCls} data-testid="fixed-remind">{(DAYS.some(([n]) => n === Number(f.remind_days)) ? DAYS : [...DAYS, [f.remind_days, `${f.remind_days} days before`]]).map(([n, l]) => <option key={n} value={n}>{l}</option>)}</select></Field>
        <Field label="Paid to"><input value={f.payee || ''} onChange={set('payee')} placeholder="Name of the owner or company" className={inputCls} data-testid="fixed-payee" /></Field>
        <Field label="Note"><input value={f.note || ''} onChange={set('note')} placeholder="Policy or customer number, plan" className={inputCls} data-testid="fixed-note" /></Field></>}
    </FormDialog>
  );
}

/** `due`: one due day, from the cost's own page; without it, all that are open. */
export function PayForm({ open, cost, due = null, onClose, onDone }) {
  const [rows, setRows] = useState([]);
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  const today = todayISO();
  useEffect(() => {
    if (!open || !cost) return;
    const days = due ? [due] : cost.open;
    // what is weeks late was most likely paid on its day, and only not entered
    setRows(days.map((d) => ({ ...d, on: days.length === 1 || d.days <= 0, amount: cost.varies ? '' : String(d.left || d.usual), paid_on: d.days < -7 ? d.due : todayISO() })));
    setF({ paid_by: cost.paid_by || '', note: '', part: false, new_amount: false });
  }, [open, cost, due]);
  const put = (i, v) => setRows((l) => l.map((r, n) => (n === i ? { ...r, ...v } : r)));
  const one = rows.length === 1 ? rows[0] : null, ticked = rows.filter((r) => r.on), amount = one ? num(one.amount) : NaN, total = ticked.reduce((s, r) => s + (num(r.amount) || 0), 0);
  const less = one && !cost?.varies && amount > 0 && amount < one.left - 0.5, other = one && !cost?.varies && amount > 0 && Math.abs(amount - one.usual) > 0.5 && one.state !== 'part' && !f.part;
  const save = async () => {
    if (!ticked.length) { toast.error('Tick the ones that were paid'); return; }
    if (ticked.some((r) => !(num(r.amount) > 0))) { toast.error('Enter the amount that was paid'); return; }
    if (!f.paid_by) { toast.error('Say how it was paid'); return; }
    setBusy(true);
    try {
      const r = await fixedAPI.pay(cost.id, { payments: ticked.map((x) => ({ due: x.due, amount: num(x.amount), paid_on: x.paid_on || today })), paid_by: f.paid_by, note: f.note, part: !!(less && f.part), new_amount: !!(other && f.new_amount) });
      toast.success(r.data.message); onDone(r.data); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save the payment')); onDone?.(); } finally { setBusy(false); }
  };
  if (!cost) return null;
  const tick = 'h-5 w-5 shrink-0 rounded accent-emerald-600';
  return (
    <FormDialog open={open} onClose={onClose} onSave={save} busy={busy} title={one ? `${cost.name}, ${one.label}` : `${cost.name}: which ones were paid?`} text={one ? `${cost.varies ? `About ${money(one.usual)}` : money(one.usual)}, due on ${fmtDate(one.due, DY)}` : 'Each one becomes an expense on its own day.'} save={one || ticked.length < 2 ? 'Save' : `Save ${ticked.length} payments`} testid="fixed-pay">
      {one ? <>
        <Field label="Amount paid"><AmountInput value={one.amount} onChange={(v) => put(0, { amount: v })} testid="fixed-pay-amount" autoFocus={cost.varies} placeholder={cost.varies ? `About ${Math.round(one.usual)}` : '0'} /></Field>
        {less && <label className="flex items-center gap-2.5 text-sm text-slate-700"><input type="checkbox" checked={f.part} onChange={(e) => setF((x) => ({ ...x, part: e.target.checked }))} className={tick} data-testid="fixed-pay-part" />The other {money(Math.round((one.left - amount) * 100) / 100)} is still to be paid</label>}
        {other && <label className="flex items-center gap-2.5 text-sm text-slate-700"><input type="checkbox" checked={f.new_amount} onChange={(e) => setF((x) => ({ ...x, new_amount: e.target.checked }))} className={tick} data-testid="fixed-pay-new" />It is {money(amount)} from now on</label>}
        <Field label="Paid on"><input type="date" max={today} value={one.paid_on || ''} onChange={(e) => put(0, { paid_on: e.target.value })} className={inputCls} data-testid="fixed-pay-day" /></Field>
        {one.due < today && <div className="-mt-2 flex gap-2">{[[today, 'Today'], [one.due, `On ${fmtDate(one.due, D)}, when it was due`]].map(([v, l]) => <button key={v} type="button" onClick={() => put(0, { paid_on: v })} aria-pressed={one.paid_on === v} className={`h-9 rounded-md border px-2.5 text-xs ${one.paid_on === v ? 'border-emerald-600 bg-emerald-50 font-medium text-emerald-900' : 'border-slate-300 text-slate-600'}`}>{l}</button>)}</div>}
      </> : <ul className="divide-y divide-slate-100 border-y border-slate-100">{rows.map((r, i) => (
        <li key={r.due} className="py-2.5" data-testid={`fixed-pay-${r.due}`}>
          <label className="flex min-h-[2.25rem] items-center gap-2.5 text-sm font-medium text-slate-900"><input type="checkbox" checked={r.on} onChange={(e) => put(i, { on: e.target.checked })} className={tick} />{r.label}<span className="ml-auto text-xs font-normal text-slate-500">due {fmtDate(r.due, D)}</span></label>
          {r.on && <div className="mt-1.5 grid grid-cols-2 gap-2 pl-7"><AmountInput value={r.amount} onChange={(v) => put(i, { amount: v })} testid={`fixed-pay-amount-${r.due}`} placeholder={cost.varies ? `About ${Math.round(r.usual)}` : '0'} /><input type="date" max={today} value={r.paid_on} onChange={(e) => put(i, { paid_on: e.target.value })} aria-label={`${r.label} was paid on`} className={box('px-2')} /></div>}
        </li>))}</ul>}
      <Group label="Paid by"><PayMode value={f.paid_by} onChange={(v) => setF((x) => ({ ...x, paid_by: v }))} testid="fixed-pay-mode" label="Paid by" /></Group>
      <Field label="Note"><input value={f.note || ''} onChange={(e) => setF((x) => ({ ...x, note: e.target.value }))} placeholder="Bill number, UPI reference" className={inputCls} data-testid="fixed-pay-note" /></Field>
      {!one && ticked.length > 0 && <p className="flex justify-between text-sm font-medium text-slate-900"><span>Together</span><span className="tabular-nums">{money(Math.round(total * 100) / 100)}</span></p>}
    </FormDialog>
  );
}
