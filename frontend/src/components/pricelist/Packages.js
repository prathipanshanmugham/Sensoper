/* Package prices: one rate per kW, HP or piece for each size, per kind of plant. */
import { useCallback, useEffect, useState } from 'react';
import { Layers, Plus, X } from 'lucide-react';
import { toast } from 'sonner';
import { kitCategoriesAPI, pricingSlabsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { slabPriceFor } from '../../utils/solarCalc';
import { Button } from '../ui/button';
import { Card, Chip, Empty, Field, Loading, box, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { FormSheet } from '../kit/FormDialog';
import { confirmAction } from '../kit/confirm';
import { Choice, Group, money, num } from '../accounts/bits';
import CalculatorDefaults from '../CalculatorDefaults';

const UNIT = { kw: 'kW', hp: 'HP', unit: 'piece' };
const USUAL = { 'on-grid': 'kw', 'off-grid': 'kw', hybrid: 'kw', 'solar-pump': 'hp' };
const row = (from = '') => ({ key: Math.random().toString(36).slice(2), from_value: from, to_value: '', rate_per_unit: '', effective_from: todayISO() });
const band = (s, u) => (s.to_value == null || s.to_value === '' ? `Above ${s.from_value} ${UNIT[u]}` : `${s.from_value} to ${s.to_value} ${UNIT[u]}`);

function Editor({ doc, free, onClose, onDone }) {
  const [f, setF] = useState(null);
  const [size, setSize] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSize(''); setF(!doc ? null : { ...doc, unit: doc.unit || 'kw', gst_pct: doc.gst_pct == null ? '' : String(doc.gst_pct), slabs: doc.id ? doc.slabs.map((s) => ({ ...s, to_value: s.to_value ?? '', key: Math.random().toString(36).slice(2) })) : [row('1')] }); }, [doc]);
  if (!f) return null;
  const set = (k, v) => setF((x) => ({ ...x, [k]: v })), setRow = (i, k, v) => setF((x) => ({ ...x, slabs: x.slabs.map((s, j) => (j === i ? { ...s, [k]: v } : s)) }));
  const ready = f.slabs.filter((s) => s.from_value !== '' && s.rate_per_unit !== ''), trial = num(size) > 0 ? slabPriceFor({ ...f, gst_pct: f.gst_pct === '' ? null : num(f.gst_pct), active: true, slabs: ready }, num(size)) : null;
  const save = async () => {
    if (!f.category) { toast.error('Choose what it is for'); return; }
    if (!ready.length || ready.length !== f.slabs.length) { toast.error('Every line needs a size and a rate'); return; }
    if (f.gst_pct === '') { toast.error('Enter the GST on the package'); return; }
    setBusy(true);
    try {
      const body = { unit: f.unit, gst_pct: num(f.gst_pct), active: f.active !== false, slabs: f.slabs.map((s) => ({ from_value: num(s.from_value), to_value: s.to_value === '' ? null : num(s.to_value), rate_per_unit: num(s.rate_per_unit), effective_from: s.effective_from })) };
      await (f.id ? pricingSlabsAPI.update(f.id, body) : pricingSlabsAPI.create({ ...body, category: f.category })); toast.success('Saved'); onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <FormSheet open onClose={onClose} title={f.id ? `${f.category_label} packages` : 'New package price'} busy={busy} onSave={save} testid="slab">
      {!f.id && <Field label="For which kind? *"><select value={f.category} onChange={(e) => setF((x) => ({ ...x, category: e.target.value, unit: USUAL[e.target.value] || 'unit' }))} className={inputCls} data-testid="slab-category-select"><option value="">Choose</option>{free.map((c) => <option key={c.slug} value={c.slug}>{c.label}</option>)}</select></Field>}
      <Group label="The rate is for one"><Choice options={[['kw', 'kW of the plant'], ['hp', 'HP of the pump'], ['unit', 'piece']]} value={f.unit} onChange={(v) => set('unit', v)} testid="slab-unit" label="Rate for one" /></Group>
      <Field label="GST on the package, % *" hint="A plant with its work is usually 8.9% (70% at 5%, 30% at 18%). Ask your accountant."><input type="number" step="any" min="0" max="40" value={f.gst_pct} onChange={(e) => set('gst_pct', e.target.value)} className={inputCls} data-testid="slab-gst" /></Field>
      <div className="space-y-3">{f.slabs.map((s, i) => <div key={s.key} className="rounded-lg border border-slate-200 p-3" data-testid={`slab-row-${i}`}>
        <div className="flex items-end gap-2"><Field label={`From ${UNIT[f.unit]}`} className="flex-1"><input type="number" step="any" min="0" value={s.from_value} onChange={(e) => setRow(i, 'from_value', e.target.value)} className={inputCls} data-testid={`slab-from-${i}`} /></Field><Field label="To" className="flex-1"><input type="number" step="any" min="0" value={s.to_value} onChange={(e) => setRow(i, 'to_value', e.target.value)} placeholder="no limit" className={inputCls} data-testid={`slab-to-${i}`} /></Field>{f.slabs.length > 1 && <button type="button" aria-label="Remove this line" onClick={() => setF((x) => ({ ...x, slabs: x.slabs.filter((_, j) => j !== i) }))} className="flex h-11 w-11 shrink-0 items-center justify-center text-slate-500 hover:text-rose-700"><X className="h-4 w-4" /></button>}</div>
        <div className="mt-2 grid grid-cols-2 gap-2"><Field label={`₹ for one ${UNIT[f.unit]}, before GST`}><input type="number" step="any" min="0" value={s.rate_per_unit} onChange={(e) => setRow(i, 'rate_per_unit', e.target.value)} className={inputCls} data-testid={`slab-rate-${i}`} /></Field><Field label="Starts on"><input type="date" value={s.effective_from} onChange={(e) => setRow(i, 'effective_from', e.target.value)} className={inputCls} data-testid={`slab-eff-${i}`} /></Field></div>
      </div>)}
        <Button variant="outline" className="h-11 w-full" onClick={() => setF((x) => ({ ...x, slabs: [...x.slabs, row(x.slabs[x.slabs.length - 1]?.to_value || '')] }))} data-testid="slab-row-add"><Plus className="mr-1.5 h-4 w-4" />Next size</Button>
        <p className="text-xs text-slate-500">The whole plant is charged at the rate of its size. New price from a later date? Add the same size again with that date.</p></div>
      <div className="flex items-end gap-3 rounded-lg bg-slate-50 p-3" data-testid="slab-preview"><Field label="Try a size" className="w-28"><input type="number" step="any" min="0" value={size} onChange={(e) => setSize(e.target.value)} placeholder={`3 ${UNIT[f.unit]}`} className={box('bg-white')} data-testid="slab-test-input" /></Field><p className="pb-2.5 text-sm text-slate-800" data-testid="slab-test-result">{num(size) > 0 ? (trial ? <><b className="font-semibold">{money(trial.total + (trial.gst_amount || 0))}</b> with GST</> : 'No rate for this size') : ''}</p></div>
      <label className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={f.active === false} onChange={(e) => set('active', !e.target.checked)} data-testid="slab-off" />Don’t use it for now</label>
    </FormSheet>
  );
}

export default function Packages() {
  const { isAdmin } = useAuth();
  const [docs, setDocs] = useState(null);
  const [cats, setCats] = useState([]);
  const [edit, setEdit] = useState(null);
  const load = useCallback(() => Promise.all([pricingSlabsAPI.list({ include_inactive: true }), kitCategoriesAPI.list()]).then(([d, c]) => { setDocs(d.data || []); setCats(c.data || []); }).catch((e) => { toast.error(errText(e, 'Could not load the package prices')); setDocs((x) => x || []); }), []);
  useEffect(() => { load(); }, [load]);
  if (!docs) return <Loading />;
  const free = cats.filter((c) => !docs.some((d) => d.category === c.slug));
  const remove = async (d) => { if (!await confirmAction({ title: `Remove the ${d.category_label} package prices?`, message: 'Quotations already made keep their price.', confirmLabel: 'Remove', tone: 'danger' })) return; try { await pricingSlabsAPI.remove(d.id); toast.success('Removed'); load(); } catch (e) { toast.error(errText(e, 'Could not remove it')); } };
  return (
    <div className="space-y-4">
      {isAdmin && free.length > 0 && docs.length > 0 && <Button className="h-11 w-full bg-emerald-600 text-white hover:bg-emerald-700 sm:w-auto" onClick={() => setEdit({ category: '' })} data-testid="slab-add-btn"><Plus className="mr-1.5 h-4 w-4" />New package price</Button>}
      {docs.length === 0 && <Empty icon={Layers} title="No package prices yet" text="For quoting by size: 3 to 5 kW at ₹55,000 a kW, for example. Without them the calculator adds up the parts.">{isAdmin && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setEdit({ category: '' })} data-testid="slab-add-btn">Add the first one</Button>}</Empty>}
      {docs.map((d) => <Card key={d.id} title={d.category_label} sub={`Before GST${d.gst_pct == null ? '' : `, ${d.gst_pct}% GST`}`} action={d.active === false ? <Chip>Not used now</Chip> : d.gst_pct == null ? <Chip tone="amber">No GST yet</Chip> : null} testid={`slab-doc-${d.category}`}>
        <ul className="divide-y divide-slate-100 text-sm">{d.slabs.map((s, i) => <li key={i} className={`flex justify-between gap-3 py-2 ${String(s.effective_from) > todayISO() ? 'text-slate-500' : 'text-slate-900'}`}><span>{band(s, d.unit)}{String(s.effective_from) > todayISO() ? `, from ${fmtDate(s.effective_from)}` : ''}</span><span className="tabular-nums">{money(s.rate_per_unit)} a {UNIT[d.unit]}</span></li>)}</ul>
        {isAdmin && <div className="mt-2 flex gap-2"><Button variant="outline" className="h-11" onClick={() => setEdit(d)} data-testid={`slab-edit-${d.category}`}>Change</Button><Button variant="ghost" className="h-11 text-rose-700" onClick={() => remove(d)} data-testid={`slab-remove-${d.category}`}>Remove</Button></div>}
      </Card>)}
      <Card title="What the calculator uses when nothing else fits" sub="A rate per kW, the units a plant makes, and the subsidy table." testid="calc-constants"><CalculatorDefaults /></Card>
      <Editor doc={edit} free={free} onClose={() => setEdit(null)} onDone={load} />
    </div>
  );
}
