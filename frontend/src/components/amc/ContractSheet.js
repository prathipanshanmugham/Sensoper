/* One maintenance contract: its money, its visits, its details, and what can be done with it. */
import { useCallback, useEffect, useState } from 'react';
import { CalendarPlus, IndianRupee, Pencil, Phone, RefreshCw } from 'lucide-react';
import { toast } from 'sonner';
import { amcAPI } from '../../utils/api';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Loading, box, errText, fmtDate } from '../kit/PageBits';
import { askReason } from '../kit/confirm';
import { ReceiveDialog } from '../accounts/MoneyDialogs';
import { modeLabel, money } from '../accounts/bits';
import { Facts } from '../project/bits';
import { PlanVisitDialog, RenewDialog, VisitDoneDialog } from './AmcDialogs';
import ContractForm from './ContractForm';
import { BILLING, COVER, plantOf, stateOf } from './amcCommon';

const nameOf = (list, k) => (list.find(([v]) => v === k) || [null, null])[1];

export function VisitRow({ v, showCustomer, can, onDone, onMove, onCancel, onOpen }) {
  const planned = v.status === 'scheduled', late = planned && v.overdue;
  return (
    <li className="px-4 py-3" data-testid={`amc-visit-${v.id}`}>
      <div className="flex items-start gap-3"><button type="button" disabled={!onOpen} onClick={onOpen} className="min-w-0 flex-1 text-left"><span className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-900">{fmtDate(v.actual_date || v.scheduled_date)}{late && <Chip tone="red">Late</Chip>}{v.status === 'completed' && <Chip tone="green">Done</Chip>}{v.status === 'cancelled' && <Chip>Cancelled</Chip>}</span><span className="block text-xs text-slate-600">{[showCustomer && v.customer_name, v.technician_name || (planned ? 'Nobody chosen yet' : null), showCustomer && v.district].filter(Boolean).join(', ')}</span></button>
        {planned && can && <div className="flex shrink-0 gap-1"><Button variant="outline" className="h-10 px-3" onClick={() => onDone(v)} data-testid={`amc-visit-done-${v.id}`}>Done</Button><Button variant="ghost" className="h-10 px-2.5" onClick={() => onMove(v)} data-testid={`amc-visit-move-${v.id}`}>Change</Button></div>}</div>
      {(v.issues_found || v.notes || v.cancel_reason) && <p className="mt-1 text-sm text-slate-700">{[v.issues_found && `Found: ${v.issues_found}`, v.notes, v.status === 'cancelled' && v.cancel_reason].filter(Boolean).join('. ')}</p>}
      {planned && can && onCancel && <button type="button" onClick={() => onCancel(v)} className="mt-1 text-xs text-slate-500 underline hover:text-rose-700" data-testid={`amc-visit-cancel-${v.id}`}>Cancel this visit</button>}
    </li>
  );
}

export const cancelVisit = async (v, then) => {
  const why = await askReason({ title: 'Cancel this visit?', message: `${v.customer_name ? `${v.customer_name}, ` : ''}${fmtDate(v.scheduled_date)}`, confirmLabel: 'Cancel visit', cancelLabel: 'Keep it', placeholder: 'Customer is away' });
  if (why === null) return;
  try { await amcAPI.cancelVisit(v.id, why); toast.success('Visit cancelled'); then?.(); } catch (e) { toast.error(errText(e, 'Could not cancel the visit')); }
};

