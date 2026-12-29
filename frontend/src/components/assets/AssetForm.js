/* A new asset, or corrections to one. */
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { assetsAPI, locationsAPI } from '../../utils/api';
import { Field, box, errText, inputCls, todayISO } from '../kit/PageBits';
import { FormSheet } from '../kit/FormDialog';
import { AmountInput, num } from '../accounts/bits';
import { CONDITIONS, KINDS, PAPERS } from './bits';

const BLANK = { name: '', category: 'power_tool', make: '', model: '', serial_number: '', registration_number: '', purchase_date: '', purchase_cost: '', useful_life_years: '5', condition: 'good', location_id: '', storage_location: '', calibration_interval_days: '', last_calibration_date: '', maintenance_interval_days: '', next_maintenance_date: '', insurance_policy_number: '', insurance_expiry: '', registration_expiry: '', fitness_certificate_expiry: '', pollution_certificate_expiry: '', warranty_expiry: '', notes: '' };
const NUMBERS = ['purchase_cost', 'useful_life_years', 'calibration_interval_days', 'maintenance_interval_days'];

export default function AssetForm({ open, asset = null, onClose, onDone }) {
  const [f, setF] = useState(BLANK);
  const [branches, setBranches] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (!open) return; setF(asset ? { ...BLANK, ...Object.fromEntries(Object.keys(BLANK).map((k) => [k, asset[k] == null ? '' : String(asset[k])])) } : BLANK); locationsAPI.list().then((r) => setBranches(r.data || [])).catch(() => {}); }, [open, asset]);
  const set = (k) => (e) => { const v = e?.target ? e.target.value : e; setF((x) => ({ ...x, [k]: v })); };
  const save = async () => {
    if (!f.name.trim()) { toast.error('Enter what it is'); return; }
    const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, NUMBERS.includes(k) ? (v === '' ? null : num(v)) : v.trim() || null]));
    if (body.purchase_cost == null) body.purchase_cost = 0;
    if (!asset) Object.keys(body).forEach((k) => body[k] === null && delete body[k]);
    setBusy(true);
    try { if (asset) { await assetsAPI.update(asset.id, body); toast.success('Saved'); onDone(asset.id); } else { const r = await assetsAPI.create(body); toast.success(`${r.data.asset_code} added`); onDone(r.data.id); } onClose(); }
    catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const text = (k, label, more = {}) => <Field label={label} hint={more.hint} className={more.wide ? 'col-span-2' : ''}><input value={f[k]} onChange={set(k)} className={inputCls} data-testid={`asset-${k}`} {...more.input} /></Field>;
  const date = (k, label, hint) => text(k, label, { hint, input: { type: 'date' } });
  const number = (k, label, hint) => text(k, label, { hint, input: { type: 'number', min: 0, step: 'any', inputMode: 'decimal' } });
  const car = f.category === 'vehicle';
  return (
    <FormSheet open={open} onClose={onClose} title={asset ? `Edit ${asset.asset_code}` : 'New asset'} busy={busy} onSave={save} testid="asset-form">
      {text('name', 'What is it? *', { input: { placeholder: 'Bosch hammer drill' } })}
      <div className="grid grid-cols-2 gap-3">
        <Field label="Kind"><select value={f.category} onChange={set('category')} className={inputCls} data-testid="asset-category-input">{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}{!KINDS.some(([k]) => k === f.category) && <option value={f.category}>{f.category}</option>}</select></Field>
        <Field label="Condition"><select value={f.condition} onChange={set('condition')} className={inputCls}>{CONDITIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        {text('make', 'Make')}{text('model', 'Model')}{text('serial_number', 'Serial number')}{car ? text('registration_number', 'Vehicle number', { input: { placeholder: 'TN 33 AB 1234' } }) : text('storage_location', 'Kept where?', { input: { placeholder: 'Rack 2' } })}
        <Field label="Price paid"><AmountInput value={f.purchase_cost} onChange={set('purchase_cost')} testid="asset-cost-input" /></Field>{text('purchase_date', 'Bought on', { input: { type: 'date', max: todayISO() } })}
        {number('useful_life_years', 'Lasts how many years?', 'Its value goes down over this time')}
        {branches.length > 1 && <Field label="Branch"><select value={f.location_id} onChange={set('location_id')} className={inputCls}><option value="">Shared by all</option>{branches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>}
      </div>
      <p className="border-t border-slate-100 pt-4 text-sm font-semibold text-slate-900">Dates to remember<span className="block text-xs font-normal text-slate-500">The bell rings 30 and 7 days before.</span></p>
      <div className="grid grid-cols-2 gap-3">
        {car && PAPERS.map(([k, l]) => date(k, l))}{car && text('insurance_policy_number', 'Policy number')}
        {date('next_maintenance_date', 'Next service on')}{number('maintenance_interval_days', 'Service every (days)')}
        {!car && <>{date('last_calibration_date', 'Last calibrated on')}{number('calibration_interval_days', 'Calibrate every (days)')}</>}{date('warranty_expiry', 'Warranty until')}
      </div>
      <Field label="Notes"><textarea rows={2} value={f.notes} onChange={set('notes')} className={box('h-auto py-2')} /></Field>
    </FormSheet>
  );
}
