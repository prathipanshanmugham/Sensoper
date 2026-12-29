/* Customer dues, customer by customer: how old the money is, what each one promised, and who to ask today.
 * Whether a promise was kept comes from the payments (backend/collect.py), so nothing is ticked here. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { CalendarClock, ChevronRight, Loader2, MessageCircle, Phone, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { collectAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import Can from '../Can';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Card, Chip, Empty, Field, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { confirmAction } from '../kit/confirm';
import { followUpChoices } from '../crm/leadBits';
import { openWhatsApp } from '../../lib/whatsapp';
import { AmountInput, Choice, Group, money, num } from './bits';
import { dueWhat } from './MoneyDialogs';

const D = { day: 'numeric', month: 'short', year: '2-digit' };
const phone10 = (p) => { const d = String(p || '').replace(/\D/g, ''); return d.length >= 10 ? d.slice(-10) : ''; };
const SAID = [['promised', 'Will pay'], ['no_answer', 'No answer'], ['later', 'Asked for time'], ['bill', 'Wants the bill again'], ['problem', 'Not happy with the work'], ['other', 'Something else']];
const HOW = [['call', 'Call'], ['visit', 'Visit'], ['message', 'Message']];
const WORDS = { ...Object.fromEntries(SAID), reminded: 'Reminder sent' };
const RESULT = { waiting: ['Waiting', 'blue'], kept: ['Kept', 'green'], late: ['Paid late', 'amber'], part: ['Part came', 'amber'], broken: ['Not kept', 'red'], moved: ['New day agreed', 'slate'] };
const AGAIN = { no_answer: 'tomorrow', later: 'week', bill: '3d', problem: '3d', other: 'week' };
const failed = (r) => r.promise && ['broken', 'part'].includes(r.promise.result) && r.promise.id === r.last?.id;
/** Why they are where they are in the list, and the next day. */
export const whyText = (r) => `${r.why}${r.state === 'later' && r.last?.next_on ? `. Ask again on ${fmtDate(r.next_on, D)}` : ''}`;
const FILTERS = [['all', 'All', () => true], ['today', 'Ask today', (r) => r.state === 'today'], ['promised', 'Promised', (r) => r.promise?.result === 'waiting'], ['late', 'Late', (r) => r.late > 0]];

/** What a customer said, and with it the day to ask again. */
function SaidDialog({ row, onClose, onDone }) {
  const days = useMemo(() => followUpChoices(), [row]);        // eslint-disable-line react-hooks/exhaustive-deps
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));
  useEffect(() => { if (row) setF({ said: '', how: 'call', text: '', amount: String(row.late || row.owed), on: '', next: '' }); }, [row]);
  if (!row) return null;
  const promised = f.said === 'promised';
  const tap = (said) => setF((x) => ({ ...x, said, next: days.find((d) => d.key === AGAIN[said])?.day || '' }));
  const save = async () => {
    if (!f.said) { toast.error('Pick what they said'); return; }
    if (promised && !(num(f.amount) > 0)) { toast.error('How much will they pay?'); return; }
    if (promised && !f.on) { toast.error('By when will they pay?'); return; }
    if (f.said === 'other' && !f.text.trim()) { toast.error('Write what they said'); return; }
    setBusy(true);
    try {
      const r = await collectAPI.said({ key: row.key, how: f.how, said: f.said, text: f.text, ...(promised ? { promise_amount: num(f.amount), promise_on: f.on } : { next_on: f.next || undefined }) });
      toast.success(r.data.message); onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save it')); } finally { setBusy(false); }
  };
  const Days = ({ k }) => (
    <div className="space-y-2">
      <Choice options={days.filter((d) => promised || d.key !== 'today').map((d) => [d.day, d.label])} value={f[k]} onChange={set(k)} testid={`said-${k}`} label="Day" />
      <input type="date" min={todayISO()} value={f[k]} onChange={set(k)} className={inputCls} aria-label="Another day" data-testid={`said-${k}-date`} />
    </div>
  );
  return (
    <FormDialog open onClose={onClose} title={`What did ${row.name} say?`} text={`Owes ${money(row.owed)}${row.late >= row.owed ? ', all of it late' : row.late > 0 ? `, ${money(row.late)} of it late` : ''}`} busy={busy} onSave={save} testid="said">
      <Choice options={SAID} value={f.said} onChange={tap} testid="said" label="What they said" />
      {promised && <><Field label="How much?"><AmountInput value={f.amount} onChange={set('amount')} testid="said-amount" /></Field><Group label="By when?">{Days({ k: 'on' })}</Group></>}
      {f.said && !promised && <Group label="Ask again on">{Days({ k: 'next' })}</Group>}
      {f.said && <Field label={f.said === 'other' ? 'What they said *' : 'Note'}><input value={f.text} onChange={set('text')} placeholder={promised ? 'After the harvest, by cheque…' : f.said === 'problem' ? 'What is wrong?' : ''} className={inputCls} data-testid="said-text" /></Field>}
      {f.said && <Group label="How did you ask?"><Choice options={HOW} value={f.how} onChange={set('how')} testid="said-how" label="How did you ask" /></Group>}
    </FormDialog>
  );
}

