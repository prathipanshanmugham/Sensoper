/* One online order: entering it, looking at it, and bringing in a platform's order file. */
import { useEffect, useState } from 'react';
import { Upload, X } from 'lucide-react';
import { toast } from 'sonner';
import { ecommerceAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Field, box, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { FormDialog, FormSheet } from '../kit/FormDialog';
import { askReason, confirmAction } from '../kit/confirm';
import { AmountInput, money, num } from '../accounts/bits';
import ItemPicker, { qty } from '../stock/ItemPicker';
import { Facts } from '../project/bits';

export const STATE = { placed: ['New', 'amber'], shipped: ['Sent', 'blue'], delivered: ['Delivered', 'green'], returned: ['Returned', 'red'], cancelled: ['Cancelled', 'slate'], refunded: ['Refunded', 'red'] };
export const DEAD = ['returned', 'cancelled', 'refunded'];
const NEXT = { placed: ['shipped', 'Mark as sent'], shipped: ['delivered', 'Mark as delivered'] };
let seq = 0;

export function OrderForm({ open, platforms, products, items, onClose, onDone }) {
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setF({ platform_id: platforms.length === 1 ? platforms[0].id : '', number: '', date: todayISO(), customer: '', shipping: '', paid: false, lines: [] }); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!open || !f) return null;
  const set = (k) => (e) => { const v = e?.target ? (e.target.type === 'checkbox' ? e.target.checked : e.target.value) : e; setF((x) => ({ ...x, [k]: v })); };
  const listed = (id) => products.find((p) => p.inventory_item_id === id)?.listings?.[f.platform_id];
  const add = (i) => setF((x) => ({ ...x, lines: [...x.lines, { key: ++seq, id: i.id, name: i.name, stock: i.quantity, qty: '1', price: String(listed(i.id)?.listed_price ?? (i.sell_price > 0 ? Math.round(i.sell_price * (1 + (i.gst_percentage || 0) / 100) * 100) / 100 : '')) }] }));
  const setLine = (key, v) => setF((x) => ({ ...x, lines: x.lines.map((l) => (l.key === key ? { ...l, ...v } : l)) }));
  const total = f.lines.reduce((t, l) => t + (num(l.qty) || 0) * (num(l.price) || 0), 0);
  const save = async () => {
    const wrong = !f.platform_id ? 'Choose the platform' : !f.number.trim() ? 'Enter the platform’s order number' : !f.lines.length ? 'Add what was ordered' : f.lines.some((l) => !(num(l.qty) > 0) || !(num(l.price) >= 0)) ? 'Every item needs a number and a price' : '';
    if (wrong) { toast.error(wrong); return; }
    setBusy(true);
    try { const r = await ecommerceAPI.orders.create({ platform_id: f.platform_id, platform_order_id: f.number.trim(), order_date: f.date, customer_name_masked: f.customer.trim(), shipping_cost: num(f.shipping) || 0, payment_status: f.paid ? 'settled' : 'pending', lines: f.lines.map((l) => ({ inventory_item_id: l.id, quantity: num(l.qty), sold_price: num(l.price) })) }); toast.success('Saved. The stock is taken out.'); onDone(r.data.id); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not save the order')); } finally { setBusy(false); }
  };
  return (
    <FormSheet open onClose={onClose} title="New online order" busy={busy} onSave={save} testid="order">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Platform *"><select value={f.platform_id} onChange={set('platform_id')} className={inputCls} data-testid="order-platform-select"><option value="">Choose</option>{platforms.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
        <Field label="Order date"><input type="date" max={todayISO()} value={f.date} onChange={set('date')} className={inputCls} data-testid="order-date-input" /></Field>
        <Field label="Their order number *"><input value={f.number} onChange={set('number')} className={inputCls} data-testid="order-id-input" /></Field><Field label="Customer"><input value={f.customer} onChange={set('customer')} className={inputCls} /></Field>
      </div>
      <section><p className="mb-2 text-sm font-semibold text-slate-900">What was ordered</p><ItemPicker items={items} onPick={add} exclude={f.lines.map((l) => l.id)} testid="order-item-picker" />
        {f.lines.length > 0 && <ul className="mt-2 divide-y divide-slate-100 rounded-lg border border-slate-200">{f.lines.map((l, n) => <li key={l.key} className="space-y-2 p-3"><div className="flex items-start justify-between gap-2"><span className="text-sm text-slate-900">{l.name}<span className="block text-xs text-slate-500">{qty(l.stock)} in stock</span></span><button type="button" aria-label={`Take out ${l.name}`} onClick={() => setF((x) => ({ ...x, lines: x.lines.filter((y) => y.key !== l.key) }))} className="-mr-2 -mt-1 flex h-10 w-10 items-center justify-center text-slate-400"><X className="h-4 w-4" /></button></div><div className="grid grid-cols-2 gap-2"><Field label="How many"><input type="number" min="0" step="any" inputMode="decimal" value={l.qty} onChange={(e) => setLine(l.key, { qty: e.target.value })} className={inputCls} data-testid={`order-qty-${n}`} /></Field><Field label="Price of one, with GST"><AmountInput value={l.price} onChange={(v) => setLine(l.key, { price: v })} testid={`order-price-${n}`} /></Field></div></li>)}</ul>}</section>
      <Field label="Shipping we pay"><AmountInput value={f.shipping} onChange={set('shipping')} testid="order-shipping-input" /></Field>
      <label className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={f.paid} onChange={set('paid')} data-testid="order-paid" />The platform has paid us for it already</label>
      {total > 0 && <p className="text-sm text-slate-700">The customer paid {money(total)}. The platform’s fee is taken off when it is saved.</p>}
    </FormSheet>
  );
}

function Paid({ order, onClose, onDone }) {
  const [f, setF] = useState({ amount: '', date: '', ref: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (order) setF({ amount: String(order.net_payout ?? ''), date: todayISO(), ref: '' }); }, [order]);
  const save = async () => { if (!Number.isFinite(num(f.amount))) { toast.error('Enter the amount that came'); return; } setBusy(true); try { await ecommerceAPI.orders.update(order.id, { payment_status: 'settled', net_payout: num(f.amount), settlement_date: f.date, settlement_reference: f.ref.trim() || null }); toast.success('Saved. It counts as money in the bank.'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  return <FormDialog open={!!order} onClose={onClose} title="The platform paid" text={order?.platform_order_id} busy={busy} onSave={save} testid="payout"><div className="grid grid-cols-2 gap-3"><Field label="Amount that came"><AmountInput value={f.amount} onChange={(v) => setF({ ...f, amount: v })} testid="payout-amount" /></Field><Field label="On"><input type="date" max={todayISO()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} className={inputCls} /></Field></div><Field label="Reference"><input value={f.ref} onChange={(e) => setF({ ...f, ref: e.target.value })} placeholder="Settlement number" className={inputCls} /></Field></FormDialog>;
}

export function OrderSheet({ order, canEdit, canDelete, onClose, onChanged }) {
  const [pay, setPay] = useState(false);
  if (!order) return null;
  const save = async (body, ok) => { try { await ecommerceAPI.orders.update(order.id, body); toast.success(ok); onChanged(); } catch (e) { toast.error(errText(e, 'Could not save')); } };
  const back = async (status) => { const why = await askReason({ title: status === 'returned' ? 'Did it come back?' : 'Cancel this order?', message: 'The items go back into stock.', label: 'Why?', confirmLabel: status === 'returned' ? 'It came back' : 'Cancel the order', cancelLabel: 'Close' }); if (why !== null) save({ order_status: status, return_reason: why }, 'Saved. The stock is back.'); };
  const remove = async () => { if (!await confirmAction({ title: 'Delete this order?', message: 'Only for one entered by mistake. The stock comes back.', confirmLabel: 'Delete', tone: 'danger' })) return; try { await ecommerceAPI.orders.remove(order.id); toast.success('Deleted'); onChanged(); onClose(); } catch (e) { toast.error(errText(e, 'Could not delete it')); } };
  const dead = DEAD.includes(order.order_status), settled = order.payment_status === 'settled', [label, tone] = STATE[order.order_status] || [order.order_status, 'slate'], next = NEXT[order.order_status];
  return (
    <><Sheet open onOpenChange={(o) => !o && onClose()}><SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="order-sheet">
      <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="flex flex-wrap items-center gap-2 pr-6 font-['Outfit']">{order.platform_order_id}<Chip tone={tone}>{label}</Chip></SheetTitle><SheetDescription className="text-xs">{order.platform_name}, {fmtDate(order.order_date)}</SheetDescription></SheetHeader>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
        <ul className="divide-y divide-slate-100 text-sm">{(order.lines || []).map((l, i) => <li key={i} className="flex justify-between gap-3 py-2"><span className="min-w-0 text-slate-900">{l.name || 'Item'}<span className="block text-xs text-slate-500">{qty(l.quantity)} x {money(l.sold_price)}</span></span><span className="tabular-nums text-slate-900">{money(l.quantity * l.sold_price)}</span></li>)}</ul>
        <Facts rows={[['The customer paid', money(order.order_total)], ['Platform’s fee', order.commission_total > 0 && `− ${money(order.commission_total)}`], ['Shipping', order.shipping_cost > 0 && `− ${money(order.shipping_cost)}`], [settled ? 'They paid us' : 'They owe us', dead && !settled ? 'Nothing' : money(order.net_payout)], ['Paid on', settled && fmtDate(order.settlement_date)], ['Reference', order.settlement_reference], ['Customer', order.customer_name_masked], ['Why it came back', order.return_reason], ['Entered by', order.created_by_name]]} />
        {canEdit && !dead && <div className="flex flex-wrap gap-x-5 text-sm font-medium"><button type="button" className="min-h-[44px] text-slate-700 underline" onClick={() => back('returned')} data-testid="order-returned">It came back</button><button type="button" className="min-h-[44px] text-slate-700 underline" onClick={() => back('cancelled')} data-testid="order-cancel">Cancel it</button>{canDelete && <button type="button" className="min-h-[44px] text-rose-700 underline" onClick={remove}>Delete</button>}</div>}
      </div>
      {canEdit && !dead && (next || !settled) && <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">{!settled && <Button variant={next ? 'outline' : 'default'} className={`h-11 ${next ? '' : 'bg-emerald-600 text-white hover:bg-emerald-700'}`} onClick={() => setPay(true)} data-testid="order-paid-btn">They paid us</Button>}{next && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => save({ order_status: next[0] }, 'Saved')} data-testid="order-next">{next[1]}</Button>}</div>}
    </SheetContent></Sheet>
    <Paid order={pay ? order : null} onClose={() => setPay(false)} onDone={onChanged} /></>
  );
}

export function ImportOrders({ open, platforms, onClose, onDone }) {
  const [platform, setPlatform] = useState('');
  const [seen, setSeen] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setPlatform(platforms.length === 1 ? platforms[0].id : ''); setSeen(null); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const read = async (e) => { const file = e.target.files?.[0]; e.target.value = ''; if (!file) return; setBusy(true); try { setSeen((await ecommerceAPI.orders.importPreview(platform, file)).data); } catch (err) { toast.error(errText(err, 'Could not read that file')); } finally { setBusy(false); } };
  const save = async () => {
    if (!seen?.matched_count) { toast.error('Nothing to bring in yet'); return; }
    setBusy(true);
    try {
      const r = (await ecommerceAPI.orders.importCommit({ platform_id: platform, rows: seen.rows.filter((x) => x.matched).map((x) => ({ platform_order_id: x.platform_order_id, order_date: x.order_date, customer_name_masked: x.customer_name_masked, inventory_item_id: x.inventory_item_id, quantity: x.quantity, sold_price: x.sold_price, shipping_cost: x.shipping_cost })) })).data;
      onDone();
      if (r.failed?.length) { toast.error(`${r.created} came in. ${r.failed.length} did not: ${r.failed.slice(0, 2).map((x) => `${x.platform_order_id}: ${x.reason}`).join('. ')}`, { duration: 12000 }); } else { toast.success(`${r.created} ${r.created === 1 ? 'order' : 'orders'} came in`); }
      onClose();
    } catch (e) { toast.error(errText(e, 'Could not bring them in')); } finally { setBusy(false); }
  };
  const bad = seen?.rows.filter((x) => !x.matched) || [];
  return (
    <FormDialog open={open} onClose={onClose} title="Bring in orders from a file" text="The order report you download from Amazon, Flipkart or Meesho." save={seen?.order_count ? `Bring in ${seen.order_count}` : 'Bring in'} busy={busy} onSave={save} testid="import-orders">
      <Field label="Platform *"><select value={platform} onChange={(e) => { setPlatform(e.target.value); setSeen(null); }} className={inputCls} data-testid="import-platform-select"><option value="">Choose</option>{platforms.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      <label className={box(`h-auto min-h-[52px] items-center justify-center gap-2 border-dashed py-3 text-center font-medium ${platform ? 'flex cursor-pointer text-emerald-700' : 'flex text-slate-400'}`)}><Upload className="h-4 w-4" />{seen ? 'Choose another file' : 'Choose the file'}<input type="file" accept=".csv,.txt,.tsv" className="hidden" disabled={!platform || busy} onChange={read} data-testid="import-file-input" /></label>
      {seen && <p className="text-sm text-slate-900" data-testid="import-preview-summary">{seen.order_count} new {seen.order_count === 1 ? 'order' : 'orders'} can come in.{bad.length ? ` ${bad.length} ${bad.length === 1 ? 'line stays' : 'lines stay'} out:` : ''}</p>}
      {bad.length > 0 && <ul className="max-h-52 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 text-sm">{bad.map((x, i) => <li key={i} className="flex justify-between gap-3 px-3 py-2"><span className="min-w-0 truncate text-slate-900">{x.platform_order_id || 'No number'}<span className="block truncate text-xs text-slate-500">{x.sku}</span></span><span className="shrink-0 text-xs text-amber-900">{x.problem}</span></li>)}</ul>}
    </FormDialog>
  );
}
