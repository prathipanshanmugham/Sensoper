/* The three things people enter in Accounts: money received, money paid out, and a count of the cash or the bank balance.
 * ReceiveDialog is also used on the project, sale and maintenance-contract pages, so a payment is entered the same way everywhere. */
import { useEffect, useMemo, useState } from 'react';
import { ChevronRight, Loader2, Search } from 'lucide-react';
import { toast } from 'sonner';
import { accountsAPI, amcAPI, dailyReportsAPI, loansAPI, paymentsAPI, salesAPI, vendorsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Chip, Field, errText, inputCls, todayISO, box } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import { PAID_CHANNELS, channelKey } from '../../lib/channels';
import { AmountInput, Choice, Group, IN_KINDS, money, num, useBranches, useCostTypes, usePayModes } from './bits';
import { useAuth } from '../../contexts/AuthContext';

const Shell = ({ title, sub, children, footer, testid }) => (
  <DialogContent className="flex max-h-[92dvh] max-w-md flex-col gap-0 p-0" data-testid={testid}>
    <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left">
      <DialogTitle className="font-['Outfit'] text-lg">{title}</DialogTitle>
      <DialogDescription className={sub ? 'text-xs text-slate-500' : 'sr-only'}>{sub || title}</DialogDescription>
    </DialogHeader>
    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">{children}</div>
    {footer && <DialogFooter className="flex-row justify-end gap-2 border-t border-slate-100 px-5 py-3">{footer}</DialogFooter>}
  </DialogContent>
);
const SaveButton = ({ busy, onClick, children, testid }) => (
  <Button onClick={onClick} disabled={busy} className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" data-testid={testid}>{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{children}</Button>
);

/** What a due is for, in a few words. */
export const dueWhat = (d) => [{ credit: d.from_sale ? 'Direct sale' : 'Due', sale: 'Direct sale', project: d.payer === 'subsidy' ? 'Subsidy' : 'Project', amc: 'Maintenance contract', odoo: 'Odoo invoice' }[d.type], d.ref].filter(Boolean).join(' ');

/** On a sale, project or contract page the payment goes through that page's own right to take money; the Accounts page uses its own. */
const OWN = {
  sale: (id, p) => salesAPI.addPayment(id, { amount: p.amount, mode: p.mode, reference: p.reference, notes: p.notes, paid_on: p.paid_on }),
  project: (id, p) => paymentsAPI.create({ project_id: id, amount: p.amount, payment_method: p.mode, reference: p.reference, notes: p.notes, paid_on: p.paid_on, payer: p.payer }),
  amc: (id, p) => amcAPI.addPayment(id, { amount: p.amount, payment_method: p.mode, reference: p.reference, notes: p.notes, paid_on: p.paid_on }),
};

