/* Accounts → Customer dues: who owes what, customer by customer (Collect.js) or bill by bill, whichever page a bill came from. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ChevronDown, ExternalLink, FolderInput, Loader2, MessageCircle, Pencil, Phone, Plus, Search, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { accountsAPI, collectAPI, creditsAPI, odooMatchAPI, projectsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import Can from '../Can';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Card, Chip, Empty, Field, Loading, errText, fmtDate, inputCls, todayISO, box } from '../kit/PageBits';
import { askReason, confirmAction } from '../kit/confirm';
import { AmountInput, modeLabel, money, num } from './bits';
import { CustomerList, CustomerSheet, PromiseCard } from './Collect';
import { AgeBar } from './Overview';
import { ReceiveDialog, dueWhat } from './MoneyDialogs';

const D = { day: 'numeric', month: 'short', year: '2-digit' };
const BANDS = { '0_30': [0, 30], '31_60': [31, 60], '61_90': [61, 90], '90_plus': [91, Infinity] };          // money.AGE_BANDS
const inBand = (days, k) => days >= BANDS[k][0] && days <= BANDS[k][1];
const phone10 = (p) => { const d = String(p || '').replace(/\D/g, ''); return d.length >= 10 ? d.slice(-10) : ''; };
const remind = (d) => `https://wa.me/91${phone10(d.phone)}?text=${encodeURIComponent(`Hello ${d.customer}, a reminder from Sensoper Controls & Renewables: ${money(d.balance)}${d.ref ? ` for ${d.ref}` : ''} is ${d.overdue_days > 0 ? `due since ${fmtDate(d.due_on, D)}` : `due on ${fmtDate(d.due_on, D)}`}. Please tell us once it is paid. Thank you.`)}`;

function DueForm({ open, due, onClose, onDone }) {
  const blank = { customer_name: '', customer_phone: '', invoice_ref: '', total_amount: '', bill_date: todayISO(), due_date: '', notes: '' };
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (open) setF(due ? { customer_name: due.customer, customer_phone: due.phone || '', invoice_ref: due.ref || '', total_amount: String(due.total), bill_date: due.billed_on || '', due_date: due.due_date || '', notes: due.notes || '' } : blank); }, [open, due]);
  const save = async () => {
    if (!f.customer_name.trim()) { toast.error('Enter the customer’s name'); return; }
    if (!(num(f.total_amount) > 0)) { toast.error('Enter the amount owed'); return; }
    setBusy(true);
    try {
      const body = { ...f, total_amount: num(f.total_amount), due_date: f.due_date || (due ? '' : undefined) };
      if (due) await creditsAPI.update(due.id, due.from_sale ? { customer_phone: f.customer_phone, due_date: f.due_date, notes: f.notes } : body); else await creditsAPI.create(body);
      toast.success(due ? 'Saved' : 'Due added'); onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92dvh] max-w-md overflow-y-auto" data-testid="due-form">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">{due ? 'Change this due' : 'Add a due'}</DialogTitle>
          <DialogDescription className="text-xs">{due?.from_sale ? 'The name and amount come from the direct sale; change them there.' : 'Only for older bills. Sales, projects and maintenance contracts show their dues by themselves.'}</DialogDescription></DialogHeader>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Customer *" className="col-span-2"><input value={f.customer_name} disabled={due?.from_sale} onChange={set('customer_name')} className={box('disabled:bg-slate-50')} data-testid="due-name" /></Field>
          <Field label="Phone"><input inputMode="tel" value={f.customer_phone} onChange={set('customer_phone')} className={inputCls} data-testid="due-phone" /></Field>
          <Field label="Bill no."><input value={f.invoice_ref} disabled={due?.from_sale} onChange={set('invoice_ref')} className={box('disabled:bg-slate-50')} /></Field>
          <Field label="Amount billed *" className="col-span-2">{due?.from_sale ? <input value={money(due.total)} disabled className={box('bg-slate-50')} /> : <AmountInput value={f.total_amount} onChange={set('total_amount')} testid="due-amount" />}</Field>
          <Field label="Bill date"><input type="date" max={todayISO()} disabled={due?.from_sale} value={f.bill_date} onChange={set('bill_date')} className={box('disabled:bg-slate-50')} /></Field>
          <Field label="Pay by" hint="Blank = the usual credit days"><input type="date" value={f.due_date} onChange={set('due_date')} className={inputCls} data-testid="due-by" /></Field>
          <Field label="Note" className="col-span-2"><input value={f.notes} onChange={set('notes')} className={inputCls} /></Field>
        </div>
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy} className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" data-testid="due-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** "This is the balance of a project": pick the project; the due and its payments move onto it. */
function MoveDialog({ due, onClose, onDone }) {
  const [list, setList] = useState(null);
  const [find, setFind] = useState('');
  useEffect(() => { if (due) { setFind(''); setList(null); projectsAPI.getAll().then((r) => setList((r.data || []).filter((p) => p.status !== 'rejected'))).catch((e) => { toast.error(errText(e)); setList([]); }); } }, [due]);
  const shown = (list || []).filter((p) => !find.trim() || `${p.customer?.name || ''} ${p.customer?.phone || ''} ${p.reference_number || ''}`.toLowerCase().includes(find.trim().toLowerCase())).slice(0, 30);
  const move = async (p) => {
    if (!(await confirmAction({ title: `Move ${money(due.balance)} to ${p.reference_number}?`, message: `${due.customer}’s due and the payments on it go to the project of ${p.customer?.name}. It is then owed once, on the project.`, confirmLabel: 'Move it' }))) return;
    try { toast.success((await creditsAPI.moveToProject(due.id, p.id)).data.message); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not move it')); }
  };
  return (
    <Dialog open={!!due} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92dvh] max-w-md overflow-y-auto" data-testid="move-due">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">Which project is it for?</DialogTitle><DialogDescription className="text-xs">Use this when the same money is owed here and on a project.</DialogDescription></DialogHeader>
        <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Customer or project number" className={inputCls} />
        {!list ? <Loading /> : <ul className="divide-y divide-slate-100">{shown.map((p) => <li key={p.id}><button type="button" onClick={() => move(p)} className="flex w-full items-center gap-3 py-2.5 text-left hover:bg-slate-50"><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{p.customer?.name}</span><span className="text-xs text-slate-500">{p.reference_number}, {String(p.status).replace(/_/g, ' ')}</span></span><span className="text-sm tabular-nums">{money(p.price)}</span></button></li>)}{!shown.length && <li className="py-4 text-sm text-slate-500">No project matches.</li>}</ul>}
      </DialogContent>
    </Dialog>
  );
}

