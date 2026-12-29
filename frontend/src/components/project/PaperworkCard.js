/* Subsidy and net meter of one project: the steps with their dates, the one that is next and whose turn it is. Used on the project page
 * and in the list of all projects' papers. The steps come from backend/paperwork.py. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, Loader2, MessageSquarePlus, Undo2 } from 'lucide-react';
import { toast } from 'sonner';
import { subsidyAPI, usersAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Card, Chip, Field, box, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { askReason, confirmAction } from '../kit/confirm';
import { AmountInput, money, num } from '../accounts/bits';

const D = { day: 'numeric', month: 'short', year: 'numeric' };
const SCHEMES = [['pm_surya_ghar', 'PM Surya Ghar (homes)'], ['pm_kusum_b', 'PM-KUSUM B (pumps)'], ['pm_kusum_c', 'PM-KUSUM C (feeder)'], ['state_scheme', 'State scheme'], ['none', 'No subsidy']];
const TRACKS = [['home', 'Subsidy and net meter'], ['meter', 'Only the net meter'], ['pump', 'Scheme subsidy, paid by the scheme'], ['none', 'No papers needed']];
const AMOUNTS = [['eligible_amount', 'Promised'], ['approved_amount', 'Approved'], ['disbursed_amount', 'Received']];
const FIELD = { applied: 'application_date', feasible: 'feasibility_date', sanctioned: 'approval_date', meter_applied: 'meter_application_date', inspected: 'discom_inspection_date', meter_fitted: 'net_meter_installation_date', commissioned: 'commissioned_on', requested: 'claim_date', approved: 'approval_date', received: 'disbursement_date' };
export const WHO_TONE = { us: 'amber', eb: 'blue', gov: 'violet' };
export const waitText = (p) => (p.finished ? '' : p.look_on && !p.late ? `Look again on ${fmtDate(p.look_on, D)}` : p.waiting > 0 ? `${p.waiting} day${p.waiting === 1 ? '' : 's'}` : 'Since today');

/** One step is done: the day, and what goes with it. */
function StepDialog({ step, d, projectId, onClose, onDone }) {
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  const cash = step && ['approved', 'sanctioned', 'received'].includes(step.key), ours = step?.key === 'received' && d.paid_to === 'company';
  useEffect(() => { if (step) setF({ day: step.done_on || todayISO(), application_number: d.application_number || '', amount: cash ? String(d.disbursed_amount || d.approved_amount || d.eligible_amount || d.quoted_amount || '') : '', record: true, note: '' }); }, [step]);     // eslint-disable-line react-hooks/exhaustive-deps
  if (!step) return null;
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? (v.target.type === 'checkbox' ? v.target.checked : v.target.value) : v }));
  const save = async () => {
    setBusy(true);
    try { const r = await subsidyAPI.step({ project_id: projectId, step: step.key, day: f.day, application_number: step.key === 'applied' ? f.application_number : undefined, amount: cash && f.amount !== '' ? num(f.amount) : undefined, record_payment: ours && f.record, note: f.note }); toast.success(r.data.message); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save it')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open onClose={onClose} title={step.label} save="It is done" busy={busy} onSave={save} testid="step-form">
      <Field label="On which day?"><input type="date" max={todayISO()} value={f.day || ''} onChange={set('day')} className={inputCls} data-testid="step-day" /></Field>
      {step.key === 'applied' && <Field label="Application number"><input value={f.application_number || ''} onChange={set('application_number')} className={inputCls} data-testid="step-number" /></Field>}
      {cash && <Field label={step.key === 'received' ? 'How much was paid?' : 'How much is approved?'}><AmountInput value={f.amount || ''} onChange={set('amount')} testid="step-amount" /></Field>}
      {ours && <label className="flex items-start gap-2 text-sm text-slate-700"><input type="checkbox" checked={!!f.record} onChange={set('record')} className="mt-0.5 h-4 w-4 accent-emerald-600" /><span>Add it to the accounts as received in the bank<span className="block text-xs text-slate-500">Untick it when the payment is entered already.</span></span></label>}
      <Field label="Note"><input value={f.note || ''} onChange={set('note')} className={inputCls} /></Field>
    </FormDialog>
  );
}

