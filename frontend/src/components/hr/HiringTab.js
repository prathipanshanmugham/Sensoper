/* Openings and the people who applied. */
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Briefcase, CalendarClock, Plus, UserPlus } from 'lucide-react';
import { hrAPI, uploadAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Switch } from '../ui/switch';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../ui/select';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Card, Chip, Empty, Field, FileAttach, Loading, Stars, addDaysISO, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { STAGES, STAGE_TONE, SOURCES, label, Pick } from './hrBits';

function OpeningDialog({ open, initial, settings, onOpenChange, onSaved }) {
  const [f, setF] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (open) setF(initial || { title: '', department: '', positions: 1, employment_type: 'full_time', pay_range: '', description: '', status: 'open' }); }, [open, initial]);
  if (!f) return null;
  const save = async () => {
    setSaving(true);
    try { if (f.id) await hrAPI.updateOpening(f.id, { ...f, positions: Number(f.positions) || 1 }); else await hrAPI.addOpening({ ...f, positions: Number(f.positions) || 1 }); toast.success('Opening saved'); onSaved(); onOpenChange(false); }
    catch (e) { toast.error(errText(e)); } finally { setSaving(false); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md" data-testid="hr-opening-dialog">
        <DialogHeader><DialogTitle>{f.id ? 'Edit opening' : 'New opening'}</DialogTitle></DialogHeader>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Role *" className="col-span-2"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="Solar technician" className="h-11" data-testid="hr-opening-title" /></Field>
          <Field label="Department"><Pick value={f.department} onChange={(v) => setF({ ...f, department: v })} options={(settings?.departments || []).map((d) => [d, d])} placeholder="Not set" /></Field>
          <Field label="How many"><Input type="number" inputMode="numeric" min="1" value={f.positions} onChange={(e) => setF({ ...f, positions: e.target.value })} className="h-11" /></Field>
          <Field label="Type"><Select value={f.employment_type} onValueChange={(v) => setF({ ...f, employment_type: v })}><SelectTrigger className="h-11"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="full_time">Full time</SelectItem><SelectItem value="part_time">Part time</SelectItem><SelectItem value="contract">Contract</SelectItem><SelectItem value="intern">Intern</SelectItem></SelectContent></Select></Field>
          <Field label="Status"><Select value={f.status} onValueChange={(v) => setF({ ...f, status: v })}><SelectTrigger className="h-11"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="open">Open</SelectItem><SelectItem value="on_hold">On hold</SelectItem><SelectItem value="filled">Filled</SelectItem><SelectItem value="closed">Closed</SelectItem></SelectContent></Select></Field>
          <Field label="Pay range (optional)" className="col-span-2"><Input value={f.pay_range || ''} onChange={(e) => setF({ ...f, pay_range: e.target.value })} className="h-11" /></Field>
          <Field label="About the job" className="col-span-2"><textarea rows={3} value={f.description || ''} onChange={(e) => setF({ ...f, description: e.target.value })} className="w-full rounded-md border border-slate-200 p-2 text-sm outline-none focus:border-emerald-400" /></Field>
        </div>
        <DialogFooter><Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={saving || f.title.trim().length < 2} className="bg-emerald-600 text-white" data-testid="hr-opening-save">Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function CandidateDialog({ open, openings, defaultOpening, onOpenChange, onSaved }) {
  const [f, setF] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (open) setF({ opening_id: defaultOpening || '', name: '', phone: '', email: '', source: 'referral', experience_years: '', current_location: '', expected_pay: '', resume_path: null, notes: '' }); }, [open, defaultOpening]);
  if (!f) return null;
  const save = async () => {
    setSaving(true);
    try { const r = await hrAPI.addCandidate({ ...f, opening_id: f.opening_id || null, experience_years: f.experience_years === '' ? null : Number(f.experience_years) }); toast.success('Candidate added'); onSaved(r.data); onOpenChange(false); }
    catch (e) { toast.error(errText(e)); } finally { setSaving(false); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] max-w-md overflow-y-auto" data-testid="hr-candidate-dialog">
        <DialogHeader><DialogTitle>Add a candidate</DialogTitle></DialogHeader>
        <div className="grid grid-cols-2 gap-2">
          <Field label="For" className="col-span-2"><Pick value={f.opening_id} onChange={(v) => setF({ ...f, opening_id: v })} options={openings.filter((o) => o.status === 'open').map((o) => [o.id, o.title])} placeholder="No particular opening" testid="hr-cand-opening" /></Field>
          <Field label="Name *" className="col-span-2"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} className="h-11" data-testid="hr-cand-name" /></Field>
          <Field label="Phone"><Input type="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} className="h-11" data-testid="hr-cand-phone" /></Field>
          <Field label="Email"><Input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} className="h-11" /></Field>
          <Field label="Came through"><Select value={f.source} onValueChange={(v) => setF({ ...f, source: v })}><SelectTrigger className="h-11"><SelectValue /></SelectTrigger><SelectContent>{SOURCES.map(([k, l]) => <SelectItem key={k} value={k}>{l}</SelectItem>)}</SelectContent></Select></Field>
          <Field label="Experience (years)"><Input type="number" inputMode="decimal" value={f.experience_years} onChange={(e) => setF({ ...f, experience_years: e.target.value })} className="h-11" /></Field>
          <Field label="Lives in"><Input value={f.current_location} onChange={(e) => setF({ ...f, current_location: e.target.value })} className="h-11" /></Field>
          <Field label="Expects (pay)"><Input value={f.expected_pay} onChange={(e) => setF({ ...f, expected_pay: e.target.value })} className="h-11" /></Field>
          <div className="col-span-2"><FileAttach value={f.resume_path} onChange={(p) => setF({ ...f, resume_path: p })} label="Attach resume" testid="hr-cand-resume" /></div>
          <Field label="Notes" className="col-span-2"><textarea rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} className="w-full rounded-md border border-slate-200 p-2 text-sm outline-none focus:border-emerald-400" /></Field>
        </div>
        <DialogFooter><Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={saving || f.name.trim().length < 2} className="bg-emerald-600 text-white" data-testid="hr-cand-save">Add</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function CandidateSheet({ cand, people, settings, onOpenChange, onChanged }) {
  const { isAdmin } = useAuth();
  const [stage, setStage] = useState('');
  const [iv, setIv] = useState(null);
  const [hire, setHire] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setStage(cand?.stage || ''); setIv(null); setHire(null); }, [cand]);
  if (!cand) return null;
  const run = async (fn, ok) => { setBusy(true); try { await fn(); toast.success(ok); onChanged(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); } };
  return (
    <Sheet open={!!cand} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg" data-testid="hr-candidate-sheet">
        <div className="space-y-4">
          <SheetHeader className="space-y-1 text-left">
            <SheetTitle className="flex flex-wrap items-center gap-2">{cand.name}<Chip tone={STAGE_TONE[cand.stage]}>{label(STAGES, cand.stage)}</Chip></SheetTitle>
            <SheetDescription>{[cand.opening_title, cand.phone, cand.email, cand.experience_years != null && `${cand.experience_years} yrs`, cand.current_location, label(SOURCES, cand.source)].filter(Boolean).join(', ')}</SheetDescription>
          </SheetHeader>
          {cand.resume_path && <a href={uploadAPI.getFileUrl(cand.resume_path)} target="_blank" rel="noreferrer" className="text-sm text-emerald-700 underline">Open resume</a>}
          {cand.notes && <p className="rounded-lg bg-slate-50 p-2 text-sm text-slate-700">{cand.notes}</p>}
          {cand.stage !== 'hired' && (
            <div className="flex flex-wrap items-end gap-2">
              <div className="w-48"><Field label="Move to"><Select value={stage} onValueChange={setStage}><SelectTrigger className="h-11" data-testid="hr-cand-stage"><SelectValue /></SelectTrigger><SelectContent>{STAGES.filter(([k]) => k !== 'hired').map(([k, l]) => <SelectItem key={k} value={k}>{l}</SelectItem>)}</SelectContent></Select></Field></div>
              <Button variant="outline" className="h-11" disabled={busy || stage === cand.stage} onClick={() => run(() => hrAPI.moveStage(cand.id, stage), 'Moved')} data-testid="hr-cand-move">Move</Button>
              <Button className="h-11 gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setHire({ joining_date: addDaysISO(todayISO(), 15), designation: '', department: '', reports_to: '', create_login: false, email: cand.email || '', role: 'staff', temp_password: '' })} data-testid="hr-cand-hire"><UserPlus className="h-4 w-4" />Hire</Button>
            </div>
          )}
          {cand.stage === 'hired' && <p className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-900">Joins on <b>{fmtDate(cand.joining_date)}</b>{cand.user_id ? ', login created' : ', no login yet, an admin can add one under Users'}</p>}
          <Card title="Interviews" action={cand.stage !== 'hired' && <Button size="sm" variant="outline" className="h-8 gap-1" onClick={() => setIv({ at: `${addDaysISO(todayISO(), 1)}T11:00`, mode: 'in_person', interviewer_id: '', notes: '' })} data-testid="hr-iv-add"><Plus className="h-3.5 w-3.5" />Plan</Button>}>
            {(cand.interviews || []).length === 0 ? <p className="text-xs text-slate-400">None yet</p> : <ul className="space-y-2">{cand.interviews.map((i) => (
              <li key={i.id} className="rounded-lg border border-slate-200 p-2 text-sm">
                <p className="font-medium">{new Date(i.at).toLocaleString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}, {i.mode.replace('_', ' ')}</p>
                <p className="text-xs text-slate-500">{i.interviewer_name || 'Interviewer not set'}{i.notes ? `, ${i.notes}` : ''}</p>
                {i.result ? <Chip tone={i.result === 'passed' ? 'green' : i.result === 'failed' ? 'red' : 'slate'} className="mt-1">{i.result.replace('_', ' ')}</Chip> : (
                  <div className="mt-1 flex flex-wrap gap-1">{[['passed', 'Passed'], ['failed', 'Not good enough'], ['no_show', "Didn't come"]].map(([k, l]) => (
                    <Button key={k} size="sm" variant="outline" className="h-7 text-xs" disabled={busy} onClick={() => run(() => hrAPI.interviewResult(cand.id, i.id, { result: k }), 'Result saved')}>{l}</Button>))}</div>)}
              </li>))}</ul>}
          </Card>
          <Card title="History"><ul className="space-y-1 text-xs text-slate-600">{(cand.stage_history || []).slice().reverse().map((h, k) => <li key={k}>{fmtDate(h.at)}, {label(STAGES, h.stage)}, {h.by}{h.note ? `: ${h.note}` : ''}</li>)}</ul></Card>
        </div>
        <Dialog open={!!iv} onOpenChange={(o) => !o && setIv(null)}>
          <DialogContent className="max-w-sm" data-testid="hr-iv-dialog">
            <DialogHeader><DialogTitle>Plan an interview</DialogTitle><DialogDescription>The interviewer gets a note two hours before.</DialogDescription></DialogHeader>
            {iv && <div className="space-y-2">
              <Field label="When"><input type="datetime-local" value={iv.at} onChange={(e) => setIv({ ...iv, at: e.target.value })} className={inputCls} data-testid="hr-iv-at" /></Field>
              <Field label="How"><Select value={iv.mode} onValueChange={(v) => setIv({ ...iv, mode: v })}><SelectTrigger className="h-11"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="in_person">In person</SelectItem><SelectItem value="phone">Phone</SelectItem><SelectItem value="video">Video call</SelectItem></SelectContent></Select></Field>
              <Field label="Interviewer"><Pick value={iv.interviewer_id} onChange={(v) => setIv({ ...iv, interviewer_id: v })} options={people.map((p) => [p.id, p.name])} placeholder="Choose" testid="hr-iv-who" /></Field>
              <Field label="Note"><Input value={iv.notes} onChange={(e) => setIv({ ...iv, notes: e.target.value })} className="h-11" /></Field>
            </div>}
            <DialogFooter><Button variant="outline" onClick={() => setIv(null)}>Cancel</Button><Button disabled={busy || !iv?.at} className="bg-emerald-600 text-white" onClick={() => run(async () => { await hrAPI.addInterview(cand.id, { ...iv, interviewer_id: iv.interviewer_id || null }); setIv(null); }, 'Interview planned')} data-testid="hr-iv-save">Save</Button></DialogFooter>
          </DialogContent>
        </Dialog>
        <Dialog open={!!hire} onOpenChange={(o) => !o && setHire(null)}>
          <DialogContent className="max-h-[92vh] max-w-md overflow-y-auto" data-testid="hr-hire-dialog">
            <DialogHeader><DialogTitle>Hire {cand.name}</DialogTitle><DialogDescription>Their joining day goes on the calendar.</DialogDescription></DialogHeader>
            {hire && <div className="grid grid-cols-2 gap-2">
              <Field label="Joins on *"><input type="date" value={hire.joining_date} onChange={(e) => setHire({ ...hire, joining_date: e.target.value })} className={inputCls} data-testid="hr-hire-date" /></Field>
              <Field label="Designation"><Input value={hire.designation} onChange={(e) => setHire({ ...hire, designation: e.target.value })} className="h-11" /></Field>
              <Field label="Department"><Pick value={hire.department} onChange={(v) => setHire({ ...hire, department: v })} options={(settings?.departments || []).map((d) => [d, d])} placeholder="Not set" /></Field>
              <Field label="Reports to"><Pick value={hire.reports_to} onChange={(v) => setHire({ ...hire, reports_to: v })} options={people.map((p) => [p.id, p.name])} placeholder="Choose" /></Field>
              {isAdmin && <label className="col-span-2 flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-sm"><span>Create their login now</span><Switch checked={hire.create_login} onCheckedChange={(v) => setHire({ ...hire, create_login: v })} data-testid="hr-hire-login" /></label>}
              {hire.create_login && <>
                <Field label="Login email" className="col-span-2"><Input type="email" value={hire.email} onChange={(e) => setHire({ ...hire, email: e.target.value })} className="h-11" /></Field>
                <Field label="Role"><Select value={hire.role} onValueChange={(v) => setHire({ ...hire, role: v })}><SelectTrigger className="h-11"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="staff">Staff</SelectItem><SelectItem value="manager">Manager</SelectItem></SelectContent></Select></Field>
                <Field label="Temporary password" hint="8+ characters; they change it at first sign-in"><Input value={hire.temp_password} onChange={(e) => setHire({ ...hire, temp_password: e.target.value })} className="h-11" autoComplete="new-password" /></Field>
              </>}
            </div>}
            <DialogFooter><Button variant="outline" onClick={() => setHire(null)}>Cancel</Button><Button disabled={busy || !hire?.joining_date} className="bg-emerald-600 text-white" onClick={() => run(async () => { await hrAPI.hire(cand.id, { ...hire, reports_to: hire.reports_to || null }); setHire(null); }, 'Hired')} data-testid="hr-hire-save">Hire</Button></DialogFooter>
          </DialogContent>
        </Dialog>
      </SheetContent>
    </Sheet>
  );
}