function History({ calls, onRemove }) {
  if (!calls.length) return <p className="text-sm text-slate-500">Nobody has asked yet.</p>;
  return (
    <ul className="divide-y divide-slate-100" data-testid="said-list">{calls.map((c) => (
      <li key={c.id} className="flex items-start gap-3 py-2.5 text-sm">
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-slate-900">{c.promise_on ? `Will pay ${money(c.promise_amount)} by ${fmtDate(c.promise_on, D)}` : WORDS[c.said] || 'Asked'}{c.result && <Chip tone={RESULT[c.result][1]}>{RESULT[c.result][0]}</Chip>}</p>
          {c.text && <p className="text-slate-600">{c.text}</p>}
          <p className="text-xs text-slate-500">{(HOW.find(([k]) => k === c.how) || [])[1] || 'Call'} by {c.by || 'someone'}, {fmtDate(c.day, D)}{c.promise_on && c.got >= 1 ? `. ${money(c.got)} came` : ''}{!c.promise_on && c.next_on ? `. Ask again on ${fmtDate(c.next_on, D)}` : ''}</p>
        </div>
        {c.mine && <Button variant="ghost" size="icon" className="h-9 w-9 shrink-0 text-slate-400" aria-label="Take this note off" onClick={() => onRemove(c)}><Trash2 className="h-4 w-4" /></Button>}
      </li>))}</ul>
  );
}

