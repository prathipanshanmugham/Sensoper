/* What the calculator falls back on when no package rate or stock price applies, and the subsidy table. */
import { useCallback, useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { calcAPI } from '../utils/api';
import { Button } from './ui/button';
import { Field, Loading, errText, inputCls } from './kit/PageBits';
import { num } from './accounts/bits';

const GROUPS = [
  ['Price of one kW when nothing is chosen (₹)', [['cost_per_kwp.on-grid', 'On-grid'], ['cost_per_kwp.hybrid', 'Hybrid'], ['cost_per_kwp.off-grid', 'Off-grid'], ['cost_per_kwp.solar-pump', 'Solar pump']]],
  ['Generation and battery', [['default_specific_yield', 'Units a day from 1 kW'], ['default_tariff_per_unit', 'EB rate per unit (₹)'], ['system_life_years', 'Life of a plant (years)'], ['panel_degradation_pct_per_year', 'Output lost each year (%)'], ['battery_unit_kwh', 'Size of one battery (kWh)'], ['battery_benchmark_per_kwh', 'Battery price per kWh (₹)']]],
  ['PM Surya Ghar subsidy for homes (₹)', [['pm_surya_ghar.slabs.0.amount', 'For 1 kW'], ['pm_surya_ghar.slabs.1.amount', 'For 2 kW'], ['pm_surya_ghar.slabs.2.amount', 'For 3 kW'], ['pm_surya_ghar.cap', 'The most it can be']]],
  ['Solar pumps', [['pm_kusum.benchmark_per_kw', 'PM-KUSUM price of 1 kW (₹)'], ['diesel_price_per_liter', 'Diesel (₹ a litre)'], ['diesel_lph_per_kw', 'Diesel for 1 kW, 1 hour (litres)']]],
];
const read = (o, path) => path.split('.').reduce((v, k) => (v == null ? v : v[k]), o);
const write = (o, [k, ...rest], v) => { const copy = Array.isArray(o) ? [...o] : { ...(o || {}) }; copy[k] = rest.length ? write(copy[k], rest, v) : v; return copy; };       // a list stays a list

export default function CalculatorDefaults() {
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => calcAPI.getConfig().then((r) => setF(r.data)).catch((e) => toast.error(errText(e, 'Could not load these figures'))), []);
  useEffect(() => { load(); }, [load]);
  if (!f) return <Loading />;
  const save = async () => {
    let out = f;
    for (const [, rows] of GROUPS) for (const [path, label] of rows) { const v = read(f, path); if (v === '' || v == null) continue; if (!(num(v) >= 0)) { toast.error(`${label}: enter a number`); return; } out = write(out, path.split('.'), num(v)); }
    setBusy(true);
    try { const r = await calcAPI.updateConfig(out); setF(r.data); toast.success('Saved. New quotations use these.'); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-5" data-testid="calc-config">
      {GROUPS.map(([title, rows]) => <div key={title}><p className="mb-2 text-sm font-medium text-slate-800">{title}</p><div className="grid grid-cols-2 gap-3 sm:grid-cols-4">{rows.map(([path, label]) => <Field key={path} label={label}><input type="number" min="0" step="any" inputMode="decimal" value={read(f, path) ?? ''} onChange={(e) => setF((x) => write(x, path.split('.'), e.target.value))} className={inputCls} data-testid={`calc-${path.replace(/\./g, '-')}`} /></Field>)}</div></div>)}
      <Button onClick={save} disabled={busy} className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" data-testid="calc-config-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button>
    </div>
  );
}