/** `preset`: the bill it is for. `among`: one customer's bills, to choose from. */
export function ReceiveDialog({ open, preset = null, among = null, own = false, onClose, onDone }) {
  const modes = usePayModes();
  const [dues, setDues] = useState(null);
  const [find, setFind] = useState('');
  const [due, setDue] = useState(null);           // the bill it is for; { type: 'other' } for anything else
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));
  const pick = (d) => { setDue(d); setF({ amount: d.type === 'other' ? '' : String(Math.round((d.suggest ?? d.balance ?? 0) * 100) / 100 || ''), mode: 'cash', paid_on: todayISO(), reference: '', notes: '', category: 'advance' }); };
  useEffect(() => {
    if (!open) return;
    setFind(''); setDue(null);
    if (preset) pick(preset);
    else if (among) setDues(among);
    else { setDues(null); accountsAPI.dues().then((r) => setDues(r.data.rows)).catch((e) => { setDues([]); toast.error(errText(e, 'Could not load the dues')); }); }
  }, [open, preset, among]);
  const shown = useMemo(() => {
    const q = find.trim().toLowerCase();
    return (dues || []).filter((d) => d.type !== 'odoo').filter((d) => !q || `${d.customer} ${d.phone} ${d.ref || ''}`.toLowerCase().includes(q)).slice(0, 40);
  }, [dues, find]);
  const save = async () => {
    const amount = num(f.amount);
    if (!(amount > 0)) { toast.error('Enter the amount received'); return; }
    if (due.type === 'other' && !f.notes.trim()) { toast.error('Say who paid it or what it was for'); return; }
    setBusy(true);
    try {
      const paid = { amount, mode: f.mode, paid_on: f.paid_on, reference: f.reference, notes: f.notes, payer: due.payer || 'customer' };
      const r = own ? await OWN[due.type](due.id, paid) : await accountsAPI.receive({ ...paid, against: due.type, id: due.id, category: due.type === 'other' ? f.category : undefined });
      toast.success((!own && r.data.message) || `${money(amount)} received`);
      onDone?.(r.data); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save the payment')); } finally { setBusy(false); }
  };
  const left = due && due.type !== 'other' && due.balance != null ? Math.round((due.balance - (num(f.amount) || 0)) * 100) / 100 : null;
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      {!due ? (
        <Shell title={among ? `Which bill did ${among[0]?.customer} pay?` : 'Who paid?'} sub="Pick the bill the money is for" testid="receive-pick">
          {!among && <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Name, phone, bill or project number" className={box('pl-9')} data-testid="receive-search" />
          </div>}
          {!dues ? <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-emerald-600" /></div> : (
            <ul className="-mx-2 divide-y divide-slate-100">
              {shown.map((d) => (
                <li key={`${d.type}-${d.id}-${d.payer || ''}`}>
                  <button type="button" onClick={() => pick(d)} className="flex w-full items-center gap-3 rounded-md px-2 py-2.5 text-left hover:bg-slate-50" data-testid={`receive-due-${d.id}`}>
                    <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{d.customer}</span><span className="block text-xs text-slate-500">{dueWhat(d)}{d.running ? ', in progress' : ''}</span></span>
                    <span className="text-sm font-semibold tabular-nums text-slate-900">{money(d.balance)}</span><ChevronRight className="h-4 w-4 shrink-0 text-slate-300" />
                  </button>
                </li>
              ))}
              {!shown.length && <li className="px-2 py-4 text-sm text-slate-500">{find ? `Nobody called “${find}” owes anything.` : 'Nobody owes anything right now.'}</li>}
            </ul>
          )}
          {!among && <><button type="button" onClick={() => pick({ type: 'other' })} className="flex w-full items-center gap-3 rounded-lg border border-slate-200 px-3 py-3 text-left hover:border-emerald-300" data-testid="receive-other">
            <span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">Something else</span><span className="block text-xs text-slate-500">Interest, a loan, owner’s money, a refund, an advance with no bill yet</span></span><ChevronRight className="h-4 w-4 text-slate-300" />
          </button>
          <p className="text-xs text-slate-500">An advance on a quotation that isn’t approved yet is entered on that project’s page.</p></>}
        </Shell>
      ) : (
        <Shell title={due.type === 'other' ? 'Money received' : `Payment from ${due.customer}`} sub={due.type === 'other' ? 'Not for a bill in the system' : `${dueWhat(due)}${due.balance != null ? `, ${money(due.balance)} due` : ''}`} testid="receive-form"
          footer={<><Button variant="outline" className="h-11" onClick={() => (preset ? onClose() : setDue(null))}>{preset ? 'Cancel' : 'Back'}</Button><SaveButton busy={busy} onClick={save} testid="receive-save">Save payment</SaveButton></>}>
          {due.type === 'other' && <Group label="What was it?"><Choice options={IN_KINDS} value={f.category} onChange={set('category')} testid="receive-kind" label="What was it" /></Group>}
          <Field label="Amount received" hint={left == null ? undefined : left > 0.99 ? `${money(left)} will still be due` : left < -1 ? `That is ${money(-left)} more than is due` : 'Pays it in full'}><AmountInput value={f.amount} onChange={set('amount')} testid="receive-amount" autoFocus /></Field>
          <Group label="How was it paid?"><Choice options={modes} value={f.mode} onChange={set('mode')} testid="receive-mode" label="How was it paid" /></Group>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Received on"><input type="date" max={todayISO()} value={f.paid_on} onChange={set('paid_on')} className={inputCls} data-testid="receive-date" /></Field>
            <Field label="Reference"><input value={f.reference} onChange={set('reference')} placeholder="UPI or cheque no." className={inputCls} data-testid="receive-reference" /></Field>
          </div>
          <Field label={due.type === 'other' ? 'Who paid, and for what *' : 'Note'}><input value={f.notes} onChange={set('notes')} className={inputCls} data-testid="receive-notes" /></Field>
        </Shell>
      )}
    </Dialog>
  );
}