function DueSheet({ due, onClose, onPay, onEdit, onMove, onChanged }) {
  const { can } = useAuth();
  const [pays, setPays] = useState(null);
  const [rate, setRate] = useState(null);        // what waiting for this money costs
  const [editRate, setEditRate] = useState(null);
  const load = useCallback(() => {
    if (!due) return;
    setPays(null); setRate(null); setEditRate(null);
    if (due.type === 'credit') {
      creditsAPI.getPayments(due.id).then((r) => setPays(r.data)).catch(() => setPays([]));
      creditsAPI.list({ status: 'all' }).then((r) => setRate(r.data.find((c) => c.id === due.id) || null)).catch(() => {});
    }
  }, [due]);
  useEffect(() => { load(); }, [load]);
  if (!due) return null;
  const unlisted = due.paid - (pays || []).filter((p) => !p.voided).reduce((t, p) => t + p.amount, 0);
  const run = async (fn, ok) => { try { const r = await fn(); toast.success(r?.data?.message || ok); onChanged(); return true; } catch (e) { toast.error(errText(e)); return false; } };
  const writeOff = async () => { const reason = await askReason({ title: `Write off ${money(due.balance)}?`, message: 'It stops being owed. What was already paid stays.', confirmLabel: 'Write off', placeholder: 'Discount agreed, can’t be collected…' }); if (reason && await run(() => creditsAPI.writeOff(due.id, reason))) onClose(); };
  const remove = async () => { if (await confirmAction({ title: `Delete ${due.customer}’s due?`, message: 'Only for a due entered by mistake.', confirmLabel: 'Delete', tone: 'danger' }) && await run(() => creditsAPI.delete(due.id), 'Deleted')) onClose(); };
  const voidPay = async (p) => { const reason = await askReason({ title: `Remove the ${money(p.amount)} payment?`, message: 'It stays on record, crossed out, and is due again.', confirmLabel: 'Remove' }); if (reason && await run(() => accountsAPI.voidReceipt({ kind: p.kind, id: p.id, item: p.item, reason }))) load(); };
  const saveRate = async () => { const v = editRate.v === '' ? null : num(editRate.v); if (await run(() => (editRate.all ? creditsAPI.setCustomerRate(due.customer, v) : creditsAPI.setRate(due.id, v)), 'Rate saved')) load(); };
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-md" data-testid="due-sheet">
        <SheetHeader className="text-left"><SheetTitle className="pr-6 font-['Outfit']">{due.customer}</SheetTitle><SheetDescription className="text-xs">{dueWhat(due)}{due.billed_on ? `, billed ${fmtDate(due.billed_on, D)}` : ''}</SheetDescription></SheetHeader>
        <div className="mt-4 space-y-5">
          <div>
            <p className="font-['Outfit'] text-3xl font-semibold tabular-nums tracking-tight">{money(due.balance)}</p>
            <p className="text-sm text-slate-600">{due.running ? 'to collect as the work goes on' : due.overdue_days > 0 ? `${due.overdue_days} days late (was due ${fmtDate(due.due_on, D)})` : due.due_on ? `due on ${fmtDate(due.due_on, D)}` : 'due'}. {due.paid > 0 ? `${money(due.paid)} of ${money(due.total)} is paid.` : `Nothing paid of ${money(due.total)}.`}</p>
            {due.notes && <p className="mt-2 rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-700">{due.notes}</p>}
          </div>
          <div className="flex flex-wrap gap-2">
            <Can module="module_credits" action="create">{due.type === 'odoo' ? <Button onClick={() => run(() => odooMatchAPI.addDue(Number(due.id.slice(5)))).then((ok) => ok && onClose())} className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" data-testid="due-take">Add it here as a due</Button>
              : <Button onClick={() => onPay(due)} className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" data-testid="due-pay">Record payment</Button>}</Can>
            {phone10(due.phone) && <><Button asChild variant="outline" className="h-11"><a href={remind(due)} target="_blank" rel="noreferrer" data-testid="due-remind"><MessageCircle className="mr-1.5 h-4 w-4" />Remind</a></Button><Button asChild variant="outline" className="h-11"><a href={`tel:+91${phone10(due.phone)}`}><Phone className="mr-1.5 h-4 w-4" />Call</a></Button></>}
          </div>
          {due.type === 'odoo' && <p className="text-sm text-slate-600">This invoice is only in Odoo. Enter its payments there and they show here after the next sync, or add it here as a due and collect it here.</p>}
          {due.type === 'credit' ? <>
            <div>
              <p className="mb-1 text-sm font-semibold text-slate-900">Payments</p>
              {!pays ? <Loader2 className="h-4 w-4 animate-spin text-slate-400" /> : pays.length === 0 && !(due.paid > 0) ? <p className="text-sm text-slate-500">None yet.</p> : <ul className="divide-y divide-slate-100">{pays.map((p) => (
                <li key={`${p.id}-${p.item ?? ''}`} className={`flex items-center gap-3 py-2 text-sm ${p.voided ? 'text-slate-400' : ''}`}>
                  <div className="min-w-0 flex-1"><p className={p.voided ? 'line-through' : ''}>{money(p.amount)}, {modeLabel(p.payment_method)}</p><p className="text-xs text-slate-500">{fmtDate(p.paid_on, D)}{p.reference ? `, ref. ${p.reference}` : ''}{p.voided ? `, removed: ${p.void_reason}` : p.recorded_by ? `, ${p.recorded_by}` : ''}</p></div>
                  {!p.voided && can('module_credits', 'delete') && <Button variant="ghost" size="icon" className="h-9 w-9 text-slate-400" aria-label="Remove payment" onClick={() => voidPay(p)}><Trash2 className="h-4 w-4" /></Button>}
                </li>))}{unlisted > 1 && <li className="py-2 text-sm text-slate-600">{money(unlisted)} was typed as already paid, without a date.</li>}</ul>}
            </div>
            {rate && <div className="rounded-lg border border-slate-200 px-3 py-2.5 text-sm">
              <p className="text-slate-700">Waiting for this money has cost about <span className="font-semibold tabular-nums">{money(Math.round(rate.interest_cost || 0))}</span>, at {rate.effective_monthly_pct}% a month.</p>
              {editRate ? <div className="mt-2 flex flex-wrap items-center gap-2"><input type="number" step="0.1" value={editRate.v} onChange={(e) => setEditRate({ ...editRate, v: e.target.value })} placeholder="% a month" className="h-9 w-24 rounded-md border border-slate-300 px-2 text-sm" /><label className="flex items-center gap-1.5 text-xs text-slate-600"><input type="checkbox" checked={editRate.all} onChange={(e) => setEditRate({ ...editRate, all: e.target.checked })} />all dues of this customer</label><Button size="sm" onClick={saveRate}>Save</Button><Button size="sm" variant="ghost" onClick={() => setEditRate(null)}>Cancel</Button></div>
                : can('module_credits', 'edit') && <button type="button" onClick={() => setEditRate({ v: rate.interest_rate_override ?? '', all: false })} className="text-xs text-emerald-700 hover:underline">Use another rate</button>}
            </div>}
            <div className="flex flex-wrap gap-2 border-t border-slate-100 pt-4">
              {can('module_credits', 'edit') && <Button variant="outline" size="sm" className="h-9" onClick={() => onEdit(due)}><Pencil className="mr-1.5 h-4 w-4" />Change</Button>}
              {!due.from_sale && can('module_credits', 'edit') && <Button variant="outline" size="sm" className="h-9" onClick={() => onMove(due)}><FolderInput className="mr-1.5 h-4 w-4" />It’s for a project</Button>}
              {!due.from_sale && can('module_credits', 'delete') && <Button variant="outline" size="sm" className="h-9" onClick={writeOff}>Write off</Button>}
              {!due.from_sale && !(due.paid > 0) && can('module_credits', 'delete') && <Button variant="ghost" size="sm" className="h-9 text-rose-700" onClick={remove}><Trash2 className="mr-1.5 h-4 w-4" />Delete</Button>}
              {due.from_sale && rate?.reference_id && <Button asChild variant="outline" size="sm" className="h-9"><Link to={`/dashboard/sales?sale=${rate.reference_id}`}><ExternalLink className="mr-1.5 h-4 w-4" />Open the sale</Link></Button>}
            </div>
          </> : <Button asChild variant="outline" className="h-10"><Link to={due.link}><ExternalLink className="mr-1.5 h-4 w-4" />{due.type === 'project' ? 'Open the project' : due.type === 'amc' ? 'Open the contract' : due.type === 'odoo' ? 'Open Match with Odoo' : 'Open the sale'}</Link></Button>}
        </div>
      </SheetContent>
    </Sheet>
  );
}

