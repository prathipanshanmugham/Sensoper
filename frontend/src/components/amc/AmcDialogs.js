/* Plan or move a visit, note what was done on one, and renew a contract. */
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { amcAPI, usersAPI } from '../../utils/api';
import { FormDialog } from '../kit/FormDialog';
import { Field, addDaysISO, box, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { AmountInput, money, num } from '../accounts/bits';

/** `visit` moves a planned one; without it a new visit is planned on `contract`. */
export function PlanVisitDialog({ contract, visit = null, day = '', onClose, onDone }) {
  const [f, setF] = useState({ date: '', who: '', notes: '' });
  const [people, setPeople] = useState([]);
  const [busy, setBusy] = useState(false);
  const open = !!contract;
  useEffect(() => {
    if (!open) return;
    setF(visit ? { date: visit.scheduled_date || '', who: visit.technician_id || (visit.technician_name ? `name:${visit.technician_name}` : ''), notes: visit.notes || '' } : { date: day && day > todayISO() ? day : addDaysISO(todayISO(), 3), who: '', notes: '' });
    usersAPI.directory().then((r) => setPeople(r.data || [])).catch(() => setPeople([]));
  }, [open, visit, day]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const save = async () => {
    if (!f.date) { toast.error('Pick the day'); return; }
    const named = f.who.startsWith('name:'), who = { technician_id: named || !f.who ? null : f.who, technician_name: named ? f.who.slice(5) : people.find((p) => p.id === f.who)?.name || null };
    setBusy(true);
    try {
      if (visit) await amcAPI.moveVisit(visit.id, { scheduled_date: f.date, notes: f.notes, ...(f.who ? who : {}) });
      else await amcAPI.scheduleWithNotifications(contract.id, { scheduled_date: f.date, notes: f.notes, lead_days: [3, 1], ...who });
      toast.success(visit ? 'Visit changed' : `Visit planned for ${fmtDate(f.date)}`); onDone?.(); onClose();
    } catch (e) { toast.error(errText(e, visit ? 'Could not change the visit' : 'Could not plan the visit')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={open} onClose={onClose} title={visit ? 'Change this visit' : 'Plan a visit'} text={contract?.customer_name} save={visit ? 'Save' : 'Plan visit'} busy={busy} onSave={save} testid="amc-visit">
      <Field label="Day *"><input type="date" min={todayISO()} value={f.date} onChange={set('date')} className={inputCls} data-testid="amc-visit-date" /></Field>
      <Field label="Who goes?" hint="They get a reminder 3 days and 1 day before. The message to the customer waits under Visits for you to send."><select value={f.who} onChange={set('who')} className={inputCls} data-testid="amc-visit-tech"><option value="">Decide later</option>{f.who.startsWith('name:') && <option value={f.who}>{f.who.slice(5)}</option>}{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      <Field label="Note"><input value={f.notes} onChange={set('notes')} placeholder="Bring the cleaning kit" className={inputCls} /></Field>
    </FormDialog>
  );
}

export function VisitDoneDialog({ visit, onClose, onDone }) {
  const blank = { actual_date: todayISO(), issues_found: '', notes: '', generation_reading: '', cost_incurred: '' };
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (visit) setF({ ...blank, notes: visit.notes || '' }); }, [visit]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const save = async () => {
    setBusy(true);
    try { await amcAPI.completeVisit(visit.id, Object.fromEntries(Object.entries(f).filter(([, v]) => v !== ''))); toast.success('Visit noted as done'); onDone?.(); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={!!visit} onClose={onClose} title="Visit done" text={visit?.customer_name} save="Save" busy={busy} onSave={save} testid="amc-done">
      <Field label="When was it?"><input type="date" max={todayISO()} value={f.actual_date} onChange={set('actual_date')} className={inputCls} data-testid="amc-done-date" /></Field>
      <Field label="What was found?"><textarea rows={3} value={f.issues_found} onChange={set('issues_found')} placeholder="Panels dusty, one MC4 joint loose" className={box('h-auto py-2')} data-testid="amc-done-found" /></Field>
      <Field label="What was done?"><textarea rows={2} value={f.notes} onChange={set('notes')} placeholder="Cleaned, joint changed" className={box('h-auto py-2')} /></Field>
      <div className="grid grid-cols-2 gap-3"><Field label="Meter reading (units)"><input type="number" min="0" step="any" inputMode="decimal" value={f.generation_reading} onChange={set('generation_reading')} className={inputCls} /></Field><Field label="Cost of the visit (₹)"><input type="number" min="0" step="any" inputMode="decimal" value={f.cost_incurred} onChange={set('cost_incurred')} className={inputCls} /></Field></div>
    </FormDialog>
  );
}

export function RenewDialog({ contract, onClose, onDone }) {
  const [f, setF] = useState({ start_date: '', duration_months: '12', annual_value: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (contract) { const next = contract.end_date ? addDaysISO(contract.end_date, 1) : todayISO(); setF({ start_date: next > todayISO() ? next : todayISO(), duration_months: String(contract.duration_months || 12), annual_value: String(contract.annual_value || '') }); } }, [contract]);
  const value = num(f.annual_value), gst = contract?.gst_pct || 0;
  const save = async () => {
    if (!(value >= 0)) { toast.error('Enter the yearly price'); return; }
    setBusy(true);
    try { const r = await amcAPI.renew(contract.id, { start_date: f.start_date, duration_months: num(f.duration_months) || 12, annual_value: value }); toast.success(`Renewed as ${r.data.contract_number}`); onDone?.(r.data); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not renew')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={!!contract} onClose={onClose} title={`Renew ${contract?.contract_number || ''}`} text={contract ? `${contract.customer_name}. This term ends on ${fmtDate(contract.end_date)}.` : ''} save="Renew" busy={busy} onSave={save} testid="amc-renew">
      <div className="grid grid-cols-2 gap-3"><Field label="New term starts"><input type="date" value={f.start_date} onChange={(e) => setF((x) => ({ ...x, start_date: e.target.value }))} className={inputCls} data-testid="amc-renew-start" /></Field><Field label="Months"><input type="number" min="1" max="120" value={f.duration_months} onChange={(e) => setF((x) => ({ ...x, duration_months: e.target.value }))} className={inputCls} /></Field></div>
      <Field label="Yearly price, before GST *" hint={value > 0 ? `${money(Math.round(value * (1 + gst / 100)))} a year with ${gst}% GST` : 'The customer can’t be billed without a price.'}><AmountInput value={f.annual_value} onChange={(v) => setF((x) => ({ ...x, annual_value: v }))} testid="amc-renew-value" /></Field>
    </FormDialog>
  );
}