const OUT_KINDS = [['operational_expense', 'Running cost'], ['marketing_expense', 'Marketing'], ['vendor_payment', 'Supplier'], ['gst_payment', 'GST paid'], ['transfer', 'Between our accounts'], ['other_payment', 'Other']];
const ACCOUNTS = [['cash', 'Cash'], ['bank', 'Bank'], ['od', 'Overdraft']];
const OUT_HINT = {
  operational_expense: 'Petrol, transport, tools, office. Rent, EB, software and the like are quicker under Fixed costs.',
  marketing_expense: 'Counts towards what a new customer costs',
  vendor_payment: 'Pays a purchase order that is already entered. It isn’t counted as a cost again.',
  gst_payment: 'What was paid to the government for a month’s return',
  transfer: 'Money moved from one of our own accounts to another. Neither a cost nor income.',
  other_payment: 'A deposit, money taken by the owner. Not counted as a running cost.',
};

/** The projects a cost can be for, asked for once when a form needs them. */
export function useSiteProjects(on) {
  const [list, setList] = useState(null);
  useEffect(() => { if (on && !list) dailyReportsAPI.projects().then((r) => setList((r.data || []).filter((p) => ['approved', 'completed'].includes(p.status)))).catch(() => setList([])); }, [on, list]);
  return list || [];
}
export const projectLabel = (p) => `${p.customer?.name || 'No name'}, ${p.reference_number}${p.status === 'completed' ? ' (finished)' : ''}`;

