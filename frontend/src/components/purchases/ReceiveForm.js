/* Goods came in: what arrived, whether it was all right, and where it is kept. One form instead of three steps; the arrival and
 * the check are still recorded on the order. */
import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { purchaseOrdersAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Field, box, errText, inputCls } from '../kit/PageBits';
import { StorageLocationPicker } from '../StorageLocationPicker';
import { Choice, Group, money, num } from '../accounts/bits';
import ItemPicker, { qty } from '../stock/ItemPicker';
import { unitPrice } from './bits';

export default function ReceiveForm({ po, items, open, onClose, onDone }) {
  const [got, setGot] = useState({});
  const [ok, setOk] = useState('pass');
  const [wrong, setWrong] = useState('');
  const [place, setPlace] = useState({});
  const [other, setOther] = useState(false);
  const [van, setVan] = useState({ transporter: '', vehicle: '', driver_contact: '', lr_number: '' });
  const [more, setMore] = useState(false);
  const [cost, setCost] = useState(true);
  const [bill, setBill] = useState('');
  const [link, setLink] = useState({});          // lines typed without a stock item: which one it is, or 'none' (not kept in stock)
  const [busy, setBusy] = useState(false);
  const byId = useMemo(() => Object.fromEntries((items || []).map((i) => [i.id, i])), [items]);
  const bySku = useMemo(() => Object.fromEntries((items || []).filter((i) => i.sku_code).map((i) => [i.sku_code, i])), [items]);
  const all = useMemo(() => (po?.items || []).map((l, index) => ({ ...l, index, left: Math.max(num(l.qty) - (num(l.received_qty) || 0), 0), known: byId[l.inventory_item_id] || bySku[l.sku_code] || null })).filter((l) => !l.service), [po, byId, bySku]);
  const rows = useMemo(() => all.filter((l) => link[l.index] !== 'none').map((l) => ({ ...l, item: l.known || byId[link[l.index]] || null })), [all, link, byId]);
  useEffect(() => {
    if (!open) return;
    setGot(Object.fromEntries((po.items || []).map((l, i) => [i, String(Math.max(num(l.qty) - (num(l.received_qty) || 0), 0))]))); setLink({}); setOk(po.qc?.overall === 'fail' && po.status === 'qc_done' ? 'fail' : 'pass'); setWrong(po.status === 'qc_done' ? po.qc?.notes || '' : ''); setPlace({}); setOther(false); setMore(false); setCost(true); setBill(po.bill_number || '');
    setVan({ transporter: '', vehicle: '', driver_contact: '', lr_number: '', ...(po.transport || {}) });
  }, [open, po]);
  if (!po) return null;
  const unknown = rows.filter((r) => !r.item);
  const homeless = rows.filter((r) => r.item && !['zone', 'aisle', 'shelf', 'rack', 'bin_location'].some((k) => r.item[k]));
  const askPlace = other || homeless.length > 0;
  const changes = rows.filter((r) => { const u = unitPrice(r); return num(got[r.index]) > 0 && u.known && u.net > 0 && r.item && Math.abs(u.net - num(r.item.unit_price)) >= 0.01; });
  const save = async () => {
    if (unknown.length) { toast.error(`Say which stock item “${unknown[0].name}” is`); return; }
    const over = rows.find((r) => !(num(got[r.index]) >= 0) || num(got[r.index]) > r.left);
    if (over) { toast.error(`${over.name}: ${qty(over.left)} are still to come`); return; }
    if (!rows.some((r) => num(got[r.index]) > 0)) { toast.error('Enter how many came in'); return; }
    if (ok === 'fail' && !wrong.trim()) { toast.error('Say what was wrong with the goods'); return; }
    if (askPlace && !place.zone && !place.bin) { toast.error('Pick where the goods are kept'); return; }
    setBusy(true);
    try {
      if (['approved', 'part_received'].includes(po.status)) await purchaseOrdersAPI.arrival(po.id, van);
      if (!(po.status === 'qc_done' && (po.qc?.overall || 'pass') === ok)) await purchaseOrdersAPI.qc(po.id, { overall: ok, qty_check: 'pass', damage_check: ok, spec_match: 'pass', notes: wrong });
      const r = await purchaseOrdersAPI.inbound(po.id, { storage_location: askPlace ? place : undefined, place_new_only: !other, bill_number: bill.trim() || undefined, received: all.map((x) => (link[x.index] === 'none' ? { line: x.index, service: true } : { line: x.index, qty: num(got[x.index]) || 0, ...(link[x.index] ? { inventory_item_id: link[x.index] } : {}) })), update_cost: cost });
      toast.success(r.data.status === 'completed' ? 'In stock. The order is complete.' : `In stock. Still to come: ${r.data.still_to_come.map((s) => `${qty(s.qty)} ${s.name}`).join(', ')}`);
      onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not receive the goods')); onDone(); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[92dvh] max-w-lg flex-col gap-0 p-0" data-testid="receive-goods" onOpenAutoFocus={(e) => e.preventDefault()}>
        <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="font-['Outfit']">Goods from {po.supplier_name}</DialogTitle><DialogDescription className="text-xs">{po.po_number}. Change a number if fewer came; the rest stays on order.</DialogDescription></DialogHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {unknown.map((r) => <div key={r.index} className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3" data-testid={`receive-link-${r.index}`}><p className="text-sm text-amber-950">Which stock item is “{r.name}”?</p><ItemPicker items={items} onPick={(i) => setLink((x) => ({ ...x, [r.index]: i.id }))} price={null} placeholder="Find it by name or code" testid={`receive-item-${r.index}`} /><button type="button" className="text-sm text-amber-950 underline" onClick={() => setLink((x) => ({ ...x, [r.index]: 'none' }))}>It isn’t kept in stock</button></div>)}
          <ul className="divide-y divide-slate-100">{rows.filter((r) => r.item).map((r) => <li key={r.index} className="flex items-center gap-3 py-2"><span className="min-w-0 flex-1 text-sm">{r.item.name || r.name}<span className="block text-xs text-slate-500">{qty(r.left)} to come{num(r.received_qty) > 0 ? `, ${qty(r.received_qty)} here already` : ''}{(r.item.qc_checklist || []).length > 0 && <span className="block text-slate-700">Check: {r.item.qc_checklist.join('; ')}</span>}</span></span><input type="number" min="0" step="any" inputMode="decimal" value={got[r.index] ?? ''} onChange={(e) => setGot((g) => ({ ...g, [r.index]: e.target.value }))} aria-label={`${r.name} received`} className={box('h-10 w-24 text-right')} data-testid={`receive-qty-${r.index}`} /></li>)}</ul>
          <Field label="Number on the supplier’s bill" hint="So the same bill can’t be entered again."><input value={bill} onChange={(e) => setBill(e.target.value)} className={inputCls} data-testid="receive-bill" /></Field>
          <Group label="Were the goods all right?"><Choice options={[['pass', 'Yes, all checked'], ['fail', 'Something was wrong']]} value={ok} onChange={setOk} testid="receive-ok" label="Were the goods all right" /></Group>
          {ok === 'fail' && <Field label="What was wrong? *" hint="Enter above only what you are keeping. Send the rest back under Brand returns."><input value={wrong} onChange={(e) => setWrong(e.target.value)} placeholder="2 panels cracked" className={inputCls} data-testid="receive-wrong" /></Field>}
          {askPlace ? <div className="space-y-1">{homeless.length > 0 && !other && <p className="text-xs text-slate-600">{homeless.length === 1 ? `${homeless[0].name} has` : `${homeless.length} items have`} no place in the store yet.</p>}<StorageLocationPicker value={place} onChange={setPlace} /></div>
            : <p className="text-sm text-slate-600">Each item goes to its usual place. <button type="button" className="text-emerald-700 hover:underline" onClick={() => setOther(true)}>Keep them somewhere else</button></p>}
          {changes.length > 0 && <label className="flex items-start gap-2 rounded-lg bg-slate-50 p-3 text-sm text-slate-700"><input type="checkbox" checked={cost} onChange={(e) => setCost(e.target.checked)} className="mt-0.5 h-4 w-4 accent-emerald-600" data-testid="receive-cost" /><span>Use these prices as the item’s cost: {changes.slice(0, 3).map((r) => `${r.name} ${money(r.item.unit_price)} → ${money(Math.round(unitPrice(r).net * 100) / 100)}`).join('; ')}{changes.length > 3 ? ` and ${changes.length - 3} more` : ''}. New quotations use them.</span></label>}
          <button type="button" onClick={() => setMore((x) => !x)} aria-expanded={more} className="flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900"><ChevronDown className={`h-4 w-4 transition-transform ${more ? '' : '-rotate-90'}`} />Vehicle and LR number</button>
          {more && <div className="grid grid-cols-2 gap-3">{[['transporter', 'Transporter'], ['vehicle', 'Vehicle no.'], ['driver_contact', 'Driver’s phone'], ['lr_number', 'LR number']].map(([k, l]) => <Field key={k} label={l}><input value={van[k] || ''} onChange={(e) => setVan((x) => ({ ...x, [k]: e.target.value }))} className={inputCls} /></Field>)}</div>}
        </div>
        <DialogFooter className="flex-row justify-end gap-2 border-t border-slate-100 px-5 py-3"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={save} data-testid="receive-goods-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Put in stock</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
