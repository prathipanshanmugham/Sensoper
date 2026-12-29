/* Rates for work: structure, cabling, installation. */
import { useCallback, useEffect, useState } from 'react';
import { Plus, Wrench } from 'lucide-react';
import { toast } from 'sonner';
import { catalogueAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Card, Chip, Empty, Field, Loading, errText, inputCls } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { confirmAction } from '../kit/confirm';
import { AmountInput, money, num } from '../accounts/bits';

const PER = { per_kw: 'a kW', per_unit: 'each', per_km: 'a km', flat: 'for the job' };
const FOR = { any: 'Every plant', 'on-grid': 'On-grid', 'off-grid': 'Off-grid', hybrid: 'Hybrid', 'solar-pump': 'Solar pump' };
const BLANK = { name: '', system_type_scope: 'any', unit: 'per_kw', rate: '', margin_pct: '', gst_pct: '18', active: true };

export default function WorkRates() {
  const { isAdmin } = useAuth();
  const [rows, setRows] = useState(null);
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => catalogueAPI.list('service').then((r) => setRows(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the rates')); setRows((x) => x || []); }), []);
  useEffect(() => { load(); }, [load]);
  if (!rows) return <Loading />;
  const set = (k) => (e) => { const v = e?.target ? (e.target.type === 'checkbox' ? e.target.checked : e.target.value) : e; setF((x) => ({ ...x, [k]: v })); };
  const price = (r) => Math.round(num(r.rate) * (1 + (num(r.margin_pct) || 0) / 100) * 100) / 100;
  const save = async () => {
    if (!f.name.trim() || !(num(f.rate) >= 0)) { toast.error('Enter the work and its cost'); return; }
    if (f.margin_pct === '' || f.gst_pct === '') { toast.error('Enter the margin and the GST. Quotations need both.'); return; }
    setBusy(true);
    try { const body = { name: f.name.trim(), system_type_scope: f.system_type_scope, unit: f.unit, rate: num(f.rate), margin_pct: num(f.margin_pct), gst_pct: num(f.gst_pct), active: f.active !== false }; await (f.id ? catalogueAPI.update('service', f.id, body) : catalogueAPI.create('service', body)); toast.success('Saved'); setF(null); load(); }
    catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const remove = async () => { if (!await confirmAction({ title: `Remove ${f.name}?`, message: 'Quotations already made keep it.', confirmLabel: 'Remove', tone: 'danger' })) return; try { await catalogueAPI.delete('service', f.id); setF(null); load(); } catch (e) { toast.error(errText(e, 'Could not remove it')); } };
  const add = <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setF(BLANK)} data-testid="svc-add"><Plus className="mr-1.5 h-4 w-4" />Add a rate</Button>;
  return (
    <div className="space-y-4" data-testid="service-rates-table">
      {isAdmin && rows.length > 0 && add}
      {rows.length === 0 ? <Empty icon={Wrench} title="No work rates yet" text="Installation at ₹3,000 a kW, net-meter papers at ₹3,500 for the job. The calculator adds them to a quotation.">{isAdmin && add}</Empty> : <Card className="!p-0"><ul className="divide-y divide-slate-100">{rows.map((r) => <li key={r.id}><button type="button" disabled={!isAdmin} onClick={() => setF({ ...BLANK, ...r, rate: String(r.rate ?? ''), margin_pct: r.margin_pct == null ? '' : String(r.margin_pct), gst_pct: r.gst_pct == null ? '' : String(r.gst_pct) })} className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left enabled:hover:bg-slate-50" data-testid={`svc-row-${r.id}`}>
        <span className="min-w-0"><span className="block text-sm font-medium text-slate-900">{r.name}</span><span className="block text-xs text-slate-500">{[FOR[r.system_type_scope] || r.system_type_scope, r.active === false && 'not used now'].filter(Boolean).join(', ')}</span></span>
        <span className="shrink-0 text-right">{r.margin_pct == null || r.gst_pct == null ? <Chip tone="amber">No {[r.margin_pct == null && 'margin', r.gst_pct == null && 'GST'].filter(Boolean).join(', ')}</Chip> : <><span className="text-sm font-semibold tabular-nums text-slate-900">{money(price(r))} {PER[r.unit]}</span><span className="block text-xs text-slate-500">+ {r.gst_pct}% GST</span></>}</span></button></li>)}</ul></Card>}
      <FormDialog open={!!f} onClose={() => setF(null)} title={f?.id ? 'Change the rate' : 'New work rate'} busy={busy} onSave={save} testid="svc">{f && <>
        <Field label="Which work? *"><input value={f.name} onChange={set('name')} placeholder="Installation and commissioning" className={inputCls} data-testid="svc-name" /></Field>
        <div className="grid grid-cols-2 gap-3"><Field label="For"><select value={f.system_type_scope} onChange={set('system_type_scope')} className={inputCls} data-testid="svc-system_type_scope">{Object.entries(FOR).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field><Field label="Counted"><select value={f.unit} onChange={set('unit')} className={inputCls} data-testid="svc-unit">{Object.entries(PER).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Field label="It costs us *"><AmountInput value={f.rate} onChange={set('rate')} testid="svc-rate" /></Field><Field label="Margin % *"><input type="number" step="any" value={f.margin_pct} onChange={set('margin_pct')} className={inputCls} data-testid="svc-margin_pct" /></Field><Field label="GST % *"><input type="number" step="any" min="0" max="40" value={f.gst_pct} onChange={set('gst_pct')} className={inputCls} data-testid="svc-gst_pct" /></Field></div>
        {num(f.rate) > 0 && f.margin_pct !== '' && <p className="text-sm text-slate-700">The customer pays {money(price(f))} {PER[f.unit]}, before GST.</p>}
        {f.id && <div className="flex flex-wrap items-center justify-between gap-2"><label className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={f.active === false} onChange={(e) => set('active')(!e.target.checked)} />Don’t use it for now</label><button type="button" className="min-h-[44px] text-sm font-medium text-rose-700 underline" onClick={remove} data-testid="svc-delete">Remove</button></div>}
      </>}</FormDialog>
    </div>
  );
}