/** `project` ({id, label}): opened on a project's page, the cost is for that one. */
export function SpendDialog({ open, entry = null, kind = 'operational_expense', project = null, onClose, onDone }) {
  const modes = usePayModes();
  const types = useCostTypes(open);
  const projects = useSiteProjects(open && !project);
  const { user } = useAuth();
  const branches = useBranches(open);
  const accounts = modes.some(([k]) => k === 'od') ? ACCOUNTS : ACCOUNTS.slice(0, 2);
  const [f, setF] = useState({});
  const [vendors, setVendors] = useState([]);
  const [busy, setBusy] = useState(false);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));
  useEffect(() => {
    if (!open) return;
    setF(entry ? { ...entry, location_id: entry.location_id || 'all', amount: String(entry.amount), marketing_channel: channelKey(entry.marketing_channel) || 'google_ads', paid_by: entry.paid_by || 'cash' }
      : { entry_type: kind, entry_date: todayISO(), amount: '', description: '', paid_by: kind === 'vendor_payment' || kind === 'gst_payment' ? 'bank' : 'cash', marketing_channel: 'google_ads', campaign_name: '', target_district: '', direction: 'cash_to_bank', vendor_name: '', po_number: '', project_id: project?.id || '', cost_type: project ? 'transport' : '', location_id: user?.branch_id || 'all' });
  }, [open, entry, kind, project?.id]);          // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (open && f.entry_type === 'vendor_payment' && !vendors.length) vendorsAPI.list().then((r) => setVendors((r.data?.vendors || r.data || []).map((v) => v.name).filter(Boolean))).catch(() => {}); }, [open, f.entry_type, vendors.length]);
  const t = f.entry_type, ofBranch = branches.length > 1 && ['operational_expense', 'marketing_expense', 'partner_payment'].includes(t) && !project && !f.project_id;          // a project's cost belongs to the project's branch
  const move = (n, v) => setF((x) => {        // from and to are never the same account: picking one that is taken swaps them
    const was = (x.direction || 'cash_to_bank').split('_to_'), now = [...was];
    now[n] = v; if (now[0] === now[1]) now[1 - n] = was[n];
    return { ...x, direction: now.join('_to_') };
  });
  const type = (k) => setF((x) => ({ ...x, entry_type: k, paid_by: ['vendor_payment', 'gst_payment'].includes(k) ? 'bank' : x.paid_by || 'cash' }));
  const save = async () => {
    const amount = num(f.amount);
    if (!(amount > 0)) { toast.error('Enter the amount'); return; }
    if (t !== 'transfer' && !String(f.description || '').trim() && !(t === 'vendor_payment' && f.vendor_name.trim())) { toast.error(t === 'vendor_payment' ? 'Say which supplier was paid' : 'Say what it was for'); return; }
    setBusy(true);
    try {
      const body = { entry_type: t, entry_date: f.entry_date, amount, description: f.description || '', paid_by: f.paid_by, ...(t === 'marketing_expense' ? { marketing_channel: f.marketing_channel, campaign_name: f.campaign_name || '', target_district: f.target_district || '' } : {}),
        ...(['operational_expense', 'partner_payment'].includes(t) ? { project_id: f.project_id || '', cost_type: f.project_id ? f.cost_type || null : null } : {}),
        ...(ofBranch ? { location_id: f.location_id || 'all' } : {}), ...(t === 'transfer' ? { direction: f.direction } : {}), ...(t === 'vendor_payment' ? { vendor_name: f.vendor_name || '', po_number: f.po_number || '' } : {}) };
      const made = entry ? await accountsAPI.update(entry.id, body) : await accountsAPI.create(body), due = made.data?.fixed;          // the rent, typed here: it isn't asked for again
      const wallet = t === 'transfer' ? null : f.paid_by === 'cash' ? 'cash' : null, b = wallet && await accountsAPI.cashBook('cash').catch(() => null);
      toast.success(['Saved', due && `It counts as ${due.name} for ${due.label} under Fixed costs`, b && `Cash in hand is now ${money(b.data.amount)}`].filter(Boolean).join('. '));
      onDone?.(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <Shell title={entry ? 'Change this entry' : project ? `Cost for ${project.label}` : 'Money paid out'} testid="spend-form" footer={<><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><SaveButton busy={busy} onClick={save} testid="spend-save">Save</SaveButton></>}>
        {!project && (!entry || t !== 'partner_payment') && <Group label="What was it?" hint={OUT_HINT[t]}><Choice options={OUT_KINDS} value={t} onChange={type} testid="spend-kind" label="What was it" /></Group>}
        {t === 'transfer' && (
          <div className="grid grid-cols-2 gap-3">
            {[['From', 0], ['To', 1]].map(([l, n]) => (
              <Field key={l} label={l}><select value={(f.direction || 'cash_to_bank').split('_to_')[n]} onChange={(e) => move(n, e.target.value)} className={inputCls} data-testid={`spend-${l.toLowerCase()}`}>{accounts.map(([k, x]) => <option key={k} value={k}>{x}</option>)}</select></Field>
            ))}
          </div>
        )}
        <Field label="Amount"><AmountInput value={f.amount ?? ''} onChange={set('amount')} testid="spend-amount" autoFocus /></Field>
        {t === 'vendor_payment' && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Supplier *"><input list="spend-vendors" value={f.vendor_name || ''} onChange={set('vendor_name')} className={inputCls} data-testid="spend-vendor" /><datalist id="spend-vendors">{vendors.map((v) => <option key={v} value={v} />)}</datalist></Field>
            <Field label="Purchase order"><input value={f.po_number || ''} onChange={set('po_number')} placeholder="PO-HO-0031" className={inputCls} /></Field>
          </div>
        )}
        {t === 'marketing_expense' && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Where was it spent?" className="col-span-2"><select value={f.marketing_channel} onChange={set('marketing_channel')} className={inputCls} data-testid="spend-channel">{PAID_CHANNELS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
            <Field label="Campaign"><input value={f.campaign_name || ''} onChange={set('campaign_name')} className={inputCls} /></Field>
            <Field label="District"><input value={f.target_district || ''} onChange={set('target_district')} className={inputCls} /></Field>
          </div>
        )}
        {['operational_expense', 'partner_payment'].includes(t) && !project && (
          <Field label="For a project?" hint={f.project_id ? 'It counts in what that project really cost.' : undefined}><select value={f.project_id || ''} onChange={set('project_id')} className={inputCls} data-testid="spend-project"><option value="">No, for the business</option>{f.project_id && !projects.some((p) => p.id === f.project_id) && <option value={f.project_id}>This entry’s project</option>}{projects.map((p) => <option key={p.id} value={p.id}>{projectLabel(p)}</option>)}</select></Field>
        )}
        {f.project_id && ['operational_expense', 'partner_payment'].includes(t) && types.length > 0 && <Group label="What kind of cost?" hint={f.cost_type ? undefined : 'Left open, it is worked out from the words.'}><Choice options={types} value={f.cost_type || ''} onChange={(v) => setF((x) => ({ ...x, cost_type: x.cost_type === v ? '' : v }))} testid="spend-type" label="What kind of cost" /></Group>}
        <Field label={t === 'transfer' || t === 'vendor_payment' ? 'Note' : 'What was it for? *'} hint={/salar|wage/i.test(f.description || '') ? 'A salary marked as paid in Payroll is already counted. Enter it here only if this person isn’t in Payroll.' : undefined}>
          <input value={f.description || ''} onChange={set('description')} placeholder={{ operational_expense: f.project_id ? 'Lorry from the store to the site' : 'Petrol for the van', marketing_expense: 'Diwali offer', gst_payment: 'GST for November' }[t] || ''} className={inputCls} data-testid="spend-what" />
        </Field>
        {ofBranch && <Field label="Which branch is it for?" hint={f.location_id === 'all' ? 'Not taken off any one branch’s profit.' : undefined}><select value={f.location_id || 'all'} onChange={set('location_id')} className={inputCls} data-testid="spend-branch">{branches.map((b) => <option key={b.id} value={b.id}>{b.short}</option>)}<option value="all">All branches share it</option></select></Field>}
        {t !== 'transfer' && <Group label="Paid by"><Choice options={modes} value={f.paid_by} onChange={set('paid_by')} testid="spend-mode" label="Paid by" /></Group>}
        <Field label="Date"><input type="date" max={todayISO()} value={f.entry_date || ''} onChange={set('entry_date')} className={inputCls} data-testid="spend-date" /></Field>
      </Shell>
    </Dialog>
  );
}

