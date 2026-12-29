/* Accounts → GST: worked out from sales, project invoices and purchases, month by month. Manual entries cover older bills. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronRight, Loader2, Pencil, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { accountsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import Can from '../Can';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Card, Field, Loading, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import { AmountInput, Choice, Group, money, num } from './bits';

const KINDS = [['gst_paid', 'On a sale'], ['gst_input', 'On a purchase']];

function ManualForm({ open, entry, onClose, onDone }) {
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setF(entry ? { ...entry, amount: String(entry.amount) } : { entry_type: 'gst_input', entry_date: todayISO(), amount: '', description: '' }); }, [open, entry]);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));
  const save = async () => {
    if (!(num(f.amount) > 0)) { toast.error('Enter the GST amount'); return; }
    setBusy(true);
    try { const body = { entry_type: f.entry_type, entry_date: f.entry_date, amount: num(f.amount), description: f.description || '' }; if (entry) await accountsAPI.update(entry.id, body); else await accountsAPI.create(body); toast.success('Saved'); onDone(); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="gst-form">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">{entry ? 'Change this GST entry' : 'GST not in the system'}</DialogTitle><DialogDescription className="text-xs">Only for a bill that isn’t entered as a sale, invoice or purchase. Those are counted already.</DialogDescription></DialogHeader>
        <div className="space-y-4">
          <Group label="GST"><Choice options={KINDS} value={f.entry_type} onChange={set('entry_type')} testid="gst-kind" label="GST" /></Group>
          <Field label="GST amount"><AmountInput value={f.amount ?? ''} onChange={set('amount')} testid="gst-amount" /></Field>
          <Field label="Bill date"><input type="date" max={todayISO()} value={f.entry_date || ''} onChange={set('entry_date')} className={inputCls} /></Field>
          <Field label="Which bill"><input value={f.description || ''} onChange={set('description')} className={inputCls} /></Field>
        </div>
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy} className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" data-testid="gst-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function Gst({ refresh, onPaid, onChanged }) {
  const { can } = useAuth();
  const [d, setD] = useState(null);
  const [manual, setManual] = useState([]);
  const [form, setForm] = useState(null);
  const load = useCallback(async () => {
    try { const [g, m] = await Promise.all([accountsAPI.gst({ months: 12 }), accountsAPI.list({ entry_type: 'gst_paid,gst_input' })]); setD(g.data); setManual(m.data); }
    catch (e) { toast.error(errText(e, 'Could not load the GST')); }
  }, []);
  useEffect(() => { load(); }, [load, refresh]);
  if (!d) return <Loading />;
  const months = d.months.filter((m, i) => i === 0 || m.output || m.input || m.paid || m.no_gst_orders);
  const now = d.months[0];
  const missing = d.months.reduce((t, m) => t + (m.no_gst_orders || 0), 0);
  const remove = async (e) => { if (await confirmAction({ title: `Delete this ${money(e.amount)} GST entry?`, message: e.description, confirmLabel: 'Delete', tone: 'danger' })) { try { await accountsAPI.delete(e.id); load(); onChanged?.(); } catch (x) { toast.error(errText(x)); } } };
  return (
    <div className="space-y-4" data-testid="gst">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="font-['Outfit'] text-3xl font-semibold tabular-nums tracking-tight text-slate-900" data-testid="gst-net">{money(Math.abs(now.net))}</p>
          <p className="text-xs text-slate-500">{now.net >= 0 ? 'to pay' : 'credit to carry forward'} for {now.label} so far: {money(now.output)} on sales, less {money(now.input)} on purchases</p>
        </div>
        <Can module="module_credits" action="create"><div className="flex gap-2"><Button variant="outline" className="h-10" onClick={() => setForm({})} data-testid="gst-add">Add a missing bill</Button><Button variant="outline" className="h-10" onClick={onPaid} data-testid="gst-pay">GST paid</Button></div></Can>
      </div>
      {d.to_fix > 0 && <Link to="/dashboard/data-check?group=gst" className="flex items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-950 hover:border-amber-300" data-testid="gst-to-fix"><span className="flex-1">{d.to_fix} thing{d.to_fix === 1 ? '' : 's'} about GST to put right: missing rates or codes, rates that have ended, wrong GSTINs.</span><ChevronRight className="h-4 w-4 shrink-0" /></Link>}
      {missing > 0 && !(d.to_fix > 0) && <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">{missing} {missing === 1 ? 'purchase order has' : 'purchase orders have'} no GST rate, so the GST in {missing === 1 ? 'it' : 'them'} isn’t claimed here. <Link to="/dashboard/purchase-inbound" className="font-medium underline">Add the rates on the orders</Link></p>}
      <Card title="Month by month" sub="Worked out from the bills in the system. Your accountant’s return is the final word." className="overflow-hidden">
        <div className="-mx-3 overflow-x-auto sm:-mx-4"><table className="w-full min-w-[560px] text-sm">
          <thead><tr className="border-b border-slate-200 text-left text-xs text-slate-500">{['Month', 'On sales', 'On purchases', 'To pay', 'Paid'].map((h, i) => <th key={h} className={`px-4 py-2 font-medium ${i ? 'text-right' : ''}`}>{h}</th>)}</tr></thead>
          <tbody className="tabular-nums">{months.map((m) => (
            <tr key={m.month} className="border-b border-slate-100 last:border-0"><td className="px-4 py-2.5 text-slate-700">{m.label}{m.no_gst_orders > 0 && <span className="block text-xs text-amber-800">{m.no_gst_orders} without a rate</span>}</td><td className="px-4 py-2.5 text-right">{money(m.output)}</td><td className="px-4 py-2.5 text-right">{money(m.input)}</td><td className="px-4 py-2.5 text-right font-medium">{m.net >= 0 ? money(m.net) : <span className="text-emerald-700">{money(-m.net)} credit</span>}</td><td className="px-4 py-2.5 text-right">{m.paid ? money(m.paid) : '—'}</td></tr>
          ))}</tbody>
        </table></div>
      </Card>
      {manual.length > 0 && <Card title="Typed by hand"><ul className="divide-y divide-slate-100">{manual.map((e) => (
        <li key={e.id} className="flex items-center gap-2 py-2 text-sm"><div className="min-w-0 flex-1"><p className="truncate">{e.description || (e.entry_type === 'gst_input' ? 'GST on a purchase' : 'GST on a sale')}</p><p className="text-xs text-slate-500">{fmtDate(e.entry_date)}, {e.entry_type === 'gst_input' ? 'on a purchase' : 'on a sale'}{e.entered_by ? `, ${e.entered_by}` : ''}</p></div><span className="font-medium tabular-nums">{money(e.amount)}</span>
          {can('module_credits', 'edit') && <Button variant="ghost" size="icon" className="h-9 w-9 text-slate-400" aria-label="Change" onClick={() => setForm({ entry: e })}><Pencil className="h-4 w-4" /></Button>}
          {can('module_credits', 'delete') && <Button variant="ghost" size="icon" className="h-9 w-9 text-slate-400" aria-label="Delete" onClick={() => remove(e)}><Trash2 className="h-4 w-4" /></Button>}</li>
      ))}</ul></Card>}
      <ManualForm open={!!form} entry={form?.entry} onClose={() => setForm(null)} onDone={() => { load(); onChanged?.(); }} />
    </div>
  );
}
