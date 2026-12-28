/* A kit: its parts, for which plant it is meant, and what it comes to at today's prices. */
import { useEffect, useMemo, useState } from 'react';
import { X } from 'lucide-react';
import { toast } from 'sonner';
import { inventoryAPI, materialKitsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Chip, Field, box, errText, inputCls } from '../kit/PageBits';
import { FormSheet } from '../kit/FormDialog';
import { confirmAction } from '../kit/confirm';
import { money, num } from '../accounts/bits';
import ItemPicker, { qty } from '../stock/ItemPicker';

const BLANK = { name: '', category: 'on-grid', capacity_kw: '', capacity_min_kw: '', capacity_max_kw: '', size_value: '', description: '', lines: [] };
const str = (v) => (v == null || v === 0 ? '' : String(v));
let seq = 0;

export default function KitForm({ kit, kinds, canEdit, canDelete, onClose, onDone }) {
  const [f, setF] = useState(BLANK);
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!kit) return;
    setF({ ...BLANK, ...kit, ...Object.fromEntries(['capacity_kw', 'capacity_min_kw', 'capacity_max_kw', 'size_value'].map((k) => [k, str(kit[k])])), name: kit.name || '', category: kit.category || 'on-grid', description: kit.description || '', lines: (kit.lines || []).map((l) => ({ ...l, quantity: String(l.quantity), key: ++seq })) });
    inventoryAPI.getItems().then((r) => setItems(r.data || [])).catch(() => {});
  }, [kit]);
  const byId = useMemo(() => Object.fromEntries(items.map((i) => [i.id, i])), [items]);
  if (!kit) return null;
  const set = (k) => (e) => { const v = e.target.value; setF((x) => ({ ...x, [k]: v })); };
  const kind = kinds.find((c) => c.slug === f.category), plant = !!kind?.system_type, pump = kind?.system_type === 'solar-pump';
  const setLine = (key, v) => setF((x) => ({ ...x, lines: x.lines.map((l) => (l.key === key ? { ...l, ...v } : l)) }));
  const add = (i) => setF((x) => { const same = x.lines.find((l) => l.inventory_item_id === i.id); return same ? { ...x, lines: x.lines.map((l) => (l === same ? { ...l, quantity: String((num(l.quantity) || 0) + 1) } : l)) } : { ...x, lines: [...x.lines, { key: ++seq, inventory_item_id: i.id, name: i.name, category: i.category, quantity: '1' }] }; });
  const today = (l) => byId[l.inventory_item_id], total = f.lines.reduce((t, l) => { const i = today(l), n = num(l.quantity) || 0; return i ? { cost: t.cost + i.unit_price * n, price: t.price + i.sell_price * n * (1 + (i.gst_percentage || 0) / 100), short: t.short || !(i.unit_price > 0) } : { ...t, short: true }; }, { cost: 0, price: 0, short: false });
  const save = async () => {
    if (!f.name.trim()) { toast.error('Give the kit a name'); return; }
    if (!f.lines.length) { toast.error('Add at least one part'); return; }
    const wrong = f.lines.find((l) => !(num(l.quantity) > 0)); if (wrong) { toast.error(`${wrong.name}: how many?`); return; }
    if (plant && !(num(f.capacity_kw) > 0)) { toast.error('Enter the plant size in kW'); return; }
    const n = (v) => (v === '' ? null : num(v));
    const body = { name: f.name.trim(), category: f.category, description: f.description.trim() || null, capacity_kw: plant ? num(f.capacity_kw) : 0, capacity_min_kw: plant ? n(f.capacity_min_kw) : null, capacity_max_kw: plant ? n(f.capacity_max_kw) : null, size_value: plant && !pump ? null : n(f.size_value), lines: f.lines.map((l) => ({ inventory_item_id: l.inventory_item_id || null, name: today(l)?.name || l.name, category: today(l)?.category || l.category || null, quantity: num(l.quantity), qty_formula: l.qty_formula || null, notes: l.notes || null })) };
    setBusy(true);
    try { await (kit.id ? materialKitsAPI.update(kit.id, body) : materialKitsAPI.create(body)); toast.success('Saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save the kit')); } finally { setBusy(false); }
  };
  const act = async (call, ok) => { try { await call(); toast.success(ok); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'That did not work')); } };
  const remove = async () => { if (await confirmAction({ title: `Delete ${kit.name}?`, message: 'Quotations made with it keep their parts.', confirmLabel: 'Delete', tone: 'danger' })) act(() => materialKitsAPI.remove(kit.id), 'Deleted'); };
  const number = (k, label, hint, wide) => <Field label={label} hint={hint} className={wide ? 'col-span-2' : ''}><input type="number" min="0" step="any" inputMode="decimal" value={f[k]} onChange={set(k)} className={inputCls} data-testid={`kit-${k}`} /></Field>;
  return (
    <FormSheet open wide onClose={onClose} title={kit.id ? kit.name : 'New kit'} busy={busy} onSave={() => (canEdit ? save() : onClose())} save={canEdit ? 'Save' : 'Close'} testid="kit">
      <fieldset disabled={!canEdit} className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Name *" className="col-span-2 sm:col-span-1"><input value={f.name} onChange={set('name')} placeholder="3 kW home, on-grid" className={inputCls} data-testid="kit-name-input" /></Field>
          <Field label="Kind" className="col-span-2 sm:col-span-1"><select value={f.category} onChange={set('category')} className={inputCls} data-testid="kit-system-type">{kinds.filter((c) => c.active || c.slug === f.category).map((c) => <option key={c.slug} value={c.slug}>{c.label}</option>)}</select></Field>
          {plant && number('capacity_kw', 'Plant size, kW *', undefined, !pump)}{pump && number('size_value', 'Pump size, HP', 'For a package price by HP')}{!plant && number('size_value', 'How many pieces?', 'For a package price, e.g. 4 cameras', true)}
          {plant && <>{number('capacity_min_kw', 'Fits plants from, kW')}{number('capacity_max_kw', 'to, kW')}</>}
          <Field label="Note" className="col-span-2"><input value={f.description} onChange={set('description')} placeholder="For concrete roofs, single phase" className={inputCls} data-testid="kit-description" /></Field>
        </div>
        <section><p className="mb-2 text-sm font-semibold text-slate-900">Parts</p>
          {canEdit && <ItemPicker items={items} onPick={add} onType={(name) => setF((x) => ({ ...x, lines: [...x.lines, { key: ++seq, inventory_item_id: null, name, quantity: '1' }] }))} placeholder="Add a part: name or code" testid="kit-item-picker" />}
          {f.lines.length > 0 && <ul className="mt-2 divide-y divide-slate-100 rounded-lg border border-slate-200">{f.lines.map((l, n) => { const i = today(l); return (
            <li key={l.key} className="flex items-center gap-2 py-2 pl-3 pr-1" data-testid={`kit-line-${n}`}>
              <span className="min-w-0 flex-1"><span className="line-clamp-2 text-sm text-slate-900">{i?.name || l.name}</span><span className={`text-xs ${l.gone || (i && !(i.unit_price > 0)) ? 'text-amber-800' : 'text-slate-500'}`}>{l.gone ? 'Not in the stock list any more. Choose another.' : i ? (i.unit_price > 0 ? `${money(i.sell_price)} each${i.is_service ? '' : `, ${qty(i.quantity)} in stock`}` : 'No price yet') : l.inventory_item_id ? '' : 'Only a name, no price'}</span></span>
              <input type="number" min="0" step="any" inputMode="decimal" aria-label={`How many ${l.name}`} value={l.quantity} onChange={(e) => setLine(l.key, { quantity: e.target.value })} className={box('w-20 text-right')} data-testid={`kit-line-qty-${n}`} />
              {canEdit && <button type="button" aria-label={`Take out ${l.name}`} onClick={() => setF((x) => ({ ...x, lines: x.lines.filter((y) => y.key !== l.key) }))} className="flex h-11 w-10 items-center justify-center text-slate-400 hover:text-rose-700"><X className="h-4 w-4" /></button>}
            </li>); })}</ul>}
        </section>
      </fieldset>
      {f.lines.length > 0 && <dl className="grid grid-cols-2 gap-3 rounded-lg bg-slate-50 p-3 text-sm" data-testid="kit-total"><div><dt className="text-xs text-slate-500">Costs us today, before GST</dt><dd className="font-semibold tabular-nums">{money(Math.round(total.cost))}</dd></div><div><dt className="text-xs text-slate-500">Sells for, with GST</dt><dd className="font-semibold tabular-nums">{money(Math.round(total.price))}</dd></div>{total.short && <p className="col-span-2 text-xs text-amber-900">Some parts have no price, so the real total is higher.</p>}{kit.slab_price && <p className="col-span-2 text-xs text-slate-600">Package price: {money(kit.slab_price.total + (kit.slab_price.gst_amount || 0))} with GST.</p>}</dl>}
      {kit.id && <div className="flex flex-wrap gap-2">
        {canEdit && <Button variant="outline" className="h-11" onClick={() => act(() => materialKitsAPI.update(kit.id, { active: !kit.active }), kit.active ? 'Switched off. It isn’t offered any more.' : 'Switched on')} data-testid="kit-toggle">{kit.active ? 'Switch it off' : 'Switch it on'}</Button>}
        {canDelete && <Button variant="ghost" className="h-11 text-rose-700" onClick={remove} data-testid="kit-delete">Delete</Button>}{!kit.active && <Chip>Off</Chip>}</div>}
    </FormSheet>
  );
}
