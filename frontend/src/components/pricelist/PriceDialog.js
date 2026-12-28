/* One item's price. Type the margin, or the price you want to sell at and the margin is worked out. */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { pricelistAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Field, box, errText, fmtDate, inputCls } from '../kit/PageBits';
import { FormSheet } from '../kit/FormDialog';
import { AmountInput, money, num } from '../accounts/bits';

const r2 = (v) => Math.round(v * 100) / 100;
const FIELD = { unit_price: 'Cost', margin_pct: 'Margin', gst_percentage: 'GST', hsn_code: 'HSN', active: 'Sold' };
const SOURCE = { inline_edit: 'price list', item_edit: 'stock', purchase: 'a purchase', import: 'an import', gst_taken_off_cost: 'data check' };
const show = (k, v) => (v == null || v === '' ? 'nothing' : k === 'unit_price' ? money(v) : k === 'active' ? (v ? 'yes' : 'no') : k === 'hsn_code' ? v : `${r2(Number(v))}%`);

/** What changed in one line of the price history. */
export function Change({ h }) {
  const after = h.after || (h.new_price != null ? { unit_price: h.new_price } : {}), before = h.before || (h.old_price != null ? { unit_price: h.old_price } : {});
  return <>{Object.keys(after).filter((k) => FIELD[k]).map((k) => <p key={k} className="text-sm text-slate-900">{FIELD[k]} {show(k, before[k])} to {show(k, after[k])}</p>)}<p className="text-xs text-slate-500">{[fmtDate(h.at), h.user_name, SOURCE[h.action] || (String(h.action || '').startsWith('bulk') ? 'many at once' : '')].filter(Boolean).join(', ')}</p></>;
}

export default function PriceDialog({ item, categories, canEdit, onClose, onSaved, onNext }) {
  const [f, setF] = useState({ cost: '', margin: '', gst: '', hsn: '', sell: '', category: '', gone: false });
  const [past, setPast] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!item) return;
    setF({ cost: item.unit_price > 0 ? String(item.unit_price) : '', margin: item.margin_missing ? '' : String(item.margin_pct), gst: item.gst_missing ? '' : String(item.gst_pct), hsn: item.hsn_code || '', sell: item.price_incl_gst > 0 ? String(item.price_incl_gst) : '', category: item.category === 'uncategorised' ? '' : item.category, gone: !item.active });
    setPast(null); pricelistAPI.history(item.id).then((r) => setPast(r.data || [])).catch(() => setPast([]));
  }, [item?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!item) return null;
  // the price follows cost, margin and GST; typing the price changes the margin
  const withPrice = (x) => { const c = num(x.cost), m = num(x.margin), g = num(x.gst); return { ...x, sell: c > 0 && x.margin !== '' && x.gst !== '' ? String(r2(r2(c * (1 + m / 100)) * (1 + g / 100))) : '' }; };
  const set = (k) => (e) => { const v = e?.target ? e.target.value : e; setF((x) => withPrice({ ...x, [k]: v })); };
  const sell = (v) => setF((x) => { const c = num(x.cost), g = num(x.gst), p = num(v); return { ...x, sell: v, margin: c > 0 && p > 0 && x.gst !== '' ? String(Math.round((p / (1 + g / 100) / c - 1) * 1e6) / 1e4) : x.margin }; });
  const cost = num(f.cost), margin = num(f.margin), before = cost > 0 && f.margin !== '' ? r2(cost * (1 + margin / 100)) : null;
  const save = async (then) => {
    const pct = (v) => (v === '' ? null : num(v));
    if (f.cost !== '' && !(cost >= 0)) { toast.error('Enter the cost as a number'); return; }
    setBusy(true);
    try {
      let row = (await pricelistAPI.update(item.id, { unit_price: cost || 0, margin_pct: pct(f.margin), gst_percentage: pct(f.gst), hsn_code: f.hsn.trim() || null, active: !f.gone })).data;
      if (f.category && f.category !== item.category) { await pricelistAPI.setCategory(item.id, f.category); row = { ...row, category: f.category, category_label: categories.find((c) => c.slug === f.category)?.name }; }
      onSaved(row); toast.success('Saved'); (then || onClose)();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <FormSheet open onClose={onClose} title={item.name} busy={busy} onSave={() => (canEdit ? save() : onClose())} testid="price" save={canEdit ? 'Save' : 'Close'} extra={canEdit && onNext ? <Button variant="outline" className="h-11" disabled={busy} onClick={() => save(onNext)} data-testid="price-next">Save, next</Button> : null}>
      <fieldset disabled={!canEdit} className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Cost, before GST"><AmountInput value={f.cost} onChange={set('cost')} testid="price-cost" /></Field>
          <Field label="Margin %"><input type="number" step="any" inputMode="decimal" value={f.margin} onChange={set('margin')} className={inputCls} data-testid="price-margin" /></Field>
          <Field label="GST %"><input type="number" min="0" max="40" step="any" inputMode="decimal" list="gst-rates" value={f.gst} onChange={set('gst')} className={inputCls} data-testid="price-gst" /><datalist id="gst-rates"><option value="0" /><option value="5" /><option value="18" /><option value="40" /></datalist></Field>
          <Field label="Sells for, with GST"><AmountInput value={f.sell} onChange={sell} testid="price-sell" /></Field>
        </div>
        <p className={`text-sm ${margin < 0 && f.margin !== '' ? 'text-rose-700' : 'text-slate-600'}`} data-testid="price-says">{!(cost > 0) ? 'Enter the cost first.' : before == null ? 'Enter a margin, or the price you sell at.' : <>{money(before)} before GST. {margin < 0 ? `That is ${money(cost - before)} below its cost.` : `You keep ${money(r2(before - cost))} on each.`}{f.gst === '' && ' Enter the GST too.'}</>}</p>
        <p className="text-xs text-slate-500">Solar panels, inverters and other solar goods are 5% GST; most other goods and all services are 18%.</p>
        <div className="grid grid-cols-2 gap-3"><Field label="HSN code"><input value={f.hsn} maxLength={10} onChange={set('hsn')} className={inputCls} data-testid="price-hsn" /></Field><Field label="Category"><select value={f.category} onChange={set('category')} className={box('pr-8')} data-testid="price-category"><option value="">{item.raw_category ? `${item.raw_category} (old)` : 'Choose'}</option>{categories.map((c) => <option key={c.slug} value={c.slug}>{c.name}</option>)}</select></Field></div>
        <label className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={f.gone} onChange={(e) => setF((x) => ({ ...x, gone: e.target.checked }))} data-testid="price-gone" />We don’t sell this any more</label>
      </fieldset>
      <Link to={`/dashboard/inventory?item=${item.id}`} className="inline-flex min-h-[44px] items-center text-sm font-medium text-emerald-700 underline">Open it in Stock</Link>
      {past?.length > 0 && <section className="border-t border-slate-100 pt-4"><p className="text-sm font-semibold text-slate-900">Earlier prices</p><ul className="mt-2 space-y-3">{past.slice(0, 12).map((h) => <li key={h.id}><Change h={h} /></li>)}</ul></section>}
    </FormSheet>
  );
}