/** "I counted the cash" / "the bank statement says": everything after it is added and taken off by itself. An overdraft has a limit,
 *  so the app may show what is used or what is left; either will do. */
const COUNT = {
  cash: { title: 'Count the cash', sub: 'All the notes and coins you have right now', label: 'Cash counted', day: 'Counted on' },
  bank: { title: 'Bank balance', sub: 'What the bank app or statement shows right now', label: 'Balance', day: 'Balance on' },
  od: { title: 'Overdraft balance', sub: 'What the bank app or statement shows for the overdraft account', label: 'Used', day: 'Balance on' },
};
export function CountDialog({ open, wallet = 'cash', now = null, od = null, onClose, onDone }) {
  const [amount, setAmount] = useState('');
  const [shows, setShows] = useState('used');
  const [day, setDay] = useState(todayISO());
  const [busy, setBusy] = useState(false);
  const cash = wallet === 'cash', limit = wallet === 'od' ? od?.limit || 0 : null;
  const w = COUNT[wallet] || COUNT.cash;
  useEffect(() => { if (open) { setAmount(''); setDay(todayISO()); setShows('used'); } }, [open, wallet]);
  const typed = num(amount);
  const value = limit != null && shows === 'left' ? Math.round((limit - typed) * 100) / 100 : typed;
  const diff = now != null && Number.isFinite(value) && day === todayISO() ? Math.round((value - now) * 100) / 100 : null;
  const save = async () => {
    if (!Number.isFinite(typed)) { toast.error(cash ? 'Enter the cash you counted' : 'Enter the balance on the bank statement'); return; }
    if (limit != null && shows === 'left' && typed > limit && !(await confirmAction({ title: 'More than the limit?', message: `The limit is ${money(limit)}. If this is right, nothing is used and the rest is your own money in the account.`, confirmLabel: 'Yes, save' }))) return;
    setBusy(true);
    try {
      if (limit != null) await loansAPI.addPayment(od.id, { kind: 'balance', amount: value, date: day });
      else await accountsAPI.create({ entry_type: cash ? 'cash_on_hand' : 'account_balance', entry_date: day, amount: typed, description: cash ? 'Cash counted' : 'Bank statement balance' });
      toast.success(limit != null ? `${money(value)} used, ${money(limit - value)} left to use` : cash ? `Cash in hand starts from ${money(typed)}` : `Bank balance starts from ${money(typed)}`);
      onDone?.(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <Shell title={w.title} sub={w.sub} testid="count-form"
        footer={<><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><SaveButton busy={busy} onClick={save} testid="count-save">Save</SaveButton></>}>
        {limit != null && <Group label="Which figure are you typing?" hint={`The limit is ${money(limit)}`}><Choice options={[['used', 'What is used'], ['left', 'What is left to use']]} value={shows} onChange={setShows} testid="count-shows" label="Which figure" /></Group>}
        <Field label={limit != null && shows === 'left' ? 'Left to use' : w.label} hint={limit != null && Number.isFinite(typed) ? (shows === 'left' ? `${money(value)} is used` : `${money(limit - value)} is left to use`) : undefined}><AmountInput value={amount} onChange={setAmount} testid="count-amount" autoFocus /></Field>
        {diff != null && <p className="flex flex-wrap items-center gap-2 text-sm text-slate-600">The entries say {money(now)}{limit != null ? ' used' : ''}. {Math.abs(diff) < 1 ? <Chip tone="green">It matches</Chip> : <Chip tone="amber">{money(Math.abs(diff))} {diff < 0 ? (limit != null ? 'less' : 'short') : 'more'}</Chip>}</p>}
        <Field label={w.day}><input type="date" max={todayISO()} value={day} onChange={(e) => setDay(e.target.value)} className={inputCls} /></Field>
        <p className="text-xs text-slate-500">Money received isn’t typed here. Use “Money received”, and it is added by itself.</p>
      </Shell>
    </Dialog>
  );
}