/** One customer: ask, write down what they said, record the payment. */
export function CustomerSheet({ row, onClose, onPay, onBill, onChanged }) {
  const { can } = useAuth();
  const [d, setD] = useState(null);
  const [ask, setAsk] = useState(null);
  const key = row?.key;
  const load = useCallback(() => (key ? collectAPI.customer(key).then((r) => setD(r.data)).catch((e) => { if (e?.response?.status !== 404) toast.error(errText(e)); }) : null), [key]);
  useEffect(() => { setD(null); setAsk(null); load(); }, [load, row]);
  if (!row) return null;
  const tel = phone10(row.phone), may = can('module_credits', 'create'), subsidy = row.state === 'subsidy', running = Math.round(row.running);
  const undo = (id) => collectAPI.remove(id).then(() => { load(); onChanged(); }).catch((e) => toast.error(errText(e)));
  const remind = async () => {          // WhatsApp opens with the words ready; that they were asked is kept by itself (from the chat here: once it is sent)
    if (openWhatsApp(`https://wa.me/91${tel}?text=${encodeURIComponent(d.reminder)}`, { due: key }) || !may) return;
    try { const r = await collectAPI.said({ key, how: 'message', said: 'reminded' }); toast.success(r.data.message, { action: { label: 'Not sent', onClick: () => undo(r.data.id) } }); load(); onChanged(); } catch (e) { if (e?.response?.status !== 409) toast.error(errText(e)); }
  };
  const remove = async (c) => { if (await confirmAction({ title: 'Take this note off?', message: 'For a note entered by mistake.', confirmLabel: 'Take off', tone: 'danger' })) undo(c.id); };
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-md" data-testid="customer-sheet">
        <SheetHeader className="text-left"><SheetTitle className="pr-6 font-['Outfit']">{row.name}</SheetTitle><SheetDescription className="text-xs">{tel ? `${tel.slice(0, 5)} ${tel.slice(5)}` : subsidy ? 'Paid by the government' : 'No phone number'}</SheetDescription></SheetHeader>
        <div className="mt-4 space-y-5">
          <div>
            <p className="font-['Outfit'] text-3xl font-semibold tabular-nums tracking-tight">{money(row.owed)}</p>
            <p className="text-sm text-slate-600">{row.late > 0 ? `${row.late >= row.owed ? 'All of it' : money(row.late)} is late${row.bills.length > 1 ? ', the oldest' : ''} by ${row.overdue_days} days` : row.due_on ? `Nothing late. To be paid by ${fmtDate(row.due_on, D)}` : 'Not late'}{running > 0 ? `. ${money(running)} more on a running project` : ''}.</p>
            {!subsidy && <p className={`mt-3 flex items-start gap-2 rounded-lg px-3 py-2.5 text-sm ${failed(row) ? 'bg-rose-50 text-rose-900' : row.state === 'today' ? 'bg-amber-50 text-amber-950' : 'bg-slate-50 text-slate-700'}`} data-testid="customer-why"><CalendarClock className="mt-0.5 h-4 w-4 shrink-0" /><span>{whyText(row)}{row.state === 'today' && !/today/.test(row.why) ? '. Ask today' : ''}.</span></p>}
          </div>
          {!subsidy && <div className="grid grid-cols-2 gap-2">
            {tel && <Button asChild className="h-11 bg-emerald-600 text-white hover:bg-emerald-700"><a href={`tel:+91${tel}`} onClick={() => may && setTimeout(() => setAsk(row), 600)} data-testid="customer-call"><Phone className="mr-1.5 h-4 w-4" />Call</a></Button>}
            {tel && <Button variant="outline" className="h-11" disabled={!d} onClick={remind} data-testid="customer-remind"><MessageCircle className="mr-1.5 h-4 w-4" />WhatsApp</Button>}
            {may && <Button variant="outline" className="h-11" onClick={() => setAsk(row)} data-testid="customer-said">What they said</Button>}
            <Can module="module_credits" action="create"><Button variant="outline" className="h-11" onClick={() => onPay(row)} data-testid="customer-pay">Record payment</Button></Can>
            {!tel && row.bills.some((b) => b.type === 'credit') && <p className="col-span-2 text-xs text-slate-500">To call or remind them from here, open the bill, tap Change and add their phone number.</p>}
          </div>}
          <div>
            <p className="mb-1 text-sm font-semibold text-slate-900">{row.bills.length === 1 ? 'The bill' : `${row.bills.length} bills`}</p>
            <ul className="divide-y divide-slate-100">{row.bills.map((b) => (
              <li key={`${b.type}-${b.id}-${b.payer || ''}`}><button type="button" onClick={() => onBill(b)} className="flex w-full items-center gap-3 py-2.5 text-left hover:bg-slate-50" data-testid={`customer-bill-${b.id}`}>
                <span className="min-w-0 flex-1"><span className="block truncate text-sm text-slate-900">{dueWhat(b)}</span><span className="block text-xs text-slate-500">{b.billed_on ? fmtDate(b.billed_on, D) : ''}{b.overdue_days > 0 ? `, ${b.overdue_days} days late` : b.due_on ? `, to be paid by ${fmtDate(b.due_on, D)}` : ''}</span></span>
                <span className="text-sm font-semibold tabular-nums">{money(b.balance)}</span><ChevronRight className="h-4 w-4 shrink-0 text-slate-300" />
              </button></li>))}</ul>
          </div>
          {!subsidy && <div><p className="mb-1 text-sm font-semibold text-slate-900">What was said</p>{!d ? <Loader2 className="h-4 w-4 animate-spin text-slate-400" /> : <History calls={d.calls} onRemove={remove} />}</div>}
        </div>
        <SaidDialog row={ask} onClose={() => setAsk(null)} onDone={() => { onChanged(); onClose(); }} />
      </SheetContent>
    </Sheet>
  );
}

