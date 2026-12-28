/* Admin only: the maintenance plans and their prices, when to offer one, and the company on the papers. */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { amcAPI, companyAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Field, Loading, box, errText, inputCls } from '../kit/PageBits';

export function AmcSettingsSheet({ open, onOpenChange, onSaved }) {
  const [s, setS] = useState(null);
  const [companies, setCompanies] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    amcAPI.settings().then((r) => setS(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the settings')); onOpenChange(false); });
    companyAPI.getAll().then((r) => setCompanies(r.data || [])).catch(() => setCompanies([]));
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k) => (e) => { const v = e.target.value; setS((x) => ({ ...x, [k]: v })); };
  const setPlan = (i, k) => (e) => { const v = e.target.value; setS((x) => ({ ...x, plans: x.plans.map((p, j) => (j === i ? { ...p, [k]: k === 'includes' ? v.split('\n') : v } : p)) })); };
  const save = async () => {
    setBusy(true);
    try { await amcAPI.saveSettings(s); toast.success('Settings saved'); onSaved?.(); onOpenChange(false); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const number = (label, value, onChange, testid, hint, step = 1) => <Field label={label} hint={hint}><input type="number" min="0" inputMode="decimal" step={step} value={value ?? ''} onChange={onChange} className={inputCls} data-testid={testid} /></Field>;
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-xl" data-testid="amc-settings-sheet">
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="font-['Outfit']">Plans, prices and company</SheetTitle><SheetDescription className="sr-only">Maintenance settings</SheetDescription></SheetHeader>
        {!s ? <Loading /> : <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4">
          <Field label="Company on the quotations and reports" hint="Its logo, name, address, phone and GSTIN are printed."><select value={s.brand_company_id || ''} onChange={(e) => { const v = e.target.value || null; setS((x) => ({ ...x, brand_company_id: v })); }} className={inputCls} data-testid="amc-set-brand-select"><option value="">The main company profile</option>{companies.map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}</select></Field>
          <Link to="/dashboard/company-profile" className="-mt-4 block text-sm text-emerald-700 underline">Add a company</Link>
          <section><p className="mb-3 text-sm font-semibold text-slate-900">When to offer a contract</p><div className="grid grid-cols-2 gap-3">{number('Years after commissioning', s.offer_after_years, set('offer_after_years'), 'amc-set-years', 'Usually when the free service ends', 0.5)}{number('Show it how many days before', s.offer_lead_days, set('offer_lead_days'), 'amc-set-lead')}{number('“Remind me later” waits (days)', s.snooze_days, set('snooze_days'))}{number('Quotation valid for (days)', s.quote_valid_days, set('quote_valid_days'))}</div></section>
          <section className="space-y-3"><p className="text-sm font-semibold text-slate-900">Plans</p>{s.plans.map((p, i) => <div key={p.key} className="space-y-3 rounded-xl border border-slate-200 p-3" data-testid={`amc-set-plan-${p.key}`}>
            <Field label="Name"><input value={p.name} onChange={setPlan(i, 'name')} className={inputCls} /></Field>
            <div className="grid grid-cols-2 gap-3">{number('₹ per kW a year', p.rate_per_kw, setPlan(i, 'rate_per_kw'), `amc-set-rate-${p.key}`)}{number('At least (₹ a year)', p.min_per_year, setPlan(i, 'min_per_year'))}{number('Visits a year', p.visits_per_year, setPlan(i, 'visits_per_year'))}{number('Breakdown visit within (hours)', p.response_hours, setPlan(i, 'response_hours'))}{number('Loss it prevents (%)', p.recovers_pct, setPlan(i, 'recovers_pct'), undefined, 'Of the power lost without care')}</div>
            <Field label="What is included, one per line"><textarea rows={4} value={(p.includes || []).join('\n')} onChange={setPlan(i, 'includes')} className={box('h-auto py-2')} /></Field></div>)}</section>
          <section><p className="mb-3 text-sm font-semibold text-slate-900">Figures behind the benefits</p><div className="grid grid-cols-2 gap-3">{number('Units per kW a year', s.units_per_kw_year, set('units_per_kw_year'))}{number('Lost without care (%)', s.loss_without_amc_pct, set('loss_without_amc_pct'))}{number('Tariff when not known (₹ a unit)', s.default_tariff, set('default_tariff'), undefined, undefined, 0.5)}{number('GST (%)', s.gst_pct, set('gst_pct'))}{number('Life without care (years)', s.life_without_amc_years, set('life_without_amc_years'))}{number('Life with care (years)', s.life_with_amc_years, set('life_with_amc_years'))}</div></section>
        </div>}
        <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"><Button variant="outline" className="h-11" onClick={() => onOpenChange(false)}>Cancel</Button><Button className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" onClick={save} disabled={busy || !s} data-testid="amc-set-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></div>
      </SheetContent>
    </Sheet>
  );
}
