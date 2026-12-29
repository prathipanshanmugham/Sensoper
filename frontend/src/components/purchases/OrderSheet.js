/* One purchase order: what was ordered, how far it is, and what can be done next. */
import { useState } from 'react';
import { CheckCircle2, Link2, Loader2, PackageCheck, Pencil, Trash2, Undo2, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { purchaseOrdersAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, box, errText, fmtDate } from '../kit/PageBits';
import { askReason, confirmAction } from '../kit/confirm';
import { money, num } from '../accounts/bits';
import { qty } from '../stock/ItemPicker';
import HardDeleteButton from '../HardDeleteButton';
import SerialsCard from '../serials/SerialsCard';
import { StepChip, TO_RECEIVE, unitPrice } from './bits';

const D = { day: 'numeric', month: 'short', year: 'numeric' };

/** The receipt said the wrong number: only the difference goes into (or out of) stock. */
function CorrectReceipt({ po, open, onClose, onDone }) {
  const [now, setNow] = useState({});
  const [busy, setBusy] = useState(false);
  const rows = po.received_items || [];
  const value = (r) => now[r.inventory_item_id] ?? String(r.qty_received);
  const save = async () => {
    const bad = rows.find((r) => !(num(value(r)) >= 0));
    if (bad) { toast.error(`${bad.name}: enter how many came in`); return; }
    setBusy(true);
    try { await purchaseOrdersAPI.editInbound(po.id, { lines: rows.map((r) => ({ inventory_item_id: r.inventory_item_id, qty_received: num(value(r)) })) }); toast.success('Corrected. Stock is adjusted.'); setNow({}); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not correct it')); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="edit-inbound-dialog">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">How many really came in?</DialogTitle><DialogDescription className="text-xs">Only the difference is added to or taken from stock.</DialogDescription></DialogHeader>
        <ul className="divide-y divide-slate-100">{rows.map((r) => <li key={r.inventory_item_id} className="flex items-center gap-3 py-2"><span className="min-w-0 flex-1 text-sm">{r.name}</span><input type="number" min="0" step="any" inputMode="decimal" value={value(r)} onChange={(e) => setNow((x) => ({ ...x, [r.inventory_item_id]: e.target.value }))} aria-label={`${r.name} received`} className={box('w-24 text-right')} data-testid={`edit-inbound-qty-${r.inventory_item_id}`} /></li>)}</ul>
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Go back</Button><Button className="h-11" disabled={busy} onClick={save} data-testid="save-inbound-edit-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function OrderSheet({ po, orders, onClose, onCorrect, onReceive, onChanged, onRequest }) {
  const { can, isAdmin, isManager } = useAuth();
  const [busy, setBusy] = useState(false);
  const [count, setCount] = useState(false);
  const [pairing, setPairing] = useState(false);
  if (!po) return null;
  const odoo = po.source === 'odoo';
  const act = async (fn, done) => { setBusy(true); try { const r = await fn(); toast.success(r?.data?.message || done); await onChanged(); return true; } catch (e) { toast.error(errText(e)); return false; } finally { setBusy(false); } };
  const why = async (opts, fn, done) => { const reason = await askReason(opts); if (reason) act(() => fn(po.id, reason), done); };
  const undo = async () => { if (await confirmAction({ title: 'Take this receipt back?', message: `${(po.received_items || []).map((r) => `${qty(r.qty_received)} ${r.name}`).join(', ')} will come out of stock, and the order waits for its goods again.`, confirmLabel: 'Take it back', tone: 'danger' })) act(() => purchaseOrdersAPI.reverseInbound(po.id), 'Taken back out of stock'); };
  const remove = async () => { if (await confirmAction({ title: `Delete ${po.po_number}?`, message: 'It hasn’t been approved, so nothing else changes.', confirmLabel: 'Delete', tone: 'danger' }) && await act(() => purchaseOrdersAPI.remove(po.id), 'Deleted')) onClose(); };
  const twin = po.same_as && (orders || []).find((o) => o.id === po.same_as.id);
  const pair = (same, other) => act(() => (odoo ? purchaseOrdersAPI.sameAs(other, po.id, same) : purchaseOrdersAPI.sameAs(po.id, other, same))).then(() => setPairing(false));
  const free = (orders || []).filter((o) => (o.source === 'odoo') !== odoo && !o.same_as && !['rejected', 'cancelled'].includes(o.status)).sort((a, b) => Math.abs(a.total - po.total) - Math.abs(b.total - po.total)).slice(0, 25);
  const step = [
    [po.created_at, `Ordered${po.created_by_name ? ` by ${po.created_by_name}` : ''}`], [po.approved_at, `Approved by ${po.approved_by || 'an admin'}`], [po.rejected_at, `Not approved by ${po.rejected_by_name || 'an admin'}${po.rejection_reason ? `: ${po.rejection_reason}` : ''}`],
    [po.cancelled_at, `Cancelled by ${po.cancelled_by}: ${po.cancel_reason}`], ...(po.receipts || []).map((r) => [r.at, `${r.lines.map((l) => `${qty(l.qty)} ${l.name}`).join(', ')} put in stock by ${r.by}${r.place && r.place !== 'Usual place' ? `, ${r.place}` : ''}`]),
    ...(po.receipts?.length ? [] : [[po.completed_at, `Received${po.completed_by_name ? ` by ${po.completed_by_name}` : ''}`]]), [po.reversed_at, `Receipt taken back by ${po.reversed_by}`], [po.closed_short && po.completed_at, `Closed: the rest isn’t coming${po.close_reason ? ` (${po.close_reason})` : ''}`],
    ...(po.edit_history || []).map((e) => [e.edited_at, `Corrected by ${e.edited_by}${e.reason ? `: ${e.reason}` : ''}`]),
  ].filter(([at]) => at).sort((a, b) => String(a[0]).localeCompare(String(b[0])));
  const noRate = !odoo && !po.same_as && (po.items || []).some((l) => l.gst_pct == null && num(l.unit_price) > 0);
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg" data-testid="po-sheet">
        <SheetHeader className="text-left"><SheetTitle className="flex flex-wrap items-center gap-2 pr-6 font-['Outfit']">{po.supplier_name}<StepChip po={po} /></SheetTitle><SheetDescription className="text-xs">{po.po_number}, {fmtDate(po.day, D)}{po.expected_delivery && TO_RECEIVE.includes(po.status) ? `, expected ${fmtDate(po.expected_delivery, D)}` : ''}{po.bill_number ? `, bill ${po.bill_number}` : ''}{odoo ? ', from Odoo' : ''}</SheetDescription></SheetHeader>
        <div className="mt-4 space-y-5">
          <ul className="divide-y divide-slate-100 text-sm">
            {(po.items || []).map((l, i) => { const u = unitPrice(l); const got = num(l.received_qty ?? l.qty_received) || 0; return (
              <li key={i} className="flex items-start gap-3 py-2"><div className="min-w-0 flex-1"><p className="text-slate-900">{l.name}</p><p className="text-xs text-slate-500">{qty(l.qty)} × {money(Math.round(u.net * 100) / 100)}{l.gst_pct != null ? ` + ${l.gst_pct}% GST` : odoo ? '' : ', no GST rate'}{po.status !== 'completed' && got > 0 ? `, ${qty(got)} here` : ''}</p></div><span className="shrink-0 tabular-nums">{money(Math.round(u.net * num(l.qty) * 100) / 100)}</span></li>); })}
            <li className="space-y-1 py-2.5"><p className="flex justify-between text-slate-600"><span>Before GST</span><span className="tabular-nums">{money(po.net)}</span></p><p className="flex justify-between text-slate-600"><span>GST</span><span className="tabular-nums">{noRate && !po.gst ? 'Not entered' : money(po.gst)}</span></p><p className="flex justify-between text-base font-semibold"><span>Total</span><span className="tabular-nums">{money(po.total)}</span></p></li>
          </ul>
          {noRate && !['rejected', 'cancelled'].includes(po.status) && <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">The GST of this bill isn’t entered, so it can’t be claimed in the GST figures.{isAdmin || po.status === 'pending' ? ' Press Correct to add it.' : ' An admin can add it.'}</p>}
          {['part_received', 'completed'].includes(po.status) && !(odoo && po.same_as) && <SerialsCard place="po" id={po.id} bare />}
          {!odoo && <div className="flex flex-wrap gap-2">
            {po.status === 'pending' && can('can_approve_purchase') && <><Button className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={() => act(() => purchaseOrdersAPI.approve(po.id), 'Approved')} data-testid={`approve-${po.id}`}><CheckCircle2 className="mr-1.5 h-4 w-4" />Approve</Button><Button variant="outline" className="h-10" disabled={busy} onClick={() => why({ title: `Don’t approve ${po.po_number}?`, confirmLabel: 'Don’t approve' }, purchaseOrdersAPI.reject, 'Not approved')} data-testid={`reject-${po.id}`}>Don’t approve</Button></>}
            {TO_RECEIVE.includes(po.status) && can('module_purchase_inbound', 'create') && <Button className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => onReceive(po)} data-testid={`receive-${po.id}`}><PackageCheck className="mr-1.5 h-4 w-4" />Goods came in</Button>}
            {(po.status === 'pending' ? can('module_purchase_inbound', 'edit') : isAdmin && !['rejected', 'cancelled'].includes(po.status)) && <Button variant="outline" className="h-10" onClick={() => onCorrect(po)} data-testid={`correct-${po.id}`}><Pencil className="mr-1.5 h-4 w-4" />Correct</Button>}
            {['completed', 'part_received'].includes(po.status) && (po.received_items || []).length > 0 && can('module_purchase_inbound', 'edit') && <><Button variant="outline" className="h-10" onClick={() => setCount(true)} data-testid={`edit-inbound-${po.id}`}>Fix the count</Button><Button variant="outline" className="h-10" disabled={busy} onClick={undo} data-testid={`reverse-inbound-${po.id}`}><Undo2 className="mr-1.5 h-4 w-4" />Take receipt back</Button></>}
            {po.status === 'part_received' && can('module_purchase_inbound', 'edit') && <Button variant="outline" className="h-10" disabled={busy} onClick={() => why({ title: 'The rest isn’t coming?', message: 'What came in stays. The order is worth only that, and stops waiting.', confirmLabel: 'Close the order', tone: 'default' }, purchaseOrdersAPI.close, 'Order closed')} data-testid={`close-${po.id}`}>The rest isn’t coming</Button>}
            {['approved', 'arrived', 'qc_done'].includes(po.status) && !(po.received_items || []).length && can('module_purchase_inbound', 'edit') && <Button variant="ghost" className="h-10 text-rose-700" disabled={busy} onClick={() => why({ title: `Cancel ${po.po_number}?`, message: 'For an order that isn’t coming, or was entered twice.', confirmLabel: 'Cancel the order', cancelLabel: 'Keep it' }, purchaseOrdersAPI.cancel, 'Cancelled')} data-testid={`cancel-${po.id}`}><XCircle className="mr-1.5 h-4 w-4" />Cancel order</Button>}
            {po.status === 'pending' && can('module_purchase_inbound', 'delete') && <Button variant="ghost" className="h-10 text-rose-700" disabled={busy} onClick={remove} data-testid={`delete-po-${po.id}`}><Trash2 className="mr-1.5 h-4 w-4" />Delete</Button>}
            {(isAdmin || isManager) && po.status !== 'pending' && <HardDeleteButton type="purchase_order" id={po.id} onDeleted={() => { onChanged(); onClose(); }} testid={`hard-delete-po-${po.id}`} />}
          </div>}
          {odoo && <p className="text-sm text-slate-600">This order came from Odoo. Approve, receive and pay it there; the next sync brings the change here.{po.odoo_bill ? ` Supplier’s bill ${po.odoo_bill.numbers.join(', ')}: ${money(po.odoo_bill.total)}, ${po.odoo_bill.left >= 1 ? `${money(po.odoo_bill.left)} still to pay` : 'paid in full'}.` : po.odoo_bill === null && ['part_received', 'completed'].includes(po.status) ? ' The goods came in, but the supplier’s bill isn’t entered there.' : ''}</p>}
          {po.same_as ? <div className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700" data-testid="po-same-as"><p><Link2 className="mr-1 inline h-4 w-4 text-slate-400" />The same purchase as {po.same_as.po_number}{twin ? ` (${money(twin.total)}, ${fmtDate(twin.day, D)})` : ''} {odoo ? 'entered here' : 'in Odoo'}, so it is counted once.</p>{can('module_purchase_inbound', 'edit') && <button type="button" className="mt-1 text-slate-600 underline" disabled={busy} onClick={() => pair(false, po.same_as.id)} data-testid="po-not-same">They are two different purchases</button>}</div>
            : free.length > 0 && !['rejected', 'cancelled', 'pending'].includes(po.status) && can('module_purchase_inbound', 'edit') && (pairing ? <label className="block text-sm"><span className="mb-1 block text-xs font-medium text-slate-700">Which order {odoo ? 'here' : 'in Odoo'} is the same purchase?</span><select className={box()} defaultValue="" onChange={(e) => e.target.value && pair(true, e.target.value)} data-testid="po-pair"><option value="">Choose…</option>{free.map((o) => <option key={o.id} value={o.id}>{o.po_number}, {o.supplier_name}, {money(o.total)}, {fmtDate(o.day, D)}</option>)}</select></label>
              : <button type="button" className="text-sm text-slate-600 underline" onClick={() => setPairing(true)}>{odoo ? 'Was this also entered here?' : 'Is this order also in Odoo?'}</button>)}
          {(po.qc?.overall === 'fail' || po.qc?.notes) && <p className="text-sm text-slate-700"><Chip tone={po.qc.overall === 'fail' ? 'amber' : 'slate'}>{po.qc.overall === 'fail' ? 'Something was wrong' : 'Check'}</Chip> {po.qc.notes}</p>}
          {po.transport && Object.values(po.transport).some(Boolean) && <p className="text-sm text-slate-600">{[po.transport.transporter, po.transport.vehicle, po.transport.driver_contact, po.transport.lr_number && `LR ${po.transport.lr_number}`].filter(Boolean).join(', ')}</p>}
          {(po.rfq_number || po.direct_reason || po.notes) && <div className="space-y-1 text-sm text-slate-600">{po.rfq_number && <p>Chosen from the quotes of <button type="button" className="underline" onClick={() => onRequest(po.rfq_id)}>{po.rfq_number}</button></p>}{po.direct_reason && <p>Bought without comparing quotes: {po.direct_reason}</p>}{po.notes && <p>{po.notes}</p>}</div>}
          {step.length > 0 && <div><p className="mb-1 text-sm font-semibold">What happened</p><ul className="space-y-1.5 text-sm text-slate-700">{step.map(([at, text], i) => <li key={i} className="flex gap-3"><span className="w-20 shrink-0 text-xs leading-5 text-slate-500">{fmtDate(at, { day: 'numeric', month: 'short', year: '2-digit' })}</span><span className="min-w-0">{text}</span></li>)}</ul></div>}
        </div>
        <CorrectReceipt po={po} open={count} onClose={() => setCount(false)} onDone={onChanged} />
      </SheetContent>
    </Sheet>
  );
}
