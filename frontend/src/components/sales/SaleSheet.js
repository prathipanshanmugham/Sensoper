/* One direct sale: what was sold, what was paid, and what can be done with it. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { FileDown, Loader2, Pencil, Trash2, Undo2, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { accountsAPI, companyAPI, salesAPI, termsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Field, Loading, errText, fmtDate, inputCls, box } from '../kit/PageBits';
import { askReason, confirmAction } from '../kit/confirm';
import { channelLabel } from '../../lib/channels';
import { AmountInput, Group, PayMode, modeLabel, money, num } from '../accounts/bits';
import { ReceiveDialog } from '../accounts/MoneyDialogs';
import SerialsCard from '../serials/SerialsCard';
import { qty } from '../stock/ItemPicker';
import HardDeleteButton from '../HardDeleteButton';

const D = { day: 'numeric', month: 'short', year: 'numeric' };
/** An order confirmed in Odoo: how its invoice stands there (`odoo_bill`: null = looked, and there is none). */
function odooBill(s) {
  const b = s.odoo_bill;
  if (b === undefined) return ['From Odoo', 'violet'];
  if (!b) return ['No invoice in Odoo', 'amber'];
  return b.left >= 1 ? [`${money(Math.round(b.left))} due in Odoo`, 'amber'] : ['Paid in Odoo', 'green'];
}
export function saleState(s) {
  if (s.source === 'odoo') return odooBill(s);
  if (s.status === 'cancelled') return ['Cancelled', 'slate'];
  if (s.status === 'returned') return ['Returned', 'slate'];
  if ((s.balance_due || 0) >= 1) return [(s.amount_paid || 0) > 0 ? `${money(Math.round(s.balance_due))} due` : 'Not paid', (s.amount_paid || 0) > 0 ? 'amber' : 'red'];
  return ['Paid', 'green'];
}

