/* A stock item, new or changed. The count is a correction: only the difference is applied and the reason is kept in its history. */
import { useEffect, useState } from 'react';
import { ChevronDown, Loader2, Plus, X } from 'lucide-react';
import { toast } from 'sonner';
import { inventoryAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Field, box, errText, inputCls } from '../kit/PageBits';
import { money, num } from '../accounts/bits';
import PhotoStrip from '../PhotoStrip';
import { hsnProblem, rateHint, suggestHsn } from '../../lib/gst';
import { isPanel } from '../../lib/stockItem';

const BLANK = { name: '', sku_code: '', category: '', location_id: '', zone: '', aisle: '', shelf: '', rack: '', bin_location: '', quantity: '', quantity_reason: '', unit_price: '', gst_percentage: '', margin_pct: '', hsn_code: '', supplier: '', brand_id: '', reorder_level: '', wattage: '', is_service: false, active: true, photos: [], image_url: '', qc_checklist: [], dcr: '', warranty: '', power_warranty: '' };
const PLACES = [['zone', 'Zone'], ['aisle', 'Aisle'], ['shelf', 'Shelf'], ['rack', 'Rack'], ['bin_location', 'Bin']];
const text = (v) => (v == null ? '' : String(v));
const code = (name) => name.trim().toUpperCase().replace(/[^A-Z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 24);

export default function ItemForm({ open, item = null, categories, locations, brands, onClose, onSaved }) {
  const [f, setF] = useState(BLANK);
  const [more, setMore] = useState(false);
  const [check, setCheck] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setF(item ? { ...BLANK, ...Object.fromEntries(Object.keys(BLANK).map((k) => [k, typeof BLANK[k] === 'string' ? text(item[k]) : item[k] ?? BLANK[k]])), quantity_reason: '', wattage: text(item.specs?.wattage), dcr: item.specs?.is_dcr == null || item.specs.is_dcr === '' ? '' : [true, 'true', 'yes', 1].includes(item.specs.is_dcr) ? 'yes' : 'no', warranty: text(item.specs?.warranty_years), power_warranty: text(item.specs?.power_warranty_years) } : { ...BLANK, category: categories[0]?.slug || '' });
    setMore(!!item && !!(item.zone || item.bin_location || item.brand_id || item.supplier)); setCheck('');
  }, [open, item, categories]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }));
  const panel = isPanel(f.category), numbered = panel || /inverter|batter/i.test(f.category), moved = !!item && num(f.quantity) !== num(item.quantity) && f.quantity !== '';
  const tax = rateHint({ pct: f.gst_percentage, hsn: f.hsn_code, category: f.category, service: f.is_service }), hsnBad = hsnProblem(f.hsn_code);
  const cost = num(f.unit_price), margin = num(f.margin_pct), gst = num(f.gst_percentage);
  const sell = cost > 0 ? cost * (1 + (margin || 0) / 100) : 0;
  const addCheck = () => { const v = check.trim(); if (v) { setF((x) => ({ ...x, qc_checklist: [...x.qc_checklist, v] })); setCheck(''); } };
  const save = async () => {
    const sku = f.sku_code.trim() || code(f.name);
    const wrong = !f.name.trim() ? 'Enter the item’s name' : !f.category ? 'Choose a category' : [['quantity', 'The count'], ['unit_price', 'The cost'], ['reorder_level', 'The warning level']].map(([k, l]) => f[k] !== '' && !(num(f[k]) >= 0) && `${l} can’t be below 0`).find(Boolean)
      || (panel && !(num(f.wattage) > 0) && 'Enter the panel’s watts. The calculator works out the number of panels from it.') || (f.margin_pct !== '' && !(margin > -100 && margin <= 300) && 'The margin should be a % below 300') || (f.gst_percentage !== '' && !(gst >= 0 && gst <= 40) && 'GST should be between 0 and 40%');
    if (wrong) { toast.error(wrong); return; }
    setBusy(true);
    const pct = (v) => (v === '' ? null : num(v));
    const specs = { ...(item?.specs || {}) }; if (panel) { specs.wattage = num(f.wattage); if (f.dcr) specs.is_dcr = f.dcr === 'yes'; else delete specs.is_dcr; }
    [['warranty_years', f.warranty], ['power_warranty_years', panel ? f.power_warranty : '']].forEach(([k, v]) => { if (numbered && num(v) > 0) specs[k] = num(v); else delete specs[k]; });
    const body = { ...Object.fromEntries(['name', 'category', 'location_id', 'zone', 'aisle', 'shelf', 'rack', 'bin_location', 'supplier', 'brand_id', 'image_url'].map((k) => [k, String(f[k] || '').trim()])), hsn_code: f.hsn_code.trim(), unit_price: num(f.unit_price) || 0, gst_percentage: pct(f.gst_percentage), margin_pct: pct(f.margin_pct), reorder_level: num(f.reorder_level) || 0, is_service: f.is_service, active: f.active, photos: f.photos, qc_checklist: f.qc_checklist, specs };
    try {
      if (item) { await inventoryAPI.updateItem(item.id, { ...body, ...(moved && !f.is_service ? { quantity: num(f.quantity), quantity_was: item.quantity, quantity_reason: f.quantity_reason.trim() } : {}) }); onSaved(item.id); }
      else { const r = await inventoryAPI.createItem({ ...body, sku_code: sku, quantity: f.is_service ? 0 : num(f.quantity) || 0 }); onSaved(r.data.id); }
      toast.success(item ? 'Saved' : 'Item added'); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save the item')); } finally { setBusy(false); }
  };
  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-xl" data-testid="item-form">
        <SheetHeader className="border-b border-slate-100 px-4 py-4 text-left sm:px-6"><SheetTitle className="font-['Outfit']">{item ? `Change ${item.name}` : 'New item'}</SheetTitle><SheetDescription className="sr-only">Name, price and stock</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4 sm:px-6">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Name *" className="col-span-2"><input value={f.name} onChange={set('name')} placeholder="Waaree 540 W mono panel" className={inputCls} data-testid="item-name-input" /></Field>
            <Field label="Code" hint={item ? undefined : f.sku_code || !f.name ? undefined : `Blank = ${code(f.name)}`}><input value={f.sku_code} onChange={set('sku_code')} disabled={!!item} className={`${inputCls} disabled:bg-slate-50 disabled:text-slate-500`} data-testid="item-sku-input" /></Field>
            <Field label="Category *"><select value={f.category} onChange={set('category')} className={inputCls} data-testid="item-category-select"><option value="">Choose…</option>{categories.map((c) => <option key={c.id} value={c.slug}>{c.name}</option>)}{f.category && !categories.some((c) => c.slug === f.category) && <option value={f.category}>{f.category.replace(/_/g, ' ')}</option>}</select></Field>
            {panel && <Field label="Watts of one panel *"><input type="number" min="1" inputMode="numeric" value={f.wattage} onChange={set('wattage')} className={inputCls} data-testid="item-wattage-input" /></Field>}
            {panel && <Field label="DCR or NDCR" hint="A subsidy is paid only for DCR"><select value={f.dcr} onChange={set('dcr')} className={inputCls} data-testid="item-dcr"><option value="">Not said</option><option value="yes">DCR</option><option value="no">NDCR</option></select></Field>}
            {numbered && <Field label="Warranty, in years"><input type="number" min="0" max="40" step="any" value={f.warranty} onChange={set('warranty')} className={inputCls} data-testid="item-warranty" /></Field>}
            {panel && <Field label="Output warranty, in years"><input type="number" min="0" max="40" step="any" value={f.power_warranty} onChange={set('power_warranty')} className={inputCls} /></Field>}
          </div>
          <label className="flex items-start gap-2 text-sm text-slate-700"><input type="checkbox" checked={f.is_service} onChange={set('is_service')} className="mt-0.5 h-4 w-4 accent-emerald-600" data-testid="item-service" /><span>It is a service or labour, not something kept in stock</span></label>
          <div className="space-y-2 rounded-xl bg-slate-50 p-4">
            <div className="grid grid-cols-3 gap-3">
              <Field label="Cost, before GST"><input type="number" min="0" step="any" inputMode="decimal" value={f.unit_price} onChange={set('unit_price')} className={inputCls} data-testid="item-price-input" /></Field>
              <Field label="Margin %"><input type="number" step="any" inputMode="decimal" value={f.margin_pct} onChange={set('margin_pct')} className={inputCls} data-testid="item-margin-input" /></Field>
              <Field label="GST %"><input type="number" min="0" step="any" inputMode="decimal" value={f.gst_percentage} onChange={set('gst_percentage')} className={inputCls} data-testid="item-gst-input" /></Field>
            </div>
            {tax && <p className={`text-xs ${tax.bad ? 'text-amber-800' : 'text-slate-500'}`} data-testid="item-gst-hint">{tax.text}</p>}
            <p className="text-sm text-slate-700" data-testid="item-sells-for">{cost > 0 ? <>Sells for <b className="font-semibold">{money(Math.round(sell * 100) / 100)}</b>{gst >= 0 ? <> + GST = <b className="font-semibold">{money(Math.round(sell * (1 + gst / 100) * 100) / 100)}</b></> : ' before GST'}{f.margin_pct === '' ? ', without a margin' : ''}.{margin < 0 && <span className="mt-1 block text-rose-700">That is {money(Math.round((cost - sell) * 100) / 100)} below its cost. If the cost was typed with GST in it, take the GST off instead.</span>}</> : 'The selling price is worked out from these.'}</p>
          </div>
          {!f.is_service && <div className="grid grid-cols-2 gap-3">
            <Field label={item ? 'Count in stock' : 'In stock now'}><input type="number" min="0" step="any" inputMode="decimal" value={f.quantity} onChange={set('quantity')} className={inputCls} data-testid="item-quantity-input" /></Field>
            <Field label="Warn me at" hint="Blank or 0 = no warning"><input type="number" min="0" step="any" inputMode="decimal" value={f.reorder_level === '0' ? '' : f.reorder_level} onChange={set('reorder_level')} className={inputCls} data-testid="item-reorder-input" /></Field>
            {moved && <Field label={`Why ${num(f.quantity) > item.quantity ? 'more' : 'fewer'}?`} hint="Kept in the item’s history" className="col-span-2"><input value={f.quantity_reason} onChange={set('quantity_reason')} placeholder="Counted the shelf, two broken…" className={inputCls} data-testid="item-quantity-reason" /></Field>}
          </div>}
          <PhotoStrip value={f.photos} onChange={(photos) => setF((x) => ({ ...x, photos }))} max={6} testid="item-photos" label="Photos" />
          <button type="button" onClick={() => setMore((x) => !x)} aria-expanded={more} className="flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900" data-testid="item-more"><ChevronDown className={`h-4 w-4 transition-transform ${more ? '' : '-rotate-90'}`} />Place in the store, supplier, HSN and more</button>
          {more && <div className="space-y-4">
            {!f.is_service && <div className="grid grid-cols-5 gap-2">{PLACES.map(([k, l]) => <label key={k}><span className="mb-0.5 block text-[11px] text-slate-500">{l}</span><input value={f[k]} onChange={(e) => setF((x) => ({ ...x, [k]: e.target.value.toUpperCase() }))} className={box('h-10 px-1 text-center')} data-testid={`item-${k}-input`} /></label>)}</div>}
            <div className="grid grid-cols-2 gap-3">
              <Field label="HSN code" hint={hsnBad || (!f.hsn_code && suggestHsn(f.category, f.is_service) ? `Usually ${suggestHsn(f.category, f.is_service)}` : undefined)}><input value={f.hsn_code} maxLength={10} onChange={set('hsn_code')} className={inputCls} data-testid="item-hsn-input" /></Field>
              <Field label="Brand"><select value={f.brand_id} onChange={set('brand_id')} className={inputCls} data-testid="item-brand-select"><option value="">No brand</option>{brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
              <Field label="Usual supplier"><input value={f.supplier} onChange={set('supplier')} className={inputCls} data-testid="item-supplier-input" /></Field>
              {locations.length > 0 && <Field label="Branch"><select value={f.location_id} onChange={set('location_id')} className={inputCls} data-testid="item-location-select"><option value="">Every branch sees it</option>{locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</select></Field>}
            </div>
            <div><p className="text-xs font-medium text-slate-700">What to check when it arrives</p>
              {f.qc_checklist.length > 0 && <ul className="mt-1 space-y-1 text-sm">{f.qc_checklist.map((q, i) => <li key={i} className="flex items-center justify-between gap-2 rounded-md bg-slate-50 px-3 py-1.5"><span className="min-w-0">{q}</span><button type="button" aria-label={`Remove ${q}`} onClick={() => setF((x) => ({ ...x, qc_checklist: x.qc_checklist.filter((_, n) => n !== i) }))} className="text-slate-400 hover:text-rose-600"><X className="h-4 w-4" /></button></li>)}</ul>}
              <div className="mt-1 flex gap-2"><input value={check} onChange={(e) => setCheck(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addCheck(); } }} placeholder="Serial number matches the box" className={box('h-10')} data-testid="qc-item-input" /><Button type="button" variant="outline" size="icon" className="h-10 w-10 shrink-0" onClick={addCheck} aria-label="Add" data-testid="qc-add-btn"><Plus className="h-4 w-4" /></Button></div></div>
            {f.image_url && !f.photos.length && <Field label="Picture from a web link"><input type="url" value={f.image_url} onChange={set('image_url')} className={inputCls} data-testid="item-image-url-input" /></Field>}
          </div>}
          {item && <label className="flex items-start gap-2 text-sm text-slate-700"><input type="checkbox" checked={!f.active} onChange={(e) => setF((x) => ({ ...x, active: !e.target.checked }))} className="mt-0.5 h-4 w-4 accent-emerald-600" data-testid="item-inactive" /><span>We don’t sell this any more<span className="block text-xs text-slate-500">It disappears from the pickers; its history stays.</span></span></label>}
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 px-4 py-3 sm:px-6"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy} className="h-11 flex-1 bg-emerald-600 px-6 text-white hover:bg-emerald-700 sm:flex-none" data-testid="save-item-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{item ? 'Save' : 'Add item'}</Button></div>
      </SheetContent>
    </Sheet>
  );
}