export default function Hiring({ people, settings, canEdit }) {
  const [openings, setOpenings] = useState(null);
  const [cands, setCands] = useState([]);
  const [opening, setOpening] = useState('all');
  const [stage, setStage] = useState('open');
  const [openDlg, setOpenDlg] = useState(null);
  const [candDlg, setCandDlg] = useState(false);
  const [sel, setSel] = useState(null);
  const load = useCallback(() => {
    hrAPI.openings().then((r) => setOpenings(r.data)).catch(() => setOpenings([]));
    hrAPI.candidates({ ...(opening !== 'all' ? { opening_id: opening } : {}), ...(stage !== 'all' ? { stage } : {}) }).then((r) => setCands(r.data)).catch(() => setCands([]));
  }, [opening, stage]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (sel) setSel(cands.find((c) => c.id === sel.id) || null); }, [cands]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!openings) return <Loading />;
  return (
    <div className="space-y-4" data-testid="hr-hiring">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold text-slate-900">Openings</p>
        {canEdit && <Button variant="outline" className="h-9 gap-1" onClick={() => setOpenDlg({})} data-testid="hr-opening-new"><Plus className="h-4 w-4" />New opening</Button>}
      </div>
      {openings.length === 0 ? <Empty icon={Briefcase} title="No openings" text="Add the roles you are hiring for, then the candidates for each." /> : (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">{openings.map((o) => (
          <button key={o.id} type="button" onClick={() => setOpening(o.id)} className={`rounded-xl border bg-white p-3 text-left ${opening === o.id ? 'border-emerald-400 ring-1 ring-emerald-200' : 'border-slate-200'}`} data-testid={`hr-opening-${o.id}`}>
            <div className="flex items-center gap-2"><p className="font-medium text-slate-900">{o.title}</p><Chip tone={o.status === 'open' ? 'green' : 'slate'}>{o.status.replace('_', ' ')}</Chip></div>
            <p className="text-xs text-slate-500">{[o.department, `${o.filled || 0}/${o.positions} filled`, `${o.in_process} in process`].filter(Boolean).join(', ')}</p>
            {canEdit && <span role="button" tabIndex={0} onClick={(e) => { e.stopPropagation(); setOpenDlg(o); }} onKeyDown={(e) => { if (e.key === 'Enter') { e.stopPropagation(); setOpenDlg(o); } }} className="mt-1 inline-block text-xs text-slate-500 underline">Edit</span>}
          </button>))}</div>
      )}
      <div className="flex flex-wrap items-center gap-2 pt-2">
        <p className="mr-auto text-sm font-semibold text-slate-900">Candidates</p>
        <div className="w-48"><Select value={opening} onValueChange={setOpening}><SelectTrigger className="h-10 bg-white" aria-label="Opening" data-testid="hr-cand-filter-opening"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="all">All openings</SelectItem>{openings.map((o) => <SelectItem key={o.id} value={o.id}>{o.title}</SelectItem>)}</SelectContent></Select></div>
        <div className="w-44"><Select value={stage} onValueChange={setStage}><SelectTrigger className="h-10 bg-white" aria-label="Stage" data-testid="hr-cand-filter-stage"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="open">In process</SelectItem><SelectItem value="all">Everyone</SelectItem>{STAGES.map(([k, l]) => <SelectItem key={k} value={k}>{l}</SelectItem>)}</SelectContent></Select></div>
        {canEdit && <Button onClick={() => setCandDlg(true)} className="h-10 gap-1 bg-emerald-600 text-white hover:bg-emerald-700" data-testid="hr-cand-new"><UserPlus className="h-4 w-4" />Add candidate</Button>}
      </div>
      {cands.length === 0 ? <p className="rounded-xl border border-dashed border-slate-200 bg-white p-6 text-center text-sm text-slate-500">No candidates here</p> : (
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">{cands.map((c) => (
          <button key={c.id} type="button" onClick={() => setSel(c)} className="rounded-xl border border-slate-200 bg-white p-3 text-left hover:border-emerald-300" data-testid={`hr-cand-${c.id}`}>
            <div className="flex flex-wrap items-center gap-2"><p className="font-medium text-slate-900">{c.name}</p><Chip tone={STAGE_TONE[c.stage]}>{label(STAGES, c.stage)}</Chip>{c.rating && <Stars value={c.rating} />}</div>
            <p className="text-xs text-slate-500">{[c.opening_title, c.phone, c.experience_years != null && `${c.experience_years} yrs`, label(SOURCES, c.source)].filter(Boolean).join(', ')}</p>
            {(c.interviews || []).filter((i) => !i.result).slice(0, 1).map((i) => <p key={i.id} className="mt-1 text-xs text-violet-800"><CalendarClock className="mr-1 inline h-3.5 w-3.5" />Interview {new Date(i.at).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}</p>)}
          </button>))}</div>
      )}
      <OpeningDialog open={!!openDlg} initial={openDlg?.id ? openDlg : null} settings={settings} onOpenChange={(o) => !o && setOpenDlg(null)} onSaved={load} />
      <CandidateDialog open={candDlg} openings={openings} defaultOpening={opening !== 'all' ? opening : ''} onOpenChange={setCandDlg} onSaved={(c) => { load(); setSel(c); }} />
      <CandidateSheet cand={sel} people={people} settings={settings} onOpenChange={(o) => !o && setSel(null)} onChanged={load} />
    </div>
  );
}