/** Goods brought back: all of them, or some; and what was given back to the customer. */
function ReturnDialog({ sale, open, onClose, onDone }) {
  const [back, setBack] = useState({});
  const [reason, setReason] = useState('');
  const [refund, setRefund] = useState('');
  const [mode, setMode] = useState('cash');
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setBack(Object.fromEntries(sale.lines.map((l, i) => [i, String(l.quantity)]))); setReason(''); setRefund(''); setMode('cash'); } }, [open, sale]);
  const lines = sale.lines.map((l, i) => ({ line_index: i, quantity: num(back[i]) || 0 })).filter((x) => x.quantity > 0);
  const whole = sale.lines.every((l, i) => (num(back[i]) || 0) >= l.quantity);
  const kept = sale.lines.reduce((s, l, i) => s + (l.line_total || 0) * (1 - Math.min(num(back[i]) || 0, l.quantity) / l.quantity), 0);
  const suggested = Math.max(Math.round(((sale.amount_paid || 0) - (whole ? 0 : kept)) * 100) / 100, 0);
  const save = async () => {
    if (!lines.length) { toast.error('Say how many came back'); return; }
    const over = sale.lines.find((l, i) => (num(back[i]) || 0) > l.quantity);
    if (over) { toast.error(`Only ${qty(over.quantity)} of ${over.name} were sold`); return; }
    if (!reason.trim()) { toast.error('Say why the goods came back'); return; }
    setBusy(true);
    try {
      const r = await salesAPI.return(sale.id, { reason: reason.trim(), ...(whole ? {} : { lines }), refund_amount: refund === '' ? undefined : num(refund), refund_mode: mode });
      toast.success(`${r.data.message}${r.data.refund > 0 ? `. ${money(r.data.refund)} given back` : ''}`); onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not record the return')); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92dvh] max-w-md overflow-y-auto" data-testid="return-form">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">What came back?</DialogTitle><DialogDescription className="text-xs">It goes back into stock and comes off the bill.</DialogDescription></DialogHeader>
        <ul className="divide-y divide-slate-100">{sale.lines.map((l, i) => <li key={i} className="flex items-center gap-3 py-2"><span className="min-w-0 flex-1 text-sm">{l.name}<span className="block text-xs text-slate-500">{qty(l.quantity)} sold</span></span><input type="number" min="0" max={l.quantity} step="any" inputMode="decimal" value={back[i] ?? ''} onChange={(e) => setBack((b) => ({ ...b, [i]: e.target.value }))} aria-label={`${l.name} returned`} className={box('h-10 w-20 text-right')} data-testid={`return-qty-${i}`} /></li>)}</ul>
        <Field label="Why? *"><input value={reason} onChange={(e) => setReason(e.target.value)} className={inputCls} data-testid="return-reason" /></Field>
        {sale.amount_paid > 0 && <>
          <Field label="Given back to the customer" hint={`Blank = ${money(suggested)}, what was paid beyond the new bill. 0 = nothing given back.`}><AmountInput value={refund} onChange={setRefund} placeholder={String(suggested)} testid="return-refund" /></Field>
          {(refund === '' ? suggested : num(refund)) > 0 && <Group label="How?"><PayMode value={mode} onChange={setMode} testid="return-mode" label="How was it given back" /></Group>}
        </>}
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Go back</Button><Button onClick={save} disabled={busy} className="h-11" data-testid="return-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Record the return</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function SaleSheet({ id, onClose, onEdit, onChanged }) {
  const { can, isAdmin, isManager } = useAuth();
  const [s, setS] = useState(null);
  const [pay, setPay] = useState(null);
  const [ret, setRet] = useState(false);
  const [printing, setPrinting] = useState(false);
  const load = useCallback(() => (id ? salesAPI.get(id).then((r) => setS(r.data)).catch((e) => { toast.error(errText(e, 'That sale was not found')); onClose(); }) : setS(null)), [id, onClose]);
  useEffect(() => { setS(null); load(); }, [load]);
  if (!id) return null;
  const changed = () => { load(); onChanged(); };
  const odoo = s?.source === 'odoo';
  const live = s && !odoo && !['returned', 'cancelled'].includes(s.status);
  const [label, tone] = s ? saleState(s) : ['', 'slate'];
  const cost = s && can('module_pricelist') ? (s.lines || []).reduce((t, l) => ({ profit: t.profit + (l.cost_known === false || !(l.cost_price > 0) ? 0 : l.margin_amount || 0), unknown: t.unknown + (l.cost_known === false || !(l.cost_price > 0) ? 1 : 0) }), { profit: 0, unknown: 0 }) : null;
  const print = async () => {
    setPrinting(true);
    try {
      const [inv, co, terms] = await Promise.all([salesAPI.invoice(s.id), companyAPI.getActive(s.location_id).catch(() => ({ data: null })), termsAPI.getActive('en', 'invoice').catch(() => ({ data: null }))]);
      const { generateGstInvoicePDF } = await import('../../utils/gstInvoicePDF');
      await generateGstInvoicePDF(inv.data.invoice, co.data, 'list', terms.data);
    } catch (e) { toast.error(errText(e, 'Could not make the bill')); } finally { setPrinting(false); }
  };
  const cancel = async () => {
    if (!(await confirmAction({ title: `Cancel ${s.invoice_number}?`, message: 'For a sale entered by mistake. Everything on it goes back into stock and nothing is owed. If the customer brought goods back, use Return.', confirmLabel: 'Cancel the sale', cancelLabel: 'Keep it', tone: 'danger' }))) return;
    try { const r = await salesAPI.remove(s.id); toast.success(r.data.message); changed(); } catch (e) { toast.error(errText(e, 'Could not cancel it')); }
  };
  const voidPay = async (p, i) => {
    const reason = await askReason({ title: `Remove the ${money(p.amount)} payment?`, message: 'It stays on record, crossed out, and is due again.', confirmLabel: 'Remove' });
    if (!reason) return;
    try { toast.success((await accountsAPI.voidReceipt({ kind: 'sale', id: s.id, item: i, reason })).data.message); changed(); } catch (e) { toast.error(errText(e)); }
  };
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg" data-testid="sale-sheet">
        {!s ? <><SheetHeader><SheetTitle className="sr-only">Sale</SheetTitle><SheetDescription className="sr-only">Loading</SheetDescription></SheetHeader><Loading /></> : <>
          <SheetHeader className="text-left"><SheetTitle className="flex flex-wrap items-center gap-2 pr-6 font-['Outfit']">{s.customer?.name}<Chip tone={tone}>{label}</Chip></SheetTitle><SheetDescription className="text-xs">{s.invoice_number}, {fmtDate(s.sale_date, D)}{s.customer?.phone ? `, ${s.customer.phone}` : ''}{s.sold_by_name ? `, sold by ${s.sold_by_name}` : ''}</SheetDescription></SheetHeader>
          <div className="mt-4 space-y-5">
            <ul className="divide-y divide-slate-100 text-sm">
              {(s.lines || []).map((l, i) => <li key={i} className="flex items-start gap-3 py-2"><div className="min-w-0 flex-1"><p className="text-slate-900">{l.name}</p><p className="text-xs text-slate-500">{qty(l.quantity)} × {money(l.unit_price)}{l.discount_pct > 0 ? `, less ${l.discount_pct}%` : ''}, {l.gst_percentage}% GST</p></div><span className="tabular-nums">{money(l.line_total)}</span></li>)}
              <li className="space-y-1 py-2.5">
                <p className="flex justify-between text-slate-600"><span>Before GST</span><span className="tabular-nums">{money(s.taxable_value)}</span></p>
                <p className="flex justify-between text-slate-600"><span>GST</span><span className="tabular-nums">{money(s.gst_total)}</span></p>
                {Math.abs(s.round_off || 0) >= 0.01 && <p className="flex justify-between text-slate-600"><span>Round off</span><span className="tabular-nums">{money(s.round_off)}</span></p>}
                <p className="flex justify-between text-base font-semibold"><span>Total</span><span className="tabular-nums">{money(s.grand_total)}</span></p>
                {cost && !['cancelled', 'returned'].includes(s.status) && <p className="flex justify-between text-xs text-slate-500"><span>Profit</span><span>{cost.unknown === s.lines.length ? 'Cost not known' : `${money(Math.round(cost.profit))}${cost.unknown ? `, ${cost.unknown} ${cost.unknown === 1 ? 'item has' : 'items have'} no cost` : ''}`}</span></p>}
              </li>
            </ul>
            <div className="flex flex-wrap gap-2">
              {live && s.balance_due >= 1 && can('module_direct_sales', 'create') && <Button onClick={() => setPay({ type: 'sale', id: s.id, customer: s.customer?.name, ref: s.invoice_number, balance: s.balance_due })} className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" data-testid="sale-pay">Record payment</Button>}
              {!odoo && s.status !== 'cancelled' && <Button variant="outline" className="h-10" disabled={printing} onClick={print} data-testid="sale-print">{printing ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <FileDown className="mr-1.5 h-4 w-4" />}GST bill (PDF)</Button>}
              {live && can('module_direct_sales', 'edit') && <Button variant="outline" className="h-10" onClick={() => onEdit(s)} data-testid="sale-edit"><Pencil className="mr-1.5 h-4 w-4" />Change</Button>}
              {live && (isAdmin || isManager) && <Button variant="outline" className="h-10" onClick={() => setRet(true)} data-testid="sale-return"><Undo2 className="mr-1.5 h-4 w-4" />Return</Button>}
              {live && <Button variant="ghost" className="h-10 text-rose-700" onClick={cancel} data-testid="sale-cancel"><XCircle className="mr-1.5 h-4 w-4" />Cancel sale</Button>}
              {!odoo && (isAdmin || isManager) && <HardDeleteButton type="sale" id={s.id} label="Delete for good" onDeleted={() => { onChanged(); onClose(); }} testid={`hard-delete-sale-${s.id}`} />}
            </div>
            {live && <SerialsCard place="sale" id={s.id} bare />}
            {odoo ? <p className="text-sm text-slate-600">This order was confirmed in Odoo. Its stock and payments are handled there.{s.odoo_bill ? ` Invoice ${s.odoo_bill.numbers.join(', ')}: ${money(s.odoo_bill.total)}, ${s.odoo_bill.left >= 1 ? `${money(s.odoo_bill.left)} still to be paid` : 'paid in full'}.` : s.odoo_bill === null ? ' No invoice was made for it there yet.' : ''}</p> : (
              <div>
                <p className="mb-1 text-sm font-semibold">Payments</p>
                {!(s.payments || []).length && !(s.refunds || []).length ? <p className="text-sm text-slate-500">None yet.</p> : <ul className="divide-y divide-slate-100 text-sm">
                  {(s.payments || []).map((p, i) => <li key={p.id || i} className={`flex items-center gap-3 py-2 ${p.voided ? 'text-slate-400' : ''}`}><div className="min-w-0 flex-1"><p className={p.voided ? 'line-through' : ''}>{money(p.amount)}, {modeLabel(p.mode)}</p><p className="text-xs text-slate-500">{fmtDate(p.paid_on || p.date || s.sale_date, D)}{p.reference ? `, ref. ${p.reference}` : ''}{p.voided ? `, removed: ${p.void_reason}` : ''}</p></div>{live && !p.voided && can('module_credits', 'delete') && <Button variant="ghost" size="icon" className="h-9 w-9 text-slate-400" aria-label="Remove payment" onClick={() => voidPay(p, i)}><Trash2 className="h-4 w-4" /></Button>}</li>)}
                  {(s.refunds || []).map((r) => <li key={r.id} className="flex items-center gap-3 py-2"><div className="min-w-0 flex-1"><p>−{money(r.amount)}, {modeLabel(r.mode)}</p><p className="text-xs text-slate-500">{fmtDate(r.paid_on, D)}, given back: {r.reason}</p></div></li>)}
                </ul>}
                {live && s.balance_due >= 1 && <p className="mt-1 text-sm text-slate-600">{money(s.balance_due)} still due.</p>}
              </div>
            )}
            {(s.returns || []).length > 0 && <div><p className="mb-1 text-sm font-semibold">Returned</p><ul className="space-y-1 text-sm text-slate-700">{s.returns.map((r, i) => <li key={i}>{fmtDate(r.at, D)}: {r.lines.map((l) => `${qty(l.quantity)} ${l.name}`).join(', ')}. {r.reason}</li>)}</ul></div>}
            {(s.lead_source || s.notes || s.material_quote_number) && <p className="text-xs text-slate-500">{[s.lead_source && `Came from ${channelLabel(s.lead_source)}`, s.material_quote_number && `quotation ${s.material_quote_number}`, s.notes].filter(Boolean).join('. ')}{s.linked_project_id && <> <Link className="underline" to={`/dashboard/projects/${s.linked_project_id}`}>Open its project</Link></>}</p>}
          </div>
          <ReturnDialog sale={s} open={ret} onClose={() => setRet(false)} onDone={changed} />
          <ReceiveDialog own open={!!pay} preset={pay} onClose={() => setPay(null)} onDone={changed} />
        </>}
      </SheetContent>
    </Sheet>
  );
}