export default function ContractSheet({ id, canEdit, manager, admin, onClose, onChanged, onOpen }) {
  const [c, setC] = useState(null);
  const [notes, setNotes] = useState('');
  const [dlg, setDlg] = useState('');          // pay | visit | renew | edit
  const [visit, setVisit] = useState(null);
  const [done, setDone] = useState(null);
  const load = useCallback(() => { if (id) amcAPI.get(id).then((r) => { setC(r.data); setNotes(r.data.notes || ''); }).catch((e) => { toast.error(errText(e, 'Could not open the contract')); onClose(); }); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setC(null); setDlg(''); load(); }, [load]);
  useLiveRefresh(['amc', 'money'], load);
  const changed = () => { load(); onChanged?.(); };
  const act = async (call, ok, fail) => { try { await call(); toast.success(ok); changed(); return true; } catch (e) { toast.error(errText(e, fail)); return false; } };
  const cancel = async () => {
    const why = await askReason({ title: `Cancel ${c.contract_number}?`, message: 'Its planned visits are dropped and it is no longer billed. Payments already received stay in the books.', confirmLabel: 'Cancel contract', cancelLabel: 'Keep it', placeholder: 'Customer sold the house' });
    if (why !== null) act(() => amcAPI.cancel(c.id, why), 'Contract cancelled', 'Could not cancel');
  };
  const remove = async () => {
    const typed = await askReason({ title: `Delete ${c.contract_number} for good?`, message: 'The contract, its visits and its reminders are removed. This can’t be undone.', label: `Type ${c.contract_number} to confirm`, placeholder: c.contract_number, confirmLabel: 'Delete' });
    if (typed !== null && await act(() => amcAPI.hardDelete(c.id, typed), 'Contract deleted', 'Could not delete')) onClose();
  };
  const live = c && ['active', 'upcoming'].includes(c.status), chip = c ? stateOf(c) : ['', 'slate'];
  return (
    <>
      <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
        <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="amc-contract-sheet">
          <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="flex flex-wrap items-center gap-2 pr-6 font-['Outfit']">{c?.customer_name || 'Contract'}{c && <Chip tone={chip[1]}>{chip[0]}</Chip>}</SheetTitle><SheetDescription className="text-xs">{c ? `${c.contract_number}${c.created_by ? `, made by ${c.created_by}` : ''}` : 'Opening'}</SheetDescription></SheetHeader>
          {!c ? <Loading /> : <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4">
            {!(c.value > 0) && c.status !== 'cancelled' && <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950" data-testid="amc-no-price">This contract has no price, so nothing is billed on it.{manager && <> <button type="button" className="font-medium underline" onClick={() => setDlg('edit')}>Enter the price</button></>}</p>}
            {(c.value > 0 || c.total_collected > 0) && <section><div className="grid grid-cols-3 gap-2 text-sm">{[['For the term', c.value, 'with GST'], ['Received', c.total_collected, ''], ['Due now', c.outstanding, c.next_billing_date ? `next bill ${fmtDate(c.next_billing_date, { day: 'numeric', month: 'short' })}` : '']].map(([l, v, s]) => <div key={l} className="rounded-xl border border-slate-200 p-3"><p className="text-xs text-slate-500">{l}</p><p className="mt-0.5 font-['Outfit'] text-lg font-semibold tabular-nums text-slate-900">{money(v)}</p>{s && <p className="text-[11px] text-slate-500">{s}</p>}</div>)}</div>
              {canEdit && c.balance > 0 && <Button className="mt-3 h-11 w-full bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setDlg('pay')} data-testid="amc-pay"><IndianRupee className="mr-1.5 h-4 w-4" />Receive a payment</Button>}
              {c.payments?.length > 0 && <ul className="mt-3 divide-y divide-slate-100 text-sm" data-testid="amc-payments">{c.payments.map((p) => <li key={p.id} className="flex justify-between gap-3 py-2"><span className="min-w-0"><span className={p.voided ? 'text-slate-400 line-through' : 'text-slate-900'}>{fmtDate(p.paid_on)}, {modeLabel(p.mode)}</span><span className="block text-xs text-slate-500">{[p.voided ? `Removed: ${p.void_reason || 'no reason given'}` : null, p.reference, p.notes, p.by].filter(Boolean).join(', ')}</span></span><span className={`shrink-0 font-medium tabular-nums ${p.voided ? 'text-slate-400 line-through' : 'text-slate-900'}`}>{money(p.amount)}</span></li>)}</ul>}</section>}
            <section><div className="flex items-center justify-between gap-3"><p className="text-sm font-semibold text-slate-900">Visits<span className="font-normal text-slate-500">, {c.visits_completed} done of {c.visits_in_term} this term</span></p>{live && canEdit && <Button variant="outline" className="h-10" onClick={() => { setVisit(null); setDlg('visit'); }} data-testid="amc-sheet-plan-visit"><CalendarPlus className="mr-1.5 h-4 w-4" />Plan a visit</Button>}</div>
              {c.visit_history?.length ? <ul className="mt-2 divide-y divide-slate-100 rounded-xl border border-slate-200">{c.visit_history.map((v) => <VisitRow key={v.id} v={{ ...v, overdue: v.status === 'scheduled' && v.scheduled_date < new Date().toLocaleDateString('en-CA') }} can={canEdit} onDone={(x) => setDone({ ...x, customer_name: c.customer_name })} onMove={(x) => { setVisit(x); setDlg('visit'); }} onCancel={manager ? (x) => cancelVisit(x, changed) : undefined} />)}</ul> : <p className="mt-2 text-sm text-slate-500">No visit planned yet.</p>}</section>
            <section><Facts rows={[['Plant', plantOf(c)], ['Plan', c.plan_name], ['Covers', nameOf(COVER, c.contract_type)], ['Runs', `${fmtDate(c.start_date)} to ${fmtDate(c.end_date)}`], ['Yearly price', c.annual_value > 0 ? `${money(c.annual_value)} + ${c.gst_pct}% GST` : null], ['Billed', nameOf(BILLING, c.billing_frequency)], ['Breakdown visit', c.response_time_hours ? `within ${c.response_time_hours} hours` : null], ['Phone', c.contact && <a href={`tel:${c.contact}`} className="inline-flex items-center gap-1 text-emerald-700 underline"><Phone className="h-3.5 w-3.5" />{c.contact}</a>], ['Address', [c.site_address, c.district].filter(Boolean).join(', ')], ['Running since', c.commissioning_date ? fmtDate(c.commissioning_date) : null], ['Cancelled because', c.status === 'cancelled' ? c.churn_reason || 'No reason given' : null]]} /></section>
            {c.inclusions?.length > 0 && <section><p className="text-sm font-semibold text-slate-900">Included</p><ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-slate-700">{c.inclusions.map((x) => <li key={x}>{x}</li>)}</ul></section>}
            <section><label className="text-sm font-semibold text-slate-900" htmlFor="amc-note">Notes</label><textarea id="amc-note" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} disabled={!manager} placeholder="Gate code, best time to visit, who to call" className={box('mt-1.5 h-auto py-2 disabled:bg-slate-50')} data-testid="amc-sheet-notes" />{manager && notes !== (c.notes || '') && <Button className="mt-2 h-10" onClick={() => act(() => amcAPI.update(c.id, { notes }), 'Notes saved', 'Could not save')} data-testid="amc-sheet-notes-save">Save notes</Button>}</section>
            {manager && c.status !== 'cancelled' && <button type="button" onClick={cancel} className="text-sm text-slate-500 underline hover:text-rose-700" data-testid="amc-sheet-cancel">Cancel this contract</button>}
            {admin && c.status === 'cancelled' && <button type="button" onClick={remove} className="text-sm text-slate-500 underline hover:text-rose-700" data-testid="amc-delete-btn">Delete this contract for good</button>}
          </div>}
          {c && manager && c.status !== 'cancelled' && <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"><Button variant="outline" className="h-11" onClick={() => setDlg('edit')} data-testid="amc-sheet-edit"><Pencil className="mr-1.5 h-4 w-4" />Edit</Button>{c.can_renew && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setDlg('renew')} data-testid="amc-sheet-renew"><RefreshCw className="mr-1.5 h-4 w-4" />Renew</Button>}</div>}
        </SheetContent>
      </Sheet>
      {c && <>
        <ReceiveDialog own open={dlg === 'pay'} preset={dlg === 'pay' ? { type: 'amc', id: c.id, customer: c.customer_name, ref: c.contract_number, balance: c.outstanding > 0 ? c.outstanding : c.balance } : null} onClose={() => setDlg('')} onDone={changed} />
        <PlanVisitDialog contract={dlg === 'visit' ? c : null} visit={visit} onClose={() => setDlg('')} onDone={changed} />
        <VisitDoneDialog visit={done} onClose={() => setDone(null)} onDone={changed} />
        <RenewDialog contract={dlg === 'renew' ? c : null} onClose={() => setDlg('')} onDone={(x) => { onChanged?.(); if (x?.id) onOpen(x.id); }} />
        <ContractForm open={dlg === 'edit'} contract={c} onClose={() => setDlg('')} onDone={changed} />
      </>}
    </>
  );
}
