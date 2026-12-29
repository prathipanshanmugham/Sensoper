/* A direct sale, new or changed: items, customer, payment. The totals are worked out like the server does (utils/quoteMath), so
 * what is shown is what is saved. */
import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, FileSpreadsheet, Loader2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { salesAPI } from '../../utils/api';
import { num, priceIt } from '../../utils/quoteMath';
import { gstinProblem, rateProblem } from '../../lib/gst';
import { INDIA_STATES, isInterState } from '../../lib/indiaStates';
import { CHANNELS } from '../../lib/channels';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Field, errText, inputCls, todayISO, box } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import { AmountInput, Choice, Group, PayMode, money } from '../accounts/bits';
import ItemPicker, { qty } from '../stock/ItemPicker';

export const SALE_TYPES = [['counter', 'Counter'], ['b2b', 'Business'], ['online', 'Online'], ['service', 'Service'], ['amc', 'Maintenance']];
const NOBODY = { name: '', phone: '', state: 'Tamil Nadu', gstin: '', address: '' };
const small = box('h-10 px-2 text-right tabular-nums');
const lineOf = (l) => ({ inventory_item_id: l.inventory_item_id, name: l.name, sku_code: l.sku_code, hsn_code: l.hsn_code, category: l.category, unit: l.unit, quantity: l.quantity, unit_price: l.unit_price, gst_percentage: l.gst_percentage ?? 18, discount_pct: l.discount_pct || 0 });