const CLOSED = { closed: ['Paid', 'green'], written_off: ['Written off', 'slate'], cancelled: ['Cancelled', 'slate'], moved: ['On a project', 'blue'] };
function Closed({ refresh }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState(null);
  useEffect(() => { if (open) creditsAPI.list({ status: 'all' }).then((r) => setRows(r.data.filter((c) => CLOSED[c.status]))).catch(() => setRows([])); }, [open, refresh]);
  return (
    <div>
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900" data-testid="closed-dues"><ChevronDown className={`h-4 w-4 transition-transform ${open ? '' : '-rotate-90'}`} />Paid and closed dues</button>
      {open && (!rows ? <Loading /> : <Card className="mt-2"><ul className="divide-y divide-slate-100">{rows.map((c) => (
        <li key={c.id} className="flex items-center gap-3 py-2 text-sm"><div className="min-w-0 flex-1"><p className="truncate">{c.customer_name}</p><p className="text-xs text-slate-500">{c.invoice_number || c.invoice_ref || 'Due'}{c.write_off_reason ? `, ${c.write_off_reason}` : ''}{c.moved_to ? `, ${c.moved_to}` : ''}</p></div><span className="tabular-nums">{money(c.total_amount)}</span><Chip tone={CLOSED[c.status][1]}>{CLOSED[c.status][0]}</Chip></li>
      ))}{!rows.length && <li className="py-3 text-sm text-slate-500">None yet.</li>}</ul></Card>)}
    </div>
  );
}

