/* Goods going out: to a project (its quotation's items come along) or to any customer. Sending takes them out of stock. */
import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, Loader2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { deliveriesAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Field, box, errText, inputCls, todayISO } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import ItemPicker, { qty } from '../stock/ItemPicker';
import { num } from '../accounts/bits';

const BLANK = { project_id: '', customer_name: '', customer_address: '', customer_contact: '', transporter_name: '', vehicle_number: '', driver_contact: '', dispatch_date: '', delivery_date: '', distance_km: '', notes: '', admin_reason: '' };
const FOR = ['approved', 'completed'];

/** `delivery` to change one that is on its way (or, as an admin with a reason, one that arrived); `project` to start from one. */
export default function DeliveryForm({ open, delivery = null, project = '', projects, items, onClose, onSaved }) {
  const { isAdmin, isManager } = useAuth();
  const [f, setF] = useState(BLANK);
  const [lines, setLines] = useState([]);
  const [take, setTake] = useState(true);
  const [short, setShort] = useState(false);
  const [plan, setPlan] = useState(null);          // what the chosen project's quotation still needs
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const byId = useMemo(() => Object.fromEntries((items || []).map((i) => [i.id, i])), [items]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const pick = async (id) => {
    setF((x) => ({ ...x, project_id: id })); setPlan(null);
    if (!id) return;
    try {
      const { data } = await deliveriesAPI.forProject(id);
      setPlan(data); setF((x) => ({ ...x, customer_name: data.customer.name, customer_contact: data.customer.phone, customer_address: data.customer.address }));
    } catch (e) { toast.error(errText(e, 'Could not load that project')); }
  };
  useEffect(() => {
    if (!open) return;
    setPlan(null); setShort(false); setMore(!!delivery); setTake(delivery ? delivery.stock_taken !== false : true);
    if (delivery) { setF({ ...BLANK, ...Object.fromEntries(Object.keys(BLANK).map((k) => [k, delivery[k] ?? ''])) }); setLines((delivery.items || []).map((i) => ({ ...i }))); } else { setF({ ...BLANK, dispatch_date: todayISO() }); setLines([]); if (project) pick(project); }
  }, [open, delivery, project]);
  const upd = (i, v) => setLines((ls) => ls.map((l, n) => (n === i ? { ...l, qty: v } : l)));
  const add = (it) => setLines((ls) => (ls.some((l) => l.inventory_item_id === it.id) ? ls : [...ls, { name: it.name, inventory_item_id: it.id, qty: '1' }]));
  const left = (plan?.items || []).filter((i) => i.left > 0 && !lines.some((l) => (l.inventory_item_id ? l.inventory_item_id === i.inventory_item_id : l.name === i.name)));
  const bring = () => setLines((ls) => [...ls, ...left.map((i) => ({ name: i.name, inventory_item_id: i.inventory_item_id, qty: String(i.left) }))]);
  const had = (l) => (delivery?.stock_taken ? (delivery.items || []).filter((x) => x.inventory_item_id === l.inventory_item_id).reduce((t, x) => t + (num(x.qty) || 0), 0) : 0);
  const have = (l) => (l.inventory_item_id && byId[l.inventory_item_id] && !byId[l.inventory_item_id].is_service ? byId[l.inventory_item_id].quantity + had(l) : null);
  const missing = take ? lines.filter((l) => have(l) != null && num(l.qty) > have(l)) : [];
  const arrived = delivery?.status === 'delivered';
  const save = async () => {
    if (!f.customer_name.trim()) { toast.error('Enter the customer'); return; }
    if (!lines.length) { toast.error('Add what is being sent'); return; }
    const bad = lines.find((l) => !(num(l.qty) > 0));
    if (bad) { toast.error(`${bad.name}: enter how many`); return; }
    if (missing.length && !short) { toast.error(`Only ${qty(have(missing[0]))} of ${missing[0].name} in stock`); return; }
    if (arrived && f.admin_reason.trim().length < 3) { toast.error('Say why a delivery that arrived is changed'); return; }
    setBusy(true);
    const rows = lines.map((l) => ({ ...l, qty: num(l.qty) }));
    try {
      if (delivery) {
        const body = { items: rows, ...Object.fromEntries(['transporter_name', 'vehicle_number', 'driver_contact', 'dispatch_date', 'delivery_date', 'notes'].map((k) => [k, f[k]])), allow_short: short, admin_reason: f.admin_reason || null };
        const r = await deliveriesAPI.edit(delivery.id, body);
        if (r.data.status === 'needs_confirmation') {
          if (!(await confirmAction({ title: 'Change what was sent?', message: 'The material check of this project has already been filled in. Its “sent” figures will change with this.', confirmLabel: 'Change it' }))) return;
          await deliveriesAPI.edit(delivery.id, { ...body, confirm_reconciliation_impact: true });
        }
        toast.success('Delivery changed'); onSaved(delivery.id);
      } else {
        const r = await deliveriesAPI.create({ ...f, items: rows, distance_km: num(f.distance_km) || 0, take_stock: take, allow_short: short });
        toast.success(`${r.data.number} saved${r.data.stock_taken ? ', stock is reduced' : ''}`); onSaved(r.data.id);
      }
      onClose();
    } catch (e) { toast.error(errText(e, 'Could not save the delivery')); } finally { setBusy(false); }
  };
  const list = (projects || []).filter((p) => FOR.includes(p.status) || p.id === f.project_id).sort((a, b) => (a.status === 'completed') - (b.status === 'completed'));
  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-xl" data-testid="delivery-form">
        <SheetHeader className="border-b border-slate-100 px-4 py-4 text-left sm:px-6"><SheetTitle className="font-['Outfit']">{delivery ? `Change ${delivery.number || 'this delivery'}` : 'Send goods'}</SheetTitle><SheetDescription className="sr-only">Who it is for and what is sent</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4 sm:px-6">
          {!delivery && <Field label="For which project?"><select value={f.project_id} onChange={(e) => pick(e.target.value)} className={inputCls} data-testid="del-project"><option value="">Not for a project</option>{list.map((p) => <option key={p.id} value={p.id}>{p.customer?.name || 'No name'}, {p.reference_number}{p.status === 'completed' ? ' (finished)' : ''}</option>)}</select></Field>}
          {delivery || plan ? <p className="text-sm text-slate-700" data-testid="del-to"><b className="font-medium text-slate-900">{f.customer_name}</b>{f.customer_contact ? `, ${f.customer_contact}` : ''}<span className="block text-xs text-slate-500">{f.customer_address || 'No address on the project'}</span></p> : !f.project_id && <div className="grid grid-cols-2 gap-3">
            <Field label="Customer *"><input value={f.customer_name} onChange={set('customer_name')} className={inputCls} data-testid="del-customer" /></Field>
            <Field label="Phone"><input type="tel" value={f.customer_contact} onChange={set('customer_contact')} className={inputCls} data-testid="del-contact" /></Field>
            <Field label="Address" className="col-span-2"><input value={f.customer_address} onChange={set('customer_address')} className={inputCls} data-testid="del-address" /></Field>
          </div>}
          {left.length > 0 && <div className="rounded-lg bg-slate-50 p-3 text-sm" data-testid="del-plan"><p className="text-slate-800">{plan.items.some((i) => i.sent > 0) ? 'Still to send from its quotation' : 'Its quotation needs'}: {left.map((i) => `${qty(i.left)} ${i.name}`).join(', ')}.</p><Button variant="outline" className="mt-2 h-9" onClick={bring} data-testid="del-bring">Add {left.length === 1 ? 'it' : `these ${left.length}`}</Button></div>}
          <div>
            <ItemPicker items={items} onPick={add} onType={(name) => setLines((ls) => [...ls, { name, inventory_item_id: null, qty: '1' }])} price={null} placeholder="Add an item: name or code" testid="del-item" />
            <ul className="mt-1 divide-y divide-slate-100">{lines.map((l, i) => { const h = have(l), off = missing.includes(l); return (
              <li key={i} className="flex items-center gap-2 py-2.5" data-testid={`del-line-${i}`}><div className="min-w-0 flex-1"><p className="text-sm text-slate-900">{l.name}</p><p className={`text-xs ${off ? 'font-medium text-amber-800' : 'text-slate-500'}`}>{h == null ? 'Not from stock' : off ? `Only ${qty(h)} in stock` : `${qty(h)} in stock`}</p></div>
                <input type="number" min="0" step="any" inputMode="decimal" value={l.qty} onChange={(e) => upd(i, e.target.value)} aria-label={`How many ${l.name}`} className={box('h-10 w-24 text-right')} data-testid={`del-qty-${i}`} />
                <Button variant="ghost" size="icon" className="h-10 w-9 text-slate-400" aria-label={`Remove ${l.name}`} onClick={() => setLines((ls) => ls.filter((_, n) => n !== i))}><Trash2 className="h-4 w-4" /></Button></li>); })}</ul>
          </div>
          {!delivery && lines.some((l) => l.inventory_item_id) && <label className="flex items-start gap-2 text-sm text-slate-700"><input type="checkbox" checked={take} onChange={(e) => setTake(e.target.checked)} className="mt-0.5 h-4 w-4 accent-emerald-600" data-testid="del-take" /><span>Take these out of stock<span className="block text-xs text-slate-500">Untick only when a direct sale already took them out.</span></span></label>}
          {delivery && !delivery.stock_taken && lines.some((l) => l.inventory_item_id) && <p className="text-xs text-slate-500">This delivery didn’t take anything out of stock.</p>}
          {missing.length > 0 && (isAdmin || isManager ? <label className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950"><input type="checkbox" checked={short} onChange={(e) => setShort(e.target.checked)} className="mt-0.5 h-4 w-4 accent-amber-600" data-testid="del-short" /><span>Send anyway. The stock count is behind; it goes below zero until a purchase is received or the count is corrected.</span></label> : <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">Receive the purchase or ask a manager to correct the stock count first.</p>)}
          <button type="button" onClick={() => setMore((x) => !x)} aria-expanded={more} className="flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900" data-testid="del-more"><ChevronDown className={`h-4 w-4 transition-transform ${more ? '' : '-rotate-90'}`} />Vehicle, dates and note</button>
          {more && <div className="grid grid-cols-2 gap-3">
            <Field label="Transporter"><input value={f.transporter_name} onChange={set('transporter_name')} className={inputCls} data-testid="del-transporter" /></Field>
            <Field label="Vehicle no."><input value={f.vehicle_number} onChange={set('vehicle_number')} className={inputCls} data-testid="del-vehicle" /></Field>
            <Field label="Driver’s phone"><input type="tel" value={f.driver_contact} onChange={set('driver_contact')} className={inputCls} /></Field>
            {!delivery && <Field label="Distance (km)"><input type="number" min="0" value={f.distance_km} onChange={set('distance_km')} className={inputCls} /></Field>}
            <Field label="Sent on"><input type="date" value={f.dispatch_date} onChange={set('dispatch_date')} className={inputCls} /></Field>
            <Field label={arrived ? 'Arrived on' : 'Expected on'}><input type="date" value={f.delivery_date} onChange={set('delivery_date')} className={inputCls} /></Field>
            <Field label="Note" className="col-span-2"><input value={f.notes} onChange={set('notes')} className={inputCls} /></Field>
          </div>}
          {arrived && <Field label="Why is it changed? *"><input value={f.admin_reason} onChange={set('admin_reason')} className={inputCls} data-testid="del-reason" /></Field>}
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 px-4 py-3 sm:px-6"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy} className="h-11 flex-1 bg-emerald-600 px-6 text-white hover:bg-emerald-700 sm:flex-none" data-testid="save-delivery-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{delivery ? 'Save the change' : 'Send'}</Button></div>
      </SheetContent>
    </Sheet>
  );
}
