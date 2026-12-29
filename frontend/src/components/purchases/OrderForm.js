/* A purchase order, new or corrected. The two things that used to go wrong are asked here: whether the prices include GST, and
 * the GST rate of each line. The cost of the item (what quotations add margin and GST to) comes from this. */
import { useEffect, useMemo, useState } from 'react';
import { Loader2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { inventoryAPI, purchaseOrdersAPI } from '../../utils/api';
import { rateProblem } from '../../lib/gst';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Field, box, errText, inputCls, todayISO } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import VendorPicker, { useVendorChoices, vendorLine } from '../procurement/VendorPicker';
import ItemPicker from '../stock/ItemPicker';
import { Choice, Group, money, num } from '../accounts/bits';
import { projectLabel, useSiteProjects } from '../accounts/MoneyDialogs';
import { orderTotals, unitPrice } from './bits';

const small = box('h-10 px-2 text-right tabular-nums');
const PREF = 'sensoper.po.gst';
const CATEGORIES = [['solar_panels', 'Panels'], ['inverters', 'Inverters'], ['batteries', 'Batteries'], ['mounting_structures', 'Structures'], ['cables_accessories', 'Cables & accessories'], ['pumps', 'Pumps'], ['bos', 'Other electrical'], ['other', 'Other']];
const BLANK = { vendor_id: '', supplier_name: '', expected_delivery: '', notes: '', location_id: '', po_number: '', bill_number: '', project_id: '', skip_reason: '', reason: '' };
const remembered = () => { try { return localStorage.getItem(PREF); } catch { return null; } };