/** Everything about the papers in one form, to correct what was entered. */
function EditDialog({ open, d, projectId, onClose, onDone }) {
  const [f, setF] = useState({});
  const [people, setPeople] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setF({ track: d.paper.track, scheme: d.scheme || 'pm_surya_ghar', application_number: d.application_number || '', owner_id: d.owner_id || '', notes: d.notes || '', ...Object.fromEntries(AMOUNTS.map(([k]) => [k, d[k] ? String(d[k]) : ''])), ...Object.fromEntries(d.paper.steps.filter((s) => FIELD[s.key]).map((s) => [FIELD[s.key], d[FIELD[s.key]] || ''])) }); usersAPI.directory().then((r) => setPeople(r.data || [])).catch(() => {}); } }, [open]);     // eslint-disable-line react-hooks/exhaustive-deps
  if (!open) return null;
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));
  const steps = d.paper.steps.filter((s) => FIELD[s.key]), pays = f.track === 'home' || f.track === 'pump';
  const save = async () => {
    setBusy(true);
    try {
      const amounts = Object.fromEntries(AMOUNTS.filter(([k]) => num(f[k]) !== num(d[k]) && (f[k] !== '' || d[k])).map(([k]) => [k, f[k] === '' ? 0 : num(f[k])]));
      await subsidyAPI.upsert({ project_id: projectId, track: f.track, scheme: f.track === 'none' || f.track === 'meter' ? 'none' : f.scheme === 'none' ? 'pm_surya_ghar' : f.scheme, application_number: f.application_number, owner_id: f.owner_id || null, notes: f.notes, ...(pays ? amounts : {}), ...Object.fromEntries(steps.filter((s) => (f[FIELD[s.key]] || '') !== (d[FIELD[s.key]] || '')).map((s) => [FIELD[s.key], f[FIELD[s.key]] || null])) });
      toast.success('Saved'); onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open onClose={onClose} title="Change the papers" busy={busy} onSave={save} testid="papers-form">
      <Field label="Which papers does this job need?"><select value={f.track} onChange={set('track')} className={inputCls} data-testid="papers-track">{TRACKS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
      {pays && <Field label="Scheme"><select value={f.scheme === 'none' ? 'pm_surya_ghar' : f.scheme} onChange={set('scheme')} className={inputCls}>{SCHEMES.filter(([k]) => k !== 'none').map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>}
      <Field label="Looked after by" hint="They are reminded when something waits too long"><select value={f.owner_id} onChange={set('owner_id')} className={inputCls} data-testid="papers-owner"><option value="">{d.paper.owner_name && !d.owner_id ? `${d.paper.owner_name} (as usual)` : 'Nobody in particular'}</option>{people.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>
      {f.track !== 'none' && <Field label="Application number"><input value={f.application_number || ''} onChange={set('application_number')} className={inputCls} /></Field>}
      {pays && <div className="grid grid-cols-3 gap-2">{AMOUNTS.map(([k, l]) => <Field key={k} label={`${l} (₹)`}><input type="number" min="0" inputMode="decimal" value={f[k]} onChange={set(k)} className={inputCls} /></Field>)}</div>}
      {f.track === d.paper.track && steps.length > 0 && <div className="grid grid-cols-2 gap-3">{steps.map((s) => <Field key={s.key} label={s.label}><input type="date" max={todayISO()} value={f[FIELD[s.key]] || ''} onChange={set(FIELD[s.key])} className={inputCls} /></Field>)}</div>}
      <Field label="Note"><textarea value={f.notes || ''} onChange={set('notes')} className={box('h-auto min-h-[64px] py-2')} /></Field>
    </FormDialog>
  );
}

export function Paperwork({ projectId, onChanged, bare = false }) {
  const { can } = useAuth();
  const [d, setD] = useState(null);
  const [step, setStep] = useState(null);
  const [form, setForm] = useState('');           // 'edit' or 'note'
  const [note, setNote] = useState({ note: '', look_on: '' });
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => subsidyAPI.get(projectId).then((r) => setD(r.data)).catch((e) => { if (bare) toast.error(errText(e)); setD(null); }), [projectId, bare]);
  useEffect(() => { load(); }, [load]);
  if (!d?.paper) return bare ? <Loader2 className="mx-auto my-8 h-5 w-5 animate-spin text-emerald-600" /> : null;
  const p = d.paper, edit = can('module_projects', 'edit'), now = p.steps.find((s) => s.key === p.now), amount = d.disbursed_amount || d.approved_amount || d.eligible_amount || d.quoted_amount;
  const done = () => { load(); onChanged?.(); };
  const run = async (fn, ok) => { setBusy(true); try { const r = await fn(); toast.success(r.data.message && r.data.message !== 'saved' ? r.data.message : ok); done(); return true; } catch (e) { toast.error(errText(e, 'That didn’t work')); return false; } finally { setBusy(false); } };
  const undo = async (s) => { if (await confirmAction({ title: `Not done after all: ${s.label.toLowerCase()}?`, message: 'Its date is taken off.', confirmLabel: 'Take it off' })) run(() => subsidyAPI.step({ project_id: projectId, step: s.key, undo: true })); };
  const reject = async () => { const why = await askReason({ title: 'Was the application rejected?', label: 'What reason did they give?', confirmLabel: 'Mark as rejected' }); if (why) run(() => subsidyAPI.note({ project_id: projectId, note: why, rejected: true })); };
  const paper = (n, got) => run(() => subsidyAPI.upsert({ project_id: projectId, documents: got ? [...(d.documents || []), n] : (d.documents || []).filter((x) => x !== n) }), got ? `${n}: got it` : 'Saved');
  const missing = p.papers.filter((x) => !x.got), early = p.steps.findIndex((s) => s.key === p.now) <= 1;
  const body = p.track === 'none' ? <p className="text-sm text-slate-600">No subsidy or net meter papers are needed for this job.</p> : <>
    {p.track !== 'meter' && amount > 0 && <p className="mb-3 font-['Outfit'] text-xl font-semibold tabular-nums">{money(amount)}<span className="ml-2 font-sans text-sm font-normal text-slate-600">{d.paid_to === 'company' ? 'paid to us' : 'paid to the customer’s bank account'}</span></p>}
    {p.rejected && <p className="mb-3 rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-900" data-testid="papers-rejected">Rejected{d.rejection_reason ? `: ${d.rejection_reason}` : ''}. Put it right and apply again.</p>}
    <ol className="space-y-0" data-testid="papers-steps">{p.steps.map((s, i) => { const here = s.key === p.now; return (
      <li key={s.key} className="flex gap-3">
        <div className="flex flex-col items-center"><span className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full ${s.done ? 'bg-emerald-600 text-white' : here ? 'border-2 border-amber-500 bg-white' : 'border border-slate-300 bg-white'}`}>{s.done && <Check className="h-3 w-3" />}</span>{i < p.steps.length - 1 && <span className={`w-px flex-1 ${s.done ? 'bg-emerald-600' : 'bg-slate-200'}`} />}</div>
        <div className={`min-w-0 flex-1 ${i < p.steps.length - 1 ? 'pb-3' : ''}`}>
          <p className={`text-sm ${s.done ? 'text-slate-900' : here ? 'font-medium text-slate-900' : 'text-slate-500'}`}>{s.done ? s.label : s.next}{s.done && <span className="ml-2 text-xs text-slate-500">{s.done_on ? fmtDate(s.done_on, D) : 'no date'}</span>}{edit && s.done_on && s.key !== 'installed' && <button type="button" onClick={() => undo(s)} aria-label={`Not done: ${s.label}`} className="ml-1.5 align-middle text-slate-300 hover:text-slate-600"><Undo2 className="inline h-3.5 w-3.5" /></button>}</p>
          {here && <div className="mt-1.5 space-y-2"><p className="flex flex-wrap items-center gap-1.5"><Chip tone={WHO_TONE[p.who]}>{d.paper.who_label[p.who]}</Chip><span className={`text-xs ${p.late ? 'font-medium text-rose-700' : 'text-slate-500'}`}>{waitText(p)}{p.late && !p.look_on ? `, ${p.limit} is usual` : p.late ? ', that day has passed' : ''}</span></p>
            {edit && <div className="flex flex-wrap gap-2">{s.key === 'installed' ? <span className="text-xs text-slate-500">Mark the project as finished and this step is done.</span> : <Button className="h-10" disabled={busy} onClick={() => setStep(s)} data-testid="step-done">Done</Button>}
              <Button variant="outline" className="h-10" disabled={busy} onClick={() => { setNote({ note: '', look_on: p.look_on || '' }); setForm('note'); }} data-testid="papers-note"><MessageSquarePlus className="mr-1.5 h-4 w-4" />Note</Button>
              {p.track !== 'meter' && s.who !== 'us' && s.key !== 'installed' && <Button variant="ghost" className="h-10 text-rose-700" disabled={busy} onClick={reject}>Rejected</Button>}</div>}</div>}
        </div>
      </li>); })}</ol>
    {p.finished && <p className="mt-2 text-sm font-medium text-emerald-800">All done.</p>}
    {early && missing.length > 0 && edit && !p.finished && <div className="mt-3 border-t border-slate-100 pt-3"><p className="text-xs font-medium text-slate-700">Papers from the customer</p><div className="mt-1.5 flex flex-wrap gap-1.5">{p.papers.map((x) => <button key={x.name} type="button" disabled={busy} onClick={() => paper(x.name, !x.got)} aria-pressed={x.got} className={`flex items-center gap-1 rounded-full border px-3 py-1.5 text-xs ${x.got ? 'border-emerald-600 bg-emerald-50 text-emerald-900' : 'border-slate-300 text-slate-700'}`}>{x.got && <Check className="h-3 w-3" />}{x.name}</button>)}</div></div>}
    <dl className="mt-3 space-y-1 border-t border-slate-100 pt-3 text-sm text-slate-600">
      {d.application_number && <p>Application {d.application_number}</p>}
      {p.owner_name && <p>Looked after by {p.owner_name}</p>}
      {d.notes && <p>{d.notes}</p>}
      {[...(d.log || [])].reverse().slice(0, bare ? 12 : 3).map((x, i) => <p key={i} className="text-xs text-slate-500">{fmtDate(x.at, D)}, {x.by}: {x.what}</p>)}
    </dl>
  </>;
  return <>
    {body}
    <StepDialog step={step} d={d} projectId={projectId} onClose={() => setStep(null)} onDone={done} />
    <EditDialog open={form === 'edit'} d={d} projectId={projectId} onClose={() => setForm('')} onDone={done} />
    <FormDialog open={form === 'note'} onClose={() => setForm('')} title="What happened?" text={now ? now.next : undefined} busy={busy} onSave={() => run(() => subsidyAPI.note({ project_id: projectId, note: note.note, look_on: note.look_on || '' })).then((ok) => ok && setForm(''))} testid="papers-note-form">
      <Field label="Note"><input value={note.note} onChange={(e) => setNote((x) => ({ ...x, note: e.target.value }))} placeholder="The engineer comes next week" className={inputCls} data-testid="papers-note-text" /></Field>
      <Field label="Look at it again on" hint="Until then it isn’t shown as late"><input type="date" min={todayISO()} value={note.look_on} onChange={(e) => setNote((x) => ({ ...x, look_on: e.target.value }))} className={inputCls} data-testid="papers-look-on" /></Field>
    </FormDialog>
    {edit && !p.finished && p.steps.find((s) => s.key === 'installed')?.done && !p.steps.some((s) => s.key !== 'installed' && s.done) && <button type="button" disabled={busy} className="mr-4 mt-3 text-sm text-emerald-700 underline" data-testid="papers-all-done" onClick={async () => { const last = p.steps[p.steps.length - 1]; if (await confirmAction({ title: 'Were all the papers done already?', message: 'For an older job. Every step is ticked off, and it isn’t listed any more.', confirmLabel: 'All done' })) run(() => subsidyAPI.step({ project_id: projectId, step: last.key, day: p.steps.find((s) => s.key === 'installed').done_on, note: 'Everything was done already' })); }}>It was all done already</button>}
    {edit && <button type="button" onClick={() => setForm('edit')} className="mt-3 text-sm text-slate-600 underline" data-testid="subsidy-edit-btn">{p.track === 'none' ? 'It does need papers' : 'Change or correct'}</button>}
  </>;
}

export default function PaperworkCard({ projectId }) {
  return <Card title="Subsidy and net meter" testid="subsidy-card" action={<Button asChild variant="ghost" size="sm" className="h-8 text-slate-600"><Link to="/dashboard/subsidy">All projects</Link></Button>}><Paperwork projectId={projectId} /></Card>;
}

/** Admins: how long each step may take, and who looks after the papers. */
export function PaperSettings({ open, data, onClose, onDone }) {
  const [days, setDays] = useState({});
  const [owner, setOwner] = useState('');
  const [people, setPeople] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setDays(Object.fromEntries(Object.entries(data.settings.days).map(([k, v]) => [k, String(v)]))); setOwner(data.settings.owner_id || ''); usersAPI.directory().then((r) => setPeople(r.data || [])).catch(() => {}); } }, [open, data]);
  if (!open) return null;
  const save = async () => { setBusy(true); try { await subsidyAPI.settings({ days: Object.fromEntries(Object.entries(days).filter(([, v]) => num(v) > 0).map(([k, v]) => [k, Math.round(num(v))])), owner_id: owner || null }); toast.success('Saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  return (
    <FormDialog open onClose={onClose} title="How long may each step take?" text="In days. After that it is shown as late and the person is reminded every morning." busy={busy} onSave={save} testid="paper-settings">
      <Field label="Who looks after the papers?" hint="Where a project doesn’t name someone else"><select value={owner} onChange={(e) => setOwner(e.target.value)} className={inputCls}><option value="">Nobody in particular (admins are reminded)</option>{people.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>
      <ul className="divide-y divide-slate-100">{data.steps.map((s) => <li key={s.key} className="flex items-center gap-3 py-2 text-sm"><span className="min-w-0 flex-1">{s.label}</span><input type="number" min="1" max="365" value={days[s.key] || ''} onChange={(e) => setDays((x) => ({ ...x, [s.key]: e.target.value }))} aria-label={`Days for: ${s.label}`} className={box('h-10 w-20 text-right')} /></li>)}</ul>
    </FormDialog>
  );
}
