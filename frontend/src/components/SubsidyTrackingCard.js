/* The subsidy application of a project, step by step. Moving a step fills in its date and amount; "Change" corrects them. */
import { useCallback, useEffect, useState } from 'react';
import { Check, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { subsidyAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from './ui/button';
import { Card, Field, box, errText, fmtDate, inputCls, todayISO } from './kit/PageBits';
import { askReason } from './kit/confirm';
import { money, num } from './accounts/bits';
import { Facts } from './project/bits';

const STEPS = [['eligible', 'Not applied yet', 'Mark as applied'], ['applied', 'Applied', 'Under review'], ['under_review', 'Under review', 'Mark as approved'], ['approved', 'Approved', 'Mark as paid'], ['disbursed', 'Paid', null]];
const SCHEMES = [['pm_surya_ghar', 'PM Surya Ghar (homes)'], ['pm_kusum_b', 'PM-KUSUM B (pumps)'], ['pm_kusum_c', 'PM-KUSUM C (feeder)'], ['state_scheme', 'State scheme'], ['none', 'No subsidy']];
const DATES = [['application_date', 'Applied on'], ['approval_date', 'Approved on'], ['disbursement_date', 'Paid on'], ['discom_inspection_date', 'EB inspection'], ['net_meter_installation_date', 'Net meter fitted']];
const AMOUNTS = [['eligible_amount', 'Eligible'], ['claimed_amount', 'Applied for'], ['approved_amount', 'Approved'], ['disbursed_amount', 'Paid']];

export default function SubsidyTrackingCard({ projectId }) {
  const { can } = useAuth();
  const [d, setD] = useState(null);
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => subsidyAPI.get(projectId).then((r) => setD(r.data)).catch(() => setD({ status: 'not_started' })), [projectId]);
  useEffect(() => { load(); }, [load]);
  if (!d) return null;
  const st = d.status === 'not_started' || !d.status ? 'eligible' : d.status, at = STEPS.findIndex(([k]) => k === st), step = STEPS[at];
  const save = async (patch, ok) => { setBusy(true); try { await subsidyAPI.upsert({ project_id: projectId, ...patch }); if (ok) toast.success(ok); setF(null); await load(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  const reject = async () => { const reason = await askReason({ title: 'Was the application rejected?', label: 'What reason did they give?', confirmLabel: 'Mark as rejected' }); if (reason) save({ status: 'rejected', rejection_reason: reason }); };
  const open = () => setF({ scheme: d.scheme || 'pm_surya_ghar', status: st, application_number: d.application_number || '', notes: d.notes || '', ...Object.fromEntries(DATES.map(([k]) => [k, d[k] || ''])), ...Object.fromEntries(AMOUNTS.map(([k]) => [k, d[k] ? String(d[k]) : ''])) });
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const submit = () => save({ scheme: f.scheme, status: f.status, application_number: f.application_number, notes: f.notes, ...Object.fromEntries(DATES.filter(([k]) => f[k] || d[k]).map(([k]) => [k, f[k]])), ...Object.fromEntries(AMOUNTS.map(([k]) => [k, f[k] === '' ? null : num(f[k])])) }, 'Saved');
  const edit = can('module_projects', 'edit');
  const worth = d.disbursed_amount || d.approved_amount || d.eligible_amount || d.quoted_amount;
  if (!worth && st === 'eligible' && !f) return <Card title="Subsidy" testid="subsidy-card" action={edit && <Button variant="ghost" size="sm" className="h-8" onClick={open}>Add one</Button>}><p className="text-sm text-slate-600">No subsidy in this price.</p></Card>;
  return (
    <Card title="Subsidy" sub={(SCHEMES.find(([k]) => k === (d.scheme || 'pm_surya_ghar')) || [])[1]} testid="subsidy-card" action={edit && !f && <Button variant="ghost" size="sm" className="h-8 text-slate-600" onClick={open} data-testid="subsidy-edit-btn">Change</Button>}>
      {!f ? <>
        <p className="font-['Outfit'] text-xl font-semibold tabular-nums">{money(worth)}<span className="ml-2 font-sans text-sm font-normal text-slate-600">{d.paid_to === 'company' ? 'paid to us' : 'paid to the customer’s bank account'}</span></p>
        {st === 'rejected' ? <p className="mt-2 rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-900" data-testid="subsidy-rejected-banner">Rejected{d.rejection_reason ? `: ${d.rejection_reason}` : ''}</p> : (
          <ol className="mt-3 flex gap-1" data-testid="subsidy-timeline">{STEPS.map(([k, l], i) => <li key={k} className="min-w-0 flex-1"><div className={`h-1.5 rounded-full ${i <= at ? 'bg-emerald-600' : 'bg-slate-200'}`} /><p className={`mt-1 flex items-start gap-1 text-[11px] leading-tight ${i === at ? 'font-medium text-slate-900' : 'text-slate-500'}`}>{i < at && <Check className="mt-px h-3 w-3 shrink-0 text-emerald-600" />}{i === 0 ? 'Ready' : l}</p></li>)}</ol>
        )}
        <div className="mt-2"><Facts rows={[['Application no.', d.application_number], ...DATES.map(([k, l]) => [l, d[k] && fmtDate(d[k])]), ['Took', d.days_to_disburse != null ? `${d.days_to_disburse} days` : null], ['Note', d.notes]].concat([['Now', st === 'eligible' ? 'Not applied yet' : null]])} /></div>
        {edit && <div className="mt-3 flex flex-wrap gap-2">
          {step && step[2] && <Button className="h-10" disabled={busy} onClick={() => save({ status: STEPS[at + 1][0] })} data-testid="subsidy-next">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{step[2]}</Button>}
          {at > 0 && st !== 'disbursed' && <Button variant="ghost" className="h-10 text-rose-700" disabled={busy} onClick={reject}>Rejected</Button>}
          {st === 'rejected' && <Button variant="outline" className="h-10" disabled={busy} onClick={() => save({ status: 'applied', rejection_reason: '' })}>Applied again</Button>}
        </div>}
        {st === 'disbursed' && d.paid_to === 'company' && <p className="mt-2 text-sm text-slate-600">Enter it under Payments too, as “Subsidy received”, so it comes off what is due.</p>}
      </> : (
        <div className="space-y-4" data-testid="subsidy-edit-form">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Scheme"><select value={f.scheme} onChange={set('scheme')} className={inputCls}>{SCHEMES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
            <Field label="Stage"><select value={f.status} onChange={set('status')} className={inputCls} data-testid="subsidy-form-status">{STEPS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}<option value="rejected">Rejected</option></select></Field>
            <Field label="Application no." className="col-span-2"><input value={f.application_number} onChange={set('application_number')} className={inputCls} /></Field>
            {AMOUNTS.map(([k, l]) => <Field key={k} label={`${l} (₹)`}><input type="number" min="0" inputMode="decimal" value={f[k]} onChange={set(k)} placeholder={k === 'eligible_amount' && d.quoted_amount ? String(d.quoted_amount) : ''} className={inputCls} /></Field>)}
            {DATES.map(([k, l]) => <Field key={k} label={l}><input type="date" max={todayISO()} value={f[k]} onChange={set(k)} className={inputCls} /></Field>)}
            <Field label="Note" className="col-span-2"><textarea value={f.notes} onChange={set('notes')} className={box('h-auto min-h-[64px] py-2')} /></Field>
          </div>
          <div className="flex justify-end gap-2"><Button variant="outline" className="h-10" onClick={() => setF(null)}>Cancel</Button><Button className="h-10" disabled={busy} onClick={submit} data-testid="subsidy-save-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></div>
        </div>
      )}
    </Card>
  );
}
