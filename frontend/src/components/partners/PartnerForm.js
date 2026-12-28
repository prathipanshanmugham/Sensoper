/* A subcontractor or our own team: who they are and on what terms. Used to add one and to change one. */
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { partnersAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Field, errText, inputCls } from '../kit/PageBits';
import { askReason } from '../kit/confirm';
import { Choice, Group, num } from '../accounts/bits';
import { STATE, TYPES } from './bits';

const BLANK = { partner_type: 'external_subcontractor', name: '', company_name: '', contact_person: '', phone: '', email: '', address: '', gstin: '', pan: '', specialities: [], service_districts: '', team_size: '', status: 'active', retention_pct: '10', payment_terms: '' };

export default function PartnerForm({ open, partner = null, onClose, onSaved }) {
  const [f, setF] = useState(BLANK);
  const [tags, setTags] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setF(partner ? { ...BLANK, ...Object.fromEntries(Object.keys(BLANK).map((k) => [k, partner[k] ?? BLANK[k]])), specialities: [...(partner.specialities || [])], service_districts: (partner.service_districts || []).join(', '), team_size: String(partner.team_size || ''), retention_pct: String(partner.retention_pct ?? 0) } : BLANK);
    partnersAPI.tags.list().then((r) => setTags((r.data || []).map((t) => t.tag))).catch(() => {});
  }, [open, partner]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e?.target ? e.target.value : e }));
  const outside = f.partner_type === 'external_subcontractor';
  const save = async () => {
    if (!f.name.trim()) { toast.error('Enter the name'); return; }
    if (!(num(f.retention_pct || 0) >= 0 && num(f.retention_pct || 0) <= 100)) { toast.error('What is held back must be between 0 and 100%'); return; }
    const body = { ...f, name: f.name.trim(), service_districts: f.service_districts.split(',').map((s) => s.trim()).filter(Boolean), team_size: Math.max(Math.round(num(f.team_size)) || 0, 0), retention_pct: num(f.retention_pct) || 0 };
    setBusy(true);
    try {
      let r;
      try { r = await (partner ? partnersAPI.update(partner.id, body) : partnersAPI.create({ ...body, rate_card: [], non_solicit_acknowledged: false })); } catch (e) {
        if (!partner || !errText(e).includes('active assignment')) throw e;
        const why = await askReason({ title: `${partner.name} still has work going on`, message: 'Those jobs carry on; no new job can be given.', label: 'Why are you stopping with them?', confirmLabel: 'Stop with them' });
        if (!why) return;
        r = await partnersAPI.update(partner.id, { ...body, force_status_change: true, status_change_reason: why });
      }
      toast.success('Saved'); onSaved(r.data); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const all = [...new Set([...tags, ...f.specialities])];
  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-xl" data-testid="partner-form">
        <SheetHeader className="border-b border-slate-100 px-4 py-4 text-left sm:px-6"><SheetTitle className="font-['Outfit']">{partner ? `Change ${partner.name}` : 'Add a subcontractor or team'}</SheetTitle><SheetDescription className="sr-only">Contact, terms and skills</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4 sm:px-6">
          <Group label="Who are they?"><Choice options={TYPES} value={f.partner_type} onChange={set('partner_type')} testid="partner-form-type" label="Who are they" /></Group>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Name *" className="col-span-2 sm:col-span-1"><input value={f.name} onChange={set('name')} className={inputCls} data-testid="partner-form-name" /></Field>
            <Field label="Phone"><input type="tel" value={f.phone} onChange={set('phone')} className={inputCls} data-testid="partner-form-phone" /></Field>
            <Field label="Contact person"><input value={f.contact_person} onChange={set('contact_person')} className={inputCls} /></Field>
            <Field label="People in the team"><input type="number" min="0" inputMode="numeric" value={f.team_size} onChange={set('team_size')} className={inputCls} /></Field>
            {outside && <><Field label="Company"><input value={f.company_name} onChange={set('company_name')} className={inputCls} data-testid="partner-form-company" /></Field><Field label="GSTIN"><input value={f.gstin} onChange={(e) => setF((x) => ({ ...x, gstin: e.target.value.toUpperCase() }))} maxLength={15} className={inputCls} data-testid="partner-form-gstin" /></Field><Field label="PAN"><input value={f.pan} onChange={(e) => setF((x) => ({ ...x, pan: e.target.value.toUpperCase() }))} maxLength={10} className={inputCls} /></Field></>}
            <Field label="Held back until the plant runs (%)" hint="Kept from each job, paid after commissioning"><input type="number" min="0" max="100" step="any" value={f.retention_pct} onChange={set('retention_pct')} className={inputCls} data-testid="partner-form-retention" /></Field>
            <Field label="Works in" className="col-span-2" hint="Districts, with commas between them"><input value={f.service_districts} onChange={set('service_districts')} placeholder="Erode, Coimbatore" className={inputCls} /></Field>
            <Field label="Address" className="col-span-2"><input value={f.address} onChange={set('address')} className={inputCls} /></Field>
            <Field label="Payment terms" className="col-span-2"><input value={f.payment_terms} onChange={set('payment_terms')} className={inputCls} /></Field>
          </div>
          {all.length > 0 && <Group label="What they do"><div className="flex flex-wrap gap-2">{all.map((t) => { const on = f.specialities.includes(t); return <button key={t} type="button" aria-pressed={on} onClick={() => setF((x) => ({ ...x, specialities: on ? x.specialities.filter((s) => s !== t) : [...x.specialities, t] }))} className={`h-9 rounded-md border px-3 text-sm ${on ? 'border-emerald-600 bg-emerald-50 text-emerald-900' : 'border-slate-300 bg-white text-slate-700'}`}>{t}</button>; })}</div></Group>}
          {partner && <Field label="Do we work with them?"><select value={f.status} onChange={set('status')} className={inputCls} data-testid="partner-form-status">{Object.entries(STATE).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select></Field>}
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 px-4 py-3 sm:px-6"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy} className="h-11 flex-1 bg-emerald-600 px-6 text-white hover:bg-emerald-700 sm:flex-none" data-testid="partner-form-submit">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></div>
      </SheetContent>
    </Sheet>
  );
}