/** `po` to correct one (once approved, only an admin, and only its prices and GST). */
export default function OrderForm({ open, po = null, items, locations, rules, reloadItems, onClose, onSaved }) {
  const [vendors, , setVendors] = useVendorChoices(open);
  const [f, setF] = useState(BLANK);
  const [lines, setLines] = useState([]);
  const [withGst, setWithGst] = useState(null);          // are the typed prices with GST? null = not said yet
  const [next, setNext] = useState('');
  const [busy, setBusy] = useState(false);
  const projects = useSiteProjects(open);
  const pricesOnly = !!po && po.status !== 'pending';
  const byId = useMemo(() => Object.fromEntries((items || []).map((i) => [i.id, i])), [items]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e?.target ? e.target.value : e }));
  useEffect(() => {
    if (!open) return;
    setF({ ...BLANK, ...(po ? { vendor_id: po.vendor_id || '', supplier_name: po.supplier_name || '', expected_delivery: po.expected_delivery || '', notes: po.notes || '', location_id: po.location_id || '', bill_number: po.bill_number || '', project_id: po.project_id || '' } : {}) });
    setLines((po?.items || []).map((l) => ({ ...l, gst_pct: l.gst_pct ?? '', qty: l.qty, unit_price: l.unit_price })));
    const said = (po?.items || []).find((l) => l.gst_pct != null);
    setWithGst(said ? !!said.price_includes_gst : { yes: true, no: false }[remembered()] ?? null);
  }, [open, po]);
  useEffect(() => { if (open && !po) purchaseOrdersAPI.nextNumber(f.location_id || undefined).then((r) => setNext(r.data.po_number)).catch(() => setNext('')); }, [open, po, f.location_id]);
  const typed = lines.map((l) => ({ ...l, price_includes_gst: !!withGst && l.gst_pct !== '' }));
  const t = orderTotals(typed);
  const upd = (i, k, v) => setLines((ls) => ls.map((l, n) => (n === i ? { ...l, [k]: v } : l)));
  const add = (it) => setLines((ls) => [...ls, { inventory_item_id: it.id, name: it.name, sku_code: it.sku_code, qty: 1, unit_price: '', gst_pct: it.is_service ? '' : it.gst_percentage ?? '', service: !!it.is_service }]);
  const addNew = (name) => setLines((ls) => [...ls, { name, qty: 1, unit_price: '', gst_pct: '', kind: '', category: 'other' }]);
  const needsReason = !po && !!rules?.require_quotes && t.total >= Number(rules?.skip_below_amount || 0);
  const save = async () => {
    if (!po && !f.vendor_id) { toast.error('Choose the vendor'); return; }
    if (!lines.length) { toast.error('Add at least one item'); return; }
    if (withGst == null) { toast.error('Say whether the prices you typed include GST'); return; }
    const bad = typed.find((l) => !(num(l.qty) > 0) || !(num(l.unit_price) >= 0));
    if (bad) { toast.error(`${bad.name}: enter the quantity and the price`); return; }
    if (needsReason && f.skip_reason.trim().length < 5) { toast.error('Say why you are buying without comparing quotes'); return; }
    const what = !pricesOnly && typed.find((l) => !l.inventory_item_id && !l.kind && !l.service);
    if (what) { toast.error(`${what.name}: choose whether it is a stock item, or transport or a service`); return; }
    const noRate = typed.filter((l) => l.gst_pct === '' && num(l.unit_price) > 0);
    if (noRate.length && !(await confirmAction({ title: `No GST rate for ${noRate.length === 1 ? noRate[0].name : `${noRate.length} items`}?`, message: 'Then its GST can’t be claimed here, and the cost of the item won’t follow this price.', confirmLabel: 'Save without it', cancelLabel: 'Add the rate' }))) return;
    setBusy(true);
    try {
      const out = [];
      for (const l of typed) {        // something new for stock gets its item first, so the goods have a place to go
        let id = l.inventory_item_id || null;
        if (!id && l.kind === 'stock') {
          const r = await inventoryAPI.createItem({ name: l.name, sku_code: l.sku_code || `${l.name.replace(/[^A-Za-z0-9]+/g, '-').slice(0, 18).toUpperCase()}-${Date.now().toString(36).slice(-4).toUpperCase()}`, category: l.category || 'other', quantity: 0, unit_price: 0, gst_percentage: l.gst_pct === '' ? null : num(l.gst_pct), reorder_level: 0, location_id: f.location_id || null });
          id = r.data.id;
        }
        const line = { ...l }; delete line.kind; delete line.category;
        out.push({ ...line, inventory_item_id: id, qty: num(l.qty), unit_price: num(l.unit_price), gst_pct: l.gst_pct === '' ? null : num(l.gst_pct), service: id ? !!l.service : l.kind === 'service' || !!l.service });
      }
      try { localStorage.setItem(PREF, withGst ? 'yes' : 'no'); } catch { /* optional */ }
      if (po) { await purchaseOrdersAPI.update(po.id, { items: out, reason: f.reason, bill_number: f.bill_number.trim(), project_id: f.project_id, ...(pricesOnly ? {} : { expected_delivery: f.expected_delivery, notes: f.notes }) }); toast.success('Order corrected'); onSaved(po.id); }
      else { const r = await purchaseOrdersAPI.create({ vendor_id: f.vendor_id, supplier_name: f.supplier_name, supplier_contact: '', items: out, expected_delivery: f.expected_delivery, notes: f.notes, location_id: f.location_id || null, po_number: f.po_number.trim() || null, bill_number: f.bill_number.trim() || null, project_id: f.project_id || null, skip_reason: f.skip_reason.trim() || null }); toast.success(`${r.data.po_number} saved`); onSaved(r.data.id); }
      if (out.some((l, i) => l.inventory_item_id && !typed[i].inventory_item_id)) reloadItems?.();
      onClose();
    } catch (e) { toast.error(errText(e, 'Could not save the order')); } finally { setBusy(false); }
  };
  const vendor = (vendors || []).find((v) => v.id === f.vendor_id);
  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-2xl" data-testid="po-form">
        <SheetHeader className="border-b border-slate-100 px-4 py-4 text-left sm:px-6"><SheetTitle className="font-['Outfit']">{po ? `Correct ${po.po_number}` : 'New purchase order'}</SheetTitle><SheetDescription className={pricesOnly ? 'text-xs' : 'sr-only'}>{pricesOnly ? 'It is already approved, so only prices and GST can change.' : 'Vendor, items and prices'}</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4 sm:px-6">
          {!po && <div className="grid grid-cols-2 gap-3">
            <div className="col-span-2 space-y-1"><p className="text-xs font-medium text-slate-700">Vendor *</p><VendorPicker value={f.vendor_id} vendors={vendors} testid="po-vendor" onAdded={(v) => setVendors((l) => [...(l || []), v])} onChange={(id, v) => setF((x) => ({ ...x, vendor_id: id, supplier_name: v.name }))} />{vendor && <p className="text-xs text-slate-500">{vendorLine(vendor)}</p>}</div>
            <Field label="Order number" hint={f.po_number.trim() ? undefined : next ? `Blank = ${next}` : undefined}><input value={f.po_number} onChange={set('po_number')} className={inputCls} data-testid="po-number-input" /></Field>
            <Field label="Expected on"><input type="date" min={todayISO()} value={f.expected_delivery} onChange={set('expected_delivery')} className={inputCls} data-testid="po-delivery" /></Field>
            {locations.length > 1 && <Field label="Goes to" className="col-span-2"><select value={f.location_id} onChange={set('location_id')} className={inputCls} data-testid="po-location-select"><option value="">My branch</option>{locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</select></Field>}
          </div>}
          <Group label="The prices I type are *" hint={withGst == null ? 'Look at the bill: is GST already in the price of one, or added at the end?' : undefined}><Choice options={[['no', 'Before GST'], ['yes', 'With GST']]} value={withGst == null ? '' : withGst ? 'yes' : 'no'} onChange={(v) => setWithGst(v === 'yes')} testid="po-gst" label="Prices" /></Group>
          <div className="space-y-2">
            {!pricesOnly && <ItemPicker items={items} onPick={add} onType={addNew} price="cost" placeholder="Add an item: name or code" testid="po-item" />}
            <ul className="divide-y divide-slate-100">{typed.map((l, i) => {
              const it = byId[l.inventory_item_id], u = unitPrice(l), last = num(it?.last_purchase_price) > 0 ? it.last_purchase_price : num(it?.unit_price);
              const off = last > 0 && u.known && u.net > 0 ? Math.round((u.net / last - 1) * 100) : 0;
              return (
                <li key={i} className="space-y-2 py-3" data-testid={`po-line-${i}`}>
                  <div className="flex items-start gap-2"><p className="min-w-0 flex-1 text-sm font-medium text-slate-900">{l.name}{l.service && l.inventory_item_id && <Chip className="ml-2">Service</Chip>}</p>{!pricesOnly && <Button variant="ghost" size="icon" className="h-8 w-8 text-slate-400" aria-label={`Remove ${l.name}`} onClick={() => setLines((ls) => ls.filter((_, n) => n !== i))}><Trash2 className="h-4 w-4" /></Button>}</div>
                  {!l.inventory_item_id && !pricesOnly && <div className="flex flex-wrap items-center gap-2"><Choice options={[['service', 'Transport or service'], ['stock', 'New stock item']]} value={l.kind || (l.service ? 'service' : '')} onChange={(v) => setLines((ls) => ls.map((x, n) => (n === i ? { ...x, kind: v, service: v === 'service' } : x)))} testid={`po-kind-${i}`} label="What is it" />{l.kind === 'stock' && <select value={l.category} onChange={(e) => upd(i, 'category', e.target.value)} aria-label="Category" className={box('h-10 w-auto pr-8')}>{CATEGORIES.map(([k, c]) => <option key={k} value={k}>{c}</option>)}</select>}</div>}
                  <div className="grid grid-cols-3 gap-2">
                    <label><span className="mb-0.5 block text-[11px] text-slate-500">Quantity</span><input type="number" step="any" min="0" inputMode="decimal" value={l.qty} disabled={pricesOnly} onChange={(e) => upd(i, 'qty', e.target.value)} className={`${small} disabled:bg-slate-50`} data-testid={`po-item-qty-${i}`} /></label>
                    <label><span className="mb-0.5 block text-[11px] text-slate-500">Price of one{withGst ? ', with GST' : withGst === false ? ', before GST' : ''}</span><input type="number" step="any" min="0" inputMode="decimal" value={l.unit_price} onChange={(e) => upd(i, 'unit_price', e.target.value)} className={small} data-testid={`po-item-price-${i}`} /></label>
                    <label><span className="mb-0.5 block text-[11px] text-slate-500">GST %</span><input type="number" step="any" min="0" max="40" inputMode="decimal" value={l.gst_pct} onChange={(e) => upd(i, 'gst_pct', e.target.value)} className={small} data-testid={`po-item-gst-${i}`} /></label>
                  </div>
                  {u.net > 0 && <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-600">{u.known ? <span>{money(Math.round(u.net * 100) / 100)} + {l.gst_pct}% GST = {money(Math.round(u.gross * 100) / 100)} each</span> : <Chip tone="amber">No GST rate</Chip>}{rateProblem(l.gst_pct) && <Chip tone="amber">{rateProblem(l.gst_pct)}</Chip>}{Math.abs(off) >= 3 && <Chip tone={off > 0 ? 'amber' : 'green'}>{Math.abs(off)}% {off > 0 ? 'more' : 'less'} than the cost now ({money(last)})</Chip>}</p>}
                </li>
              );
            })}</ul>
          </div>
          {lines.length > 0 && <dl className="space-y-1.5 rounded-xl bg-slate-50 p-4 text-sm"><div className="flex justify-between text-slate-600"><dt>Before GST</dt><dd className="tabular-nums">{money(Math.round(t.net * 100) / 100)}</dd></div><div className="flex justify-between text-slate-600"><dt>GST</dt><dd className="tabular-nums">{money(Math.round((t.total - t.net) * 100) / 100)}</dd></div><div className="flex items-baseline justify-between border-t border-slate-200 pt-2 font-semibold"><dt>Bill total</dt><dd className="font-['Outfit'] text-xl tabular-nums" data-testid="po-total">{money(Math.round(t.total * 100) / 100)}</dd></div><p className="text-xs text-slate-500">It should match the vendor’s bill.</p></dl>}
          {needsReason && <Field label={`Why without comparing ${rules?.min_quotes || 3} quotes? *`} hint="Kept on the order. For normal buying use Purchase requests."><input value={f.skip_reason} onChange={set('skip_reason')} placeholder="Emergency repair, only supplier…" className={inputCls} data-testid="po-skip-reason" /></Field>}
          <Field label="For one project?" hint={f.project_id ? 'Its services (transport, fabrication …) count in that project’s cost now, its goods when they are sent to the site.' : undefined}><select value={f.project_id} onChange={set('project_id')} className={inputCls} data-testid="po-project"><option value="">No, for the store</option>{f.project_id && !projects.some((p) => p.id === f.project_id) && <option value={f.project_id}>This order’s project</option>}{projects.map((p) => <option key={p.id} value={p.id}>{projectLabel(p)}</option>)}</select></Field>
          <Field label="Supplier’s bill number" hint="If the bill has come already. One bill can’t be entered twice."><input value={f.bill_number} onChange={set('bill_number')} className={inputCls} data-testid="po-bill-number" /></Field>
          {!pricesOnly && <Field label="Note"><input value={f.notes || ''} onChange={set('notes')} className={inputCls} /></Field>}
          {po && <Field label="Why is it corrected?"><input value={f.reason || ''} onChange={set('reason')} placeholder="GST was left out" className={inputCls} data-testid="po-reason" /></Field>}
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 px-4 py-3 sm:px-6"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy} className="h-11 flex-1 bg-emerald-600 px-6 text-white hover:bg-emerald-700 sm:flex-none" data-testid="save-po-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{po ? 'Save the correction' : 'Save order'}</Button></div>
      </SheetContent>
    </Sheet>
  );
}