/** `sale` to change one, `quote` for a material quotation being sold, neither for a new sale. */
export default function SaleForm({ open, sale = null, quote = null, items, locations, companyGstin, onClose, onSaved }) {
  const { user, can, isAdmin, isManager } = useAuth();
  const [customer, setCustomer] = useState(NOBODY);
  const [lines, setLines] = useState([]);
  const [off, setOff] = useState('');
  const [paid, setPaid] = useState('');               // full | part | later: always asked, so no bill is marked paid by accident
  const [amount, setAmount] = useState('');
  const [mode, setMode] = useState('cash');
  const [paidOn, setPaidOn] = useState(todayISO());
  const [more, setMore] = useState({ sale_type: 'counter', lead_source: '', location_id: '', notes: '', warranty_months: '' });
  const [showMore, setShowMore] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const byId = useMemo(() => Object.fromEntries((items || []).map((i) => [i.id, i])), [items]);
  const seesCost = can('module_pricelist') || can('module_inventory');

  useEffect(() => {
    if (!open) return;
    const from = sale || quote;
    const c = from?.customer || {};
    setCustomer({ ...NOBODY, ...Object.fromEntries(Object.entries(c).filter(([, v]) => v != null)), state: c.state || 'Tamil Nadu' });
    setLines((from?.lines || []).map(lineOf));
    setOff(String((sale ? sale.header_discount ?? '' : quote?.discount_amount) || ''));
    setPaid(''); setAmount(''); setMode('cash'); setPaidOn(todayISO()); setReason(''); setShowMore(false);
    setMore({ sale_type: sale?.sale_type || (c.gstin ? 'b2b' : 'counter'), lead_source: sale?.lead_source || '', location_id: from?.location_id || user?.default_location_id || '', notes: sale?.notes || '', warranty_months: sale?.warranty_months || '' });
  }, [open, sale, quote, user]);

  const inter = isInterState('Tamil Nadu', companyGstin, customer.state, customer.gstin);
  const t = useMemo(() => priceIt(lines, off, inter), [lines, off, inter]);
  const big = t.taxable >= 50000 || !!(sale || quote)?.customer?.address;          // GST rules: a bill of ₹50,000 or more carries the customer's address
  const upd = (i, k, v) => setLines((ls) => ls.map((l, n) => (n === i ? { ...l, [k]: v } : l)));
  const cust = (k) => (e) => setCustomer((c) => ({ ...c, [k]: e.target.value }));
  const extra = (k) => (v) => setMore((m) => ({ ...m, [k]: v?.target ? v.target.value : v }));
  const add = (i) => setLines((ls) => {
    const n = ls.findIndex((l) => l.inventory_item_id === i.id);
    if (n >= 0) return ls.map((l, k) => (k === n ? { ...l, quantity: num(l.quantity) + 1 } : l));
    return [...ls, lineOf({ ...i, inventory_item_id: i.id, quantity: 1, unit_price: i.sell_price || 0, gst_percentage: i.gst_percentage ?? 18 })];
  });
  // what an edited line already took out of stock is still ours to sell
  const had = useMemo(() => { const m = {}; (sale?.lines || []).forEach((l) => { if (l.inventory_item_id) m[l.inventory_item_id] = (m[l.inventory_item_id] || 0) + num(l.quantity); }); return m; }, [sale]);
  const alreadyPaid = sale ? num(sale.amount_paid) : 0;
  const received = sale ? 0 : paid === 'full' ? t.grand : paid === 'part' ? num(amount) : 0;

  const save = async (override = false) => {
    if (!lines.length) { toast.error('Add at least one item'); return; }
    const bad = lines.find((l) => !(num(l.quantity) > 0) || num(l.unit_price, -1) < 0 || num(l.discount_pct) < 0 || num(l.discount_pct) > 100 || num(l.gst_percentage, -1) < 0);
    if (bad) { toast.error(`Check ${bad.name}: the quantity must be more than 0, and price, discount and GST can’t be negative`); return; }
    const free = lines.find((l) => num(l.unit_price) === 0);
    if (free && !(await confirmAction({ title: `Give ${free.name} for ₹0?`, message: 'It has no price on this bill.', confirmLabel: 'Yes, ₹0' }))) return;
    if (!customer.name.trim()) { toast.error('Enter the customer’s name'); return; }
    if (!sale && !paid) { toast.error('Say whether it was paid'); return; }
    if (!sale && paid !== 'full' && String(customer.phone || '').replace(/\D/g, '').length < 10) { toast.error('Enter a phone number: this customer will owe you money'); return; }
    if (paid === 'part' && !(num(amount) > 0)) { toast.error('Enter how much was paid now'); return; }
    if (received > t.grand + 1) { toast.error(`${money(received)} is more than the bill`); return; }
    setBusy(true);
    const body = { lines: lines.map((l) => ({ ...l, quantity: num(l.quantity), unit_price: num(l.unit_price), gst_percentage: num(l.gst_percentage, 18), discount_pct: num(l.discount_pct) })), customer: { ...customer, phone: customer.phone || '', gstin: customer.gstin || null, is_registered: !!customer.gstin },
      discount_amount: num(off), round_off: t.roundOff, override_negative_stock: override };
    try {
      if (sale) { const r = await salesAPI.edit(sale.id, { ...body, admin_reason: reason }); toast.success(`${sale.invoice_number} is now ${money(r.data.grand_total)}`); onSaved({ id: sale.id }); }
      else {
        const r = await salesAPI.create({ ...body, sale_type: more.sale_type, lead_source: more.lead_source || undefined, location_id: more.location_id || undefined, notes: more.notes || undefined, warranty_months: num(more.warranty_months) || 0,
          payments: received > 0 ? [{ mode, amount: received, paid_on: paidOn }] : [], material_quote_id: quote?.id });
        toast.success(`Bill ${r.data.invoice_number} saved, ${money(r.data.grand_total)}${quote ? `. Quotation ${quote.display_number} is now sold` : ''}`);
        if (quote) window.dispatchEvent(new Event('sensoper:leads-changed'));
        onSaved({ id: r.data.id });
      }
      onClose();
    } catch (e) {
      const why = errText(e, 'Could not save the sale');
      if (/insufficient stock/i.test(why) && !override && (isAdmin || isManager)) {
        setBusy(false);
        if (await confirmAction({ title: 'Not enough in stock. Sell anyway?', message: `${why}. The count goes below zero until the purchase is entered.`, confirmLabel: 'Sell anyway' })) save(true);
        return;
      }
      toast.error(why);
    } finally { setBusy(false); }
  };

  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-2xl" data-testid="sale-form">
        <SheetHeader className="border-b border-slate-100 px-4 py-4 text-left sm:px-6"><SheetTitle className="font-['Outfit']">{sale ? `Change ${sale.invoice_number}` : 'New sale'}</SheetTitle>
          <SheetDescription className={sale ? 'text-xs' : 'sr-only'}>{sale ? 'Stock and the balance due follow the change. If goods came back, use Return instead.' : 'Items, customer and payment'}</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4 sm:px-6">
          {quote && <p className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-sm text-emerald-950" data-testid="qs-from-quote"><FileSpreadsheet className="h-4 w-4 shrink-0" />For quotation {quote.display_number}, {money(quote.grand_total)}. Saving marks it as sold.</p>}
          <div className="space-y-2">
            <ItemPicker items={items} onPick={add} onType={(name) => setLines((ls) => [...ls, lineOf({ name, quantity: 1, unit_price: '', gst_percentage: 18 })])} testid="sale-item" />
            {lines.length > 0 && <div className="hidden grid-cols-[1fr_4.5rem_6.5rem_4rem_4rem_5.5rem_2rem] gap-2 px-1 text-xs text-slate-500 sm:grid"><span>Item</span><span className="text-right">Qty</span><span className="text-right">Price</span><span className="text-right">Disc. %</span><span className="text-right">GST %</span><span className="text-right">Total</span><span /></div>}
            <ul className="divide-y divide-slate-100">
              {lines.map((l, i) => {
                const it = byId[l.inventory_item_id];
                const free = it && !it.is_service ? num(it.quantity) + (had[it.id] || 0) : null;
                const short = free != null && num(l.quantity) > free;
                const net = num(l.unit_price) * (1 - num(l.discount_pct) / 100);
                const taxNote = rateProblem(l.gst_percentage) || (it && it.gst_percentage == null && num(l.gst_percentage) === 18 ? 'The item has no GST rate: check the 18%' : num(l.gst_percentage, -1) === 0 ? 'No GST on it' : '');
                const below = seesCost && it && num(it.unit_price) > 0 && net > 0 && net < num(it.unit_price) - 0.005;
                return (
                  <li key={i} className="grid grid-cols-4 gap-2 py-2.5 sm:grid-cols-[1fr_4.5rem_6.5rem_4rem_4rem_5.5rem_2rem] sm:items-center" data-testid={`sale-line-${i}`}>
                    <div className="col-span-3 min-w-0 self-center sm:col-span-1"><p className="line-clamp-2 text-sm font-medium text-slate-900">{l.name}</p>{(short || below || taxNote) && <p className="mt-0.5 flex flex-wrap gap-1">{taxNote && <Chip tone="amber">{taxNote}</Chip>}{short && <Chip tone="red">{free > 0 ? `Only ${qty(free)} in stock` : 'None in stock'}</Chip>}{below && <Chip tone="amber">Below cost {money(it.unit_price)}</Chip>}</p>}</div>
                    <Button variant="ghost" size="icon" className="h-9 w-9 justify-self-end text-slate-400 sm:order-last" aria-label={`Remove ${l.name}`} onClick={() => setLines((ls) => ls.filter((_, n) => n !== i))}><Trash2 className="h-4 w-4" /></Button>
                    {[['quantity', 'Qty'], ['unit_price', 'Price'], ['discount_pct', 'Disc. %'], ['gst_percentage', 'GST %']].map(([k, label]) => <label key={k}><span className="mb-0.5 block text-[11px] text-slate-500 sm:sr-only">{label}</span><input type="number" step="any" min="0" inputMode="decimal" value={l[k]} onChange={(e) => upd(i, k, e.target.value)} aria-label={`${label} of ${l.name}`} className={small} data-testid={`sale-line-${k}-${i}`} /></label>)}
                    <p className="col-span-4 text-right text-sm font-medium tabular-nums text-slate-900 sm:col-span-1">{money(Math.round((t.rows[i]?.total || 0) * 100) / 100)}</p>
                  </li>
                );
              })}
            </ul>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Customer *"><input value={customer.name} onChange={cust('name')} className={inputCls} data-testid="sale-customer" /></Field>
            <Field label="Phone"><input inputMode="tel" value={customer.phone || ''} onChange={cust('phone')} className={inputCls} data-testid="sale-phone" /></Field>
            <Field label="GSTIN" hint={gstinProblem(customer.gstin) ? <span className="text-amber-800">{gstinProblem(customer.gstin)}</span> : 'Only for a business that claims GST'}><input value={customer.gstin || ''} onChange={(e) => { const v = e.target.value.toUpperCase(); setCustomer((c) => ({ ...c, gstin: v })); setMore((m) => ({ ...m, sale_type: v && m.sale_type === 'counter' ? 'b2b' : m.sale_type })); }} className={inputCls} data-testid="sale-gstin" /></Field>
            <Field label="State"><select value={customer.state || ''} onChange={cust('state')} className={inputCls}>{INDIA_STATES.map((s) => <option key={s}>{s}</option>)}</select></Field>
            {big && <Field label="Address on the bill" hint={(customer.address || '').trim() ? undefined : 'GST rules ask for it on a bill of ₹50,000 or more'} className="col-span-2"><input value={customer.address || ''} onChange={cust('address')} className={inputCls} data-testid="sale-address" /></Field>}
          </div>
          {!(sale && big) && <button type="button" onClick={() => setShowMore((x) => !x)} aria-expanded={showMore} className="flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900"><ChevronDown className={`h-4 w-4 transition-transform ${showMore ? '' : '-rotate-90'}`} />{sale ? 'Address' : big ? 'How they heard of us, warranty, note' : 'Address, how they heard of us, warranty, note'}</button>}
          {showMore && <div className="grid grid-cols-2 gap-3">
            {!big && <Field label="Address on the bill" className="col-span-2"><input value={customer.address || ''} onChange={cust('address')} className={inputCls} data-testid="sale-address" /></Field>}
            {!sale && <>
              <Field label="Kind of sale"><select value={more.sale_type} onChange={extra('sale_type')} className={inputCls} data-testid="sale-type">{SALE_TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
              <Field label="How did they hear of us?"><select value={more.lead_source} onChange={extra('lead_source')} className={inputCls} data-testid="sale-channel"><option value="">Not asked</option>{CHANNELS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
              {locations.length > 1 && <Field label="Branch"><select value={more.location_id} onChange={extra('location_id')} className={inputCls}><option value="">My branch</option>{locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</select></Field>}
              <Field label="Warranty (months)"><input type="number" min="0" value={more.warranty_months} onChange={extra('warranty_months')} className={inputCls} /></Field>
              <Field label="Note" className="col-span-2"><input value={more.notes} onChange={extra('notes')} className={inputCls} /></Field>
            </>}
          </div>}
          <div className="rounded-xl bg-slate-50 p-4">
            <dl className="space-y-1.5 text-sm">
              <div className="flex justify-between text-slate-600"><dt>Before GST</dt><dd className="tabular-nums">{money(t.taxable)}</dd></div>
              <div className="flex items-center justify-between gap-3 text-slate-600"><dt>Discount on the bill, before GST</dt><dd className="w-28"><input type="number" min="0" step="any" inputMode="decimal" value={off} onChange={(e) => setOff(e.target.value)} placeholder="0" aria-label="Discount on the bill" className={box(small, 'h-9')} data-testid="sale-discount" /></dd></div>
              <div className="flex justify-between text-slate-600"><dt>{inter ? 'IGST' : 'CGST + SGST'}</dt><dd className="tabular-nums">{money(t.gst)}</dd></div>
              {Math.abs(t.roundOff) >= 0.01 && <div className="flex justify-between text-slate-600"><dt>Round off</dt><dd className="tabular-nums">{money(t.roundOff)}</dd></div>}
              <div className="flex items-baseline justify-between border-t border-slate-200 pt-2 font-semibold text-slate-900"><dt>Total</dt><dd className="font-['Outfit'] text-2xl tabular-nums" data-testid="sale-total">{money(t.grand)}</dd></div>
              {alreadyPaid > 0 && <div className="flex justify-between text-slate-600"><dt>Already paid</dt><dd className="tabular-nums">{money(alreadyPaid)}</dd></div>}
            </dl>
          </div>
          {!sale && <div className="space-y-3">
            <Group label="Was it paid?"><Choice options={[['full', 'Paid in full'], ['part', 'Part paid'], ['later', 'Pays later']]} value={paid} onChange={setPaid} testid="sale-paid" label="Was it paid" /></Group>
            {paid === 'part' && <Field label="Paid now" hint={num(amount) > 0 ? `${money(Math.max(t.grand - num(amount), 0))} goes to customer dues` : undefined}><AmountInput value={amount} onChange={setAmount} testid="sale-paid-amount" /></Field>}
            {paid === 'later' ? <p className="text-sm text-slate-600">{money(t.grand)} goes to customer dues.</p> : paid && <div className="flex flex-wrap items-end gap-3"><Group label="How was it paid?"><PayMode value={mode} onChange={setMode} testid="sale-mode" label="How was it paid" /></Group><Field label="On"><input type="date" max={todayISO()} value={paidOn} onChange={(e) => setPaidOn(e.target.value)} className={box('h-10')} /></Field></div>}
          </div>}
          {sale && <Field label="Why is it changed?"><input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Wrong price typed, one more panel…" className={inputCls} data-testid="sale-reason" /></Field>}
        </div>
        <div className="flex items-center justify-end gap-2 border-t border-slate-100 px-4 py-3 sm:px-6">
          <Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button>
          <Button onClick={() => save()} disabled={busy} className="h-11 flex-1 bg-emerald-600 px-6 text-white hover:bg-emerald-700 sm:flex-none" data-testid="sale-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{sale ? 'Save the change' : `Save bill, ${money(t.grand)}`}</Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