const VIEWS = ['people', 'bills', 'running'];
export default function Dues({ refresh, onChanged }) {
  const [sp, setSp] = useSearchParams();
  const [d, setD] = useState(null);
  const [c, setC] = useState(null);              // the same money, customer by customer
  const [find, setFind] = useState('');
  const [view, setView] = useState('people');
  const [show, setShow] = useState(() => sp.get('show') || 'all');
  const [band, setBand] = useState('');
  const [who, setWho] = useState(null);          // the customer that is open, by key
  const [open, setOpen] = useState(null);
  const [pay, setPay] = useState(null);          // a bill, or { bills } to choose from
  const [form, setForm] = useState(null);        // { due } to change one, {} to add
  const [move, setMove] = useState(null);
  const load = useCallback(() => Promise.all([accountsAPI.dues(), collectAPI.list()]).then(([a, b]) => { setD(a.data); setC(b.data); return a.data; }).catch((e) => toast.error(errText(e, 'Could not load the dues'))), []);
  useEffect(() => { load(); }, [load, refresh]);
  const wanted = sp.get('due');
  useEffect(() => {        // a link from Home, a report or the bell to one due
    if (!wanted || !d) return;
    const row = d.rows.find((r) => r.id === wanted);
    if (row) setOpen(row); else toast('That due is already paid or closed');
    const n = new URLSearchParams(sp); n.delete('due'); setSp(n, { replace: true });
  }, [wanted, d]);       // eslint-disable-line react-hooks/exhaustive-deps
  const changed = async () => { const next = await load(); setOpen((o) => (o && next ? next.rows.find((r) => r.id === o.id && r.payer === o.payer) || null : o)); onChanged?.(); };
  const q = find.trim().toLowerCase();
  const rows = useMemo(() => (d?.rows || []).filter((r) => (view === 'running') === r.running && (!q || `${r.customer} ${r.phone} ${r.ref || ''}`.toLowerCase().includes(q)) && (view === 'running' || !band || inBand(r.age_days, band))), [d, q, view, band]);
  if (!d || !c) return <Loading />;
  const s = d.summary;
  const tabs = [`Customers (${c.summary.customers})`, `Bills (${s.bills})`, `Running projects (${s.running_projects})`];
  const row = who ? c.rows.find((r) => r.key === who) || null : null;
  return (
    <div className="space-y-4" data-testid="dues">
      <div className="grid gap-3 lg:grid-cols-3">
        <section className="rounded-xl border border-slate-200 bg-white p-4 lg:col-span-2">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div><p className="font-['Outfit'] text-3xl font-semibold tabular-nums tracking-tight text-slate-900" data-testid="dues-total">{money(Math.round(s.total))}</p><p className="text-xs text-slate-500">owed by {s.customers} {s.customers === 1 ? 'customer' : 'customers'} on {s.bills} {s.bills === 1 ? 'bill' : 'bills'}{s.overdue > 0 ? `, ${money(Math.round(s.overdue))} of it late` : ''}</p></div>
            <Can module="module_credits" action="create"><Button variant="outline" size="sm" className="h-9" onClick={() => setForm({})} data-testid="add-due"><Plus className="mr-1 h-4 w-4" />Add a due</Button></Can>
          </div>
          <div className="mt-3"><AgeBar bands={s.bands} total={s.total} picked={band} onPick={(k) => { setBand(k); if (view === 'running') setView('people'); }} /></div>
        </section>
        <PromiseCard s={c.summary} onShow={(k) => { setView('people'); setBand(''); setShow(k); }} />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <div className="max-w-full overflow-x-auto"><div className="flex w-max gap-0.5 rounded-lg bg-slate-100 p-1">{VIEWS.map((k, n) => <button key={k} type="button" onClick={() => setView(k)} aria-pressed={view === k} className={`whitespace-nowrap rounded-md px-3 py-1.5 text-sm ${view === k ? 'bg-white font-medium text-slate-900 shadow-sm' : 'text-slate-600'}`} data-testid={`dues-${k}`}>{tabs[n]}</button>)}</div></div>
        <div className="relative min-w-[12rem] flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Name, phone or bill number" className={box('pl-9')} data-testid="dues-search" /></div>
      </div>
      {view === 'people' ? <CustomerList data={c} band={band} find={q} show={show} onShow={setShow} onOpen={(r) => setWho(r.key)} /> : <>
        {view === 'running' && <p className="text-sm text-slate-600">{money(Math.round(s.running))} is still to collect on projects being installed. It becomes a bill when the project is finished or its GST invoice is made.</p>}
        {rows.length === 0 ? <Empty title={find ? 'Nobody matches' : view === 'running' ? 'No running project has money left to collect' : 'Nobody owes anything'} /> : (
          <Card className="!p-0"><ul className="divide-y divide-slate-100">{rows.map((r) => (
            <li key={`${r.type}-${r.id}-${r.payer || ''}`} className="flex items-center gap-2 px-3 py-1 sm:px-4">
              <button type="button" onClick={() => setOpen(r)} className="flex min-w-0 flex-1 items-center gap-3 py-2 text-left" data-testid={`due-${r.id}`}>
                <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{r.customer}</span><span className="block text-xs text-slate-500">{dueWhat(r)}{r.billed_on ? `, ${fmtDate(r.billed_on, D)}` : ''}</span></span>
                <span className="shrink-0 text-right"><span className="block text-sm font-semibold tabular-nums text-slate-900">{money(r.balance)}</span>{r.running ? <span className="text-xs text-slate-500">of {money(r.total)}</span> : r.overdue_days > 0 ? <Chip tone={r.overdue_days > 60 ? 'red' : 'amber'}>{r.overdue_days} days late</Chip> : <span className="text-xs text-slate-500">by {fmtDate(r.due_on, D)}</span>}</span>
              </button>
              {r.type === 'odoo' ? <Chip tone="violet">Odoo</Chip> : <Can module="module_credits" action="create"><Button variant="outline" size="sm" className="hidden h-9 shrink-0 sm:inline-flex" onClick={() => setPay(r)} data-testid={`pay-${r.id}`}>Record payment</Button></Can>}
            </li>))}</ul></Card>
        )}
      </>}
      {view !== 'running' && <p className="text-xs text-slate-500">A bill is late {d.credit_days} days after its date unless it has its own pay-by date.</p>}
      <Closed refresh={refresh} />
      <CustomerSheet row={row} onClose={() => setWho(null)} onPay={(r) => { const bills = r.bills.filter((b) => b.type !== 'odoo'); if (!bills.length) toast('This bill is only in Odoo. Open it to add it here first.'); else setPay(bills.length === 1 ? bills[0] : { bills }); }} onBill={setOpen} onChanged={load} />
      <DueSheet due={open} onClose={() => setOpen(null)} onPay={setPay} onEdit={(x) => setForm({ due: x })} onMove={setMove} onChanged={changed} />
      <ReceiveDialog open={!!pay} preset={pay?.bills ? null : pay} among={pay?.bills} onClose={() => setPay(null)} onDone={changed} />
      <DueForm open={!!form} due={form?.due} onClose={() => setForm(null)} onDone={changed} />
      <MoveDialog due={move} onClose={() => setMove(null)} onDone={() => { setOpen(null); changed(); }} />
    </div>
  );
}
