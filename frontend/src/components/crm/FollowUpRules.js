/* "Every open lead has a next day": giving the leads without one (or the late ones) their days in one go, and the rule itself.
 * What the rule does is decided in backend/follow_ups.py. */
import { useEffect, useState } from 'react';
import { CalendarClock } from 'lucide-react';
import { toast } from 'sonner';
import { crmAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Field, addDaysISO, errText, inputCls, todayISO } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { leadsChanged, loadMeta } from './leadBits';

/** `which`: "no_day" or "late"; `count` leads get a day, so many a day for each person. */
export function SpreadDialog({ open, which, count, nobody, meta, onClose }) {
  const [f, setF] = useState({ per_day: '10', start: '', give_to: '' });
  const [busy, setBusy] = useState(false);
  const late = which === 'late';
  useEffect(() => { if (open) setF({ per_day: String(meta?.follow_up?.per_day || 10), start: addDaysISO(todayISO(), 1), give_to: meta?.me || '' }); }, [open, meta]);
  const n = Math.max(1, Math.min(100, parseInt(f.per_day, 10) || 0));
  const save = async () => {
    if (!(parseInt(f.per_day, 10) >= 1)) { toast.error('Enter how many calls a day'); return; }
    setBusy(true);
    try {
      const r = await crmAPI.spread({ which, per_day: n, start: f.start || null, give_to: nobody > 0 && f.give_to ? f.give_to : null });
      toast.success(r.data.message); leadsChanged(); onClose();
    } catch (e) { toast.error(errText(e, 'Couldn’t set the days')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={open} onClose={onClose} onSave={save} busy={busy} save={`Give ${count === 1 ? 'it a day' : 'them days'}`} testid="spread-leads"
      title={late ? `${count} late follow-up${count === 1 ? '' : 's'}` : `${count} lead${count === 1 ? '' : 's'} without a day`}
      text="Hot leads come first, then the newest. Days off and company holidays are left out.">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Calls a day, each person"><input type="number" min="1" max="100" inputMode="numeric" value={f.per_day} onChange={(e) => setF((x) => ({ ...x, per_day: e.target.value }))} className={inputCls} data-testid="spread-per-day" /></Field>
        <Field label="Starting on"><input type="date" min={todayISO()} value={f.start} onChange={(e) => setF((x) => ({ ...x, start: e.target.value }))} className={inputCls} data-testid="spread-start" /></Field>
      </div>
      {nobody > 0 && meta?.sees_all && <Field label="Who takes the ones nobody handles?" hint="They get the reminders."><select value={f.give_to} onChange={(e) => setF((x) => ({ ...x, give_to: e.target.value }))} className={inputCls} data-testid="spread-give-to"><option value="">Leave them with nobody</option>{(meta.people || []).map((p) => <option key={p.id} value={p.id}>{p.id === meta.me ? `${p.name} (me)` : p.name}</option>)}</select></Field>}
      <p className="text-sm text-slate-600">{Math.ceil(count / n) <= 1 ? 'One day is enough.' : `If one person has them all, that is ${Math.ceil(count / n)} working days.`}</p>
    </FormDialog>
  );
}

/** Shown on top of the list while open leads have no day. */
export function NoDayBanner({ count, onOpen }) {
  if (!count) return null;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3" data-testid="no-day-banner">
      <CalendarClock className="h-5 w-5 shrink-0 text-amber-700" />
      <p className="min-w-0 flex-1 text-sm text-amber-950"><b className="font-semibold">{count} open lead{count === 1 ? ' has' : 's have'} no next day.</b> Nobody is reminded to call {count === 1 ? 'this customer' : 'these customers'}.</p>
      <Button onClick={onOpen} className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" data-testid="spread-open">Give {count === 1 ? 'it a day' : 'them days'}</Button>
    </div>
  );
}

/** The rule and its two numbers (admins). */
export function RulesDialog({ open, meta, onClose, onSaved }) {
  const [f, setF] = useState({ required: true, per_day: '10', tell_managers_after: '2' });
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open && meta?.follow_up) setF({ required: meta.follow_up.required, per_day: String(meta.follow_up.per_day), tell_managers_after: String(meta.follow_up.tell_managers_after) }); }, [open, meta]);
  const save = async () => {
    setBusy(true);
    try { await crmAPI.rules({ required: f.required, per_day: parseInt(f.per_day, 10) || 10, tell_managers_after: Math.max(parseInt(f.tell_managers_after, 10) || 0, 0) }); toast.success('Rules saved'); onSaved(await loadMeta(true)); onClose(); }
    catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={open} onClose={onClose} onSave={save} busy={busy} title="Follow-up rules" testid="follow-up-rules">
      <label className="flex items-start gap-3"><input type="checkbox" checked={f.required} onChange={(e) => setF((x) => ({ ...x, required: e.target.checked }))} className="mt-0.5 h-5 w-5 accent-emerald-600" data-testid="rule-required" /><span className="text-sm"><b className="font-medium text-slate-900">Every open lead must have a next day</b><span className="block text-slate-600">A call can’t be saved without the next day or the reason it isn’t going ahead. A lead that comes in without a day gets the next working day.</span></span></label>
      <Field label="Tell managers when a follow-up is late by more than (days)"><input type="number" min="0" max="60" inputMode="numeric" value={f.tell_managers_after} onChange={(e) => setF((x) => ({ ...x, tell_managers_after: e.target.value }))} className={inputCls} disabled={!f.required} /></Field>
      <Field label="Calls a day for one person" hint="Used when many leads get their days at once, and for leads coming from Odoo."><input type="number" min="1" max="100" inputMode="numeric" value={f.per_day} onChange={(e) => setF((x) => ({ ...x, per_day: e.target.value }))} className={inputCls} /></Field>
    </FormDialog>
  );
}