/** Every customer who owes something, the ones to ask today first. */
export function CustomerList({ data, band, find, show, onShow, onOpen }) {
  const rows = data.rows.filter((r) => !band || r.bands[band] > 0).filter((r) => !find || `${r.name} ${r.phone} ${r.bills.map((b) => b.ref || '').join(' ')}`.toLowerCase().includes(find));
  const on = FILTERS.find(([k]) => k === show) || FILTERS[0], shown = rows.filter(on[2]);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Which customers">{FILTERS.map(([k, l, test]) => { const n = rows.filter(test).length; return <button key={k} type="button" onClick={() => onShow(k)} aria-pressed={on[0] === k} className={`h-9 rounded-full border px-3 text-sm ${on[0] === k ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-300 bg-white text-slate-700 hover:border-slate-400'}`} data-testid={`collect-${k}`}>{l}{n > 0 ? ` ${n}` : ''}</button>; })}</div>
      {shown.length === 0 ? <Empty title={find ? 'Nobody matches' : on[0] === 'today' ? 'Nobody to ask today' : on[0] === 'promised' ? 'No promise is waiting' : on[0] === 'late' ? 'Nothing is late' : 'Nobody owes anything'} text={on[0] === 'today' && !find ? 'Customers come back here on the day they promised, or the day you chose.' : undefined} /> : (
        <Card className="!p-0"><ul className="divide-y divide-slate-100">{shown.map((r) => (
          <li key={r.key}><button type="button" onClick={() => onOpen(r)} className="flex w-full items-center gap-3 px-3 py-3 text-left hover:bg-slate-50 sm:px-4" data-testid={`customer-${r.key}`}>
            <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{r.name}</span><span className={`block text-xs ${failed(r) ? 'text-rose-700' : r.state === 'today' ? 'text-amber-800' : 'text-slate-500'}`}>{whyText(r)}</span></span>
            <span className="shrink-0 text-right"><span className="block text-sm font-semibold tabular-nums text-slate-900">{money(r.owed)}</span>{r.late > 0 ? <Chip tone={r.overdue_days > 60 ? 'red' : 'amber'}>{r.overdue_days} days late</Chip> : <span className="text-xs text-slate-500">{r.bills.length > 1 ? `${r.bills.length} bills` : r.due_on ? `by ${fmtDate(r.due_on, D)}` : ''}</span>}</span>
          </button></li>))}</ul></Card>
      )}
    </div>
  );
}

/** Beside the total: what is promised, and whether promises are kept. */
export function PromiseCard({ s, onShow }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4" data-testid="promise-card">
      <button type="button" onClick={() => onShow('today')} className="block w-full text-left"><span className="block font-['Outfit'] text-xl font-semibold tabular-nums text-slate-900">{s.today ? `Ask ${s.today} today` : 'Nobody to ask today'}</span><span className="block text-xs text-slate-500">{s.today ? `for ${money(Math.round(s.today_amount))}${s.not_kept ? `, ${s.not_kept} ${s.not_kept === 1 ? 'promise wasn’t' : 'promises weren’t'} kept` : ''}` : 'Every late customer has a day to be asked again'}</span></button>
      <dl className="mt-3 space-y-1 border-t border-slate-100 pt-3 text-sm">
        <div className="flex justify-between gap-3"><dt className="text-slate-600">Promised</dt><dd className="tabular-nums text-slate-900">{s.promised ? money(Math.round(s.promised_amount)) : 'Nothing yet'}</dd></div>
        {s.promised > 0 && <div className="flex justify-between gap-3"><dt className="text-slate-600">In the next 7 days</dt><dd className="tabular-nums text-slate-900">{money(Math.round(s.promised_week))}</dd></div>}
        {s.never_asked > 0 && <div className="flex justify-between gap-3"><dt className="text-slate-600">Late and never asked</dt><dd className="tabular-nums text-slate-900">{s.never_asked} {s.never_asked === 1 ? 'customer' : 'customers'}</dd></div>}
        {s.promises > 0 && <div className="flex justify-between gap-3"><dt className="text-slate-600">Promises kept so far</dt><dd className="tabular-nums text-slate-900">{s.kept} of {s.promises}</dd></div>}
      </dl>
    </section>
  );
}
