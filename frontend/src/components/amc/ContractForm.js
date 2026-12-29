/* A maintenance contract: new (from a plant we built, or typed) or corrected. The price comes from a plan or is typed. */
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { amcAPI, projectsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Field, box, errText, inputCls, todayISO } from '../kit/PageBits';
import { AmountInput, Group, money, num } from '../accounts/bits';
import { BILLING, COVER, SYSTEM_TYPE_OPTIONS } from './amcCommon';

const BLANK = { project_id: '', customer_name: '', contact: '', site_address: '', district: '', system_type: 'on-grid', system_type_other: '', system_capacity_kw: '', commissioning_date: '', contract_type: 'comprehensive', start_date: '', duration_months: '12', annual_value: '', billing_frequency: 'annual', visits_per_year: '2', plan_key: '', notes: '' };

export default function ContractForm({ open, contract = null, start = null, covered = [], onClose, onDone }) {
  const [f, setF] = useState(BLANK);
  const [plants, setPlants] = useState([]);
  const [plans, setPlans] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => { const v = e?.target ? e.target.value : e; setF((x) => ({ ...x, [k]: v })); };
  useEffect(() => {
    if (!open) return;
    setPlans(null);
    if (contract) { setF({ ...BLANK, ...Object.fromEntries(Object.keys(BLANK).map((k) => [k, contract[k] == null ? '' : String(contract[k])])) }); return; }
    setF({ ...BLANK, start_date: todayISO(), ...(start || {}) });
    projectsAPI.getAll('completed').then((r) => setPlants((r.data || []).filter((p) => !covered.includes(p.id)))).catch(() => setPlants([]));
    if (start?.project_id) fromProject(start.project_id);
  }, [open, contract, start]); // eslint-disable-line react-hooks/exhaustive-deps
  const fromProject = async (id) => {
    setF((x) => ({ ...x, project_id: id }));
    if (!id) return;
    try {
      const p = (await projectsAPI.getOne(id)).data, ps = p.custom_fields?.proposed_solution || {};
      setF((x) => (x.project_id !== id ? x : { ...x, customer_name: p.customer?.name || '', contact: p.customer?.phone || '', site_address: p.customer?.address || p.location?.address || '', district: p.location?.district || '', system_type: ps.system_type || p.solar_system?.system_type || 'on-grid', system_capacity_kw: String(ps.system_size_kw || ''), commissioning_date: String(p.commissioning_date || p.completed_at || '').slice(0, 10) }));
    } catch (e) { toast.error(errText(e, 'Could not read the project')); }
  };
  const kw = num(f.system_capacity_kw);
  useEffect(() => {
    if (!open || contract || !(kw > 0)) { setPlans(null); return undefined; }
    const t = setTimeout(() => amcAPI.quotePreview({ system_capacity_kw: kw }).then((r) => setPlans(r.data.plans)).catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [open, contract, kw]);
  const plan = plans?.find((p) => p.key === f.plan_key);
  useEffect(() => { if (plan) setF((x) => ({ ...x, annual_value: String(plan.price), visits_per_year: String(plan.visits_per_year) })); }, [plan?.key, plan?.price]); // eslint-disable-line react-hooks/exhaustive-deps
  const value = num(f.annual_value), gst = contract?.gst_pct ?? plans?.[0]?.gst_pct;
  const save = async () => {
    const wrong = !f.customer_name.trim() ? 'Enter the customer’s name' : !f.start_date ? 'Pick the day it starts' : f.system_type === 'others' && !f.system_type_other.trim() ? 'Say what the system is' : !(num(f.duration_months) >= 1) ? 'Enter how many months it runs' : !(value >= 0) ? 'Enter the yearly price (0 when it is free)' : '';
    if (wrong) { toast.error(wrong); return; }
    const body = { ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, typeof v === 'string' ? v.trim() || null : v])), customer_name: f.customer_name.trim(), system_type_other: f.system_type === 'others' ? f.system_type_other.trim() : null, system_capacity_kw: kw || 0, duration_months: num(f.duration_months), annual_value: value, visits_per_year: num(f.visits_per_year) || 0 };
    setBusy(true);
    try {
      if (contract) { delete body.project_id; delete body.plan_key; await amcAPI.update(contract.id, { ...body, notes: body.notes || '' }); toast.success('Contract saved'); onDone?.(contract.id); }
      else { const own = plan && value === plan.price ? { plan_key: plan.key, plan_name: plan.name, inclusions: plan.includes, response_time_hours: plan.response_hours } : { plan_key: null }; const r = await amcAPI.create({ ...body, ...own }); toast.success(`Contract ${r.data.contract_number} made`); onDone?.(r.data.id); }
      onClose();
    } catch (e) { toast.error(errText(e, 'Could not save the contract')); } finally { setBusy(false); }
  };
  const text = (k, label, more = {}) => <Field label={label} className={more.wide ? 'col-span-2' : ''}><input value={f[k]} onChange={set(k)} className={inputCls} data-testid={`amc-${k}`} {...more.input} /></Field>;
  const pick = (k, label, list) => <Field label={label}><select value={f[k]} onChange={set(k)} className={inputCls} data-testid={`amc-${k}`}>{list.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>;
  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="amc-form">
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="font-['Outfit']">{contract ? `Edit ${contract.contract_number}` : 'New maintenance contract'}</SheetTitle><SheetDescription className="sr-only">Maintenance contract</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {!contract && plants.length > 0 && <Field label="A plant we built" hint="Fills in the customer and the plant."><select value={f.project_id} onChange={(e) => fromProject(e.target.value)} className={inputCls} data-testid="amc-project-select"><option value="">Not one of ours</option>{plants.map((p) => <option key={p.id} value={p.id}>{[p.customer?.name, p.reference_number].filter(Boolean).join(', ')}</option>)}</select></Field>}
          <div className="grid grid-cols-2 gap-3">
            {text('customer_name', 'Customer *', { wide: true })}{text('contact', 'Phone', { input: { type: 'tel', inputMode: 'tel' } })}{text('district', 'District')}{text('site_address', 'Address of the plant', { wide: true })}
            {pick('system_type', 'Kind of system', SYSTEM_TYPE_OPTIONS)}{text('system_capacity_kw', 'Size (kW)', { input: { type: 'number', min: 0, step: 'any', inputMode: 'decimal' } })}
            {f.system_type === 'others' && text('system_type_other', 'What is it? *', { wide: true, input: { placeholder: 'UPS, street lights, EV charger' } })}
            {text('commissioning_date', 'Running since', { input: { type: 'date', max: todayISO() } })}
          </div>
          {plans && <Group label="Plan" hint="Or type your own price below."><div className="grid grid-cols-3 gap-2">{plans.map((p) => <button key={p.key} type="button" aria-pressed={f.plan_key === p.key} onClick={() => set('plan_key')(p.key)} className={`rounded-lg border px-2 py-2.5 text-left ${f.plan_key === p.key ? 'border-emerald-600 bg-emerald-50' : 'border-slate-200 hover:border-slate-300'}`} data-testid={`amc-plan-${p.key}`}><span className="block text-sm font-medium text-slate-900">{p.name}</span><span className="block text-xs text-slate-600">{money(p.price)}, {p.visits_per_year} visits</span></button>)}</div></Group>}
          <Field label="Yearly price, before GST *" hint={value > 0 && gst != null ? `${money(Math.round(value * (1 + gst / 100)))} a year with ${gst}% GST` : 'Without a price nothing can be billed on this contract.'}><AmountInput value={f.annual_value} onChange={set('annual_value')} testid="amc-annual_value" /></Field>
          <div className="grid grid-cols-2 gap-3">
            {text('start_date', 'Starts on *', { input: { type: 'date' } })}{text('duration_months', 'Months *', { input: { type: 'number', min: 1, max: 120, inputMode: 'numeric' } })}
            {pick('billing_frequency', 'Billed', BILLING)}{text('visits_per_year', 'Visits a year', { input: { type: 'number', min: 0, inputMode: 'numeric' } })}
          </div>
          {pick('contract_type', 'What it covers', COVER)}
          <Field label="Notes"><textarea rows={2} value={f.notes} onChange={set('notes')} placeholder="Gate code, best time to visit, who to call" className={box('h-auto py-2')} data-testid="amc-notes" /></Field>
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" disabled={busy} onClick={save} data-testid="amc-form-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{contract ? 'Save' : 'Make contract'}</Button></div>
      </SheetContent>
    </Sheet>
  );
}
