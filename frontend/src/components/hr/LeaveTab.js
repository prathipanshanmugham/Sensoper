/* Who is away, who does their work meanwhile, and the leave people asked for. */
import { useCallback, useEffect, useState } from 'react';
import { CalendarOff, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { hrAPI, inboxAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import { Card, Chip, Empty, Field, Loading, box, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { FormSheet } from '../kit/FormDialog';
import { askReason, confirmAction } from '../kit/confirm';
import { Choice, Group } from '../accounts/bits';

export const WHY = [['leave', 'Leave'], ['sick', 'Sick'], ['training', 'Training'], ['field_work', 'Work outside'], ['other', 'Something else']];
export const whyLabel = (k) => (WHY.find(([v]) => v === k) || [k, 'Away'])[1];
const day = (d) => fmtDate(d, { day: 'numeric', month: 'short' });
export const span = (c) => (c.start_date === c.end_date ? day(c.start_date) : `${day(c.start_date)} to ${day(c.end_date)}`);
export const STATE = { asked: ['Waiting for a yes', 'amber'], planned: ['Agreed', 'green'], refused: ['Not agreed', 'red'], cancelled: ['Taken back', 'slate'] };

function AwayForm({ row, people, onClose, onDone }) {
  const [f, setF] = useState(null);
  const [free, setFree] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setF(row ? { absent_user_id: '', cover_user_id: '', start_date: todayISO(), end_date: todayISO(), reason: 'leave', handover_notes: '', ...Object.fromEntries(['absent_user_id', 'cover_user_id', 'start_date', 'end_date', 'reason', 'handover_notes'].filter((k) => row[k]).map((k) => [k, row[k]])) } : null); }, [row]);
  const who = f?.absent_user_id, a = f?.start_date, b = f?.end_date;
  useEffect(() => { if (!who || !a || !b || b < a) { setFree([]); return; } hrAPI.suggestCover({ user_id: who, start: a, end: b }).then((r) => setFree(r.data || [])).catch(() => setFree([])); }, [who, a, b]);
  if (!row || !f) return null;
  const set = (k) => (e) => { const v = e?.target ? e.target.value : e; setF((x) => ({ ...x, [k]: v, ...(k === 'start_date' && v > x.end_date ? { end_date: v } : {}), ...(k === 'absent_user_id' ? { cover_user_id: '' } : {}) })); };
  const save = async () => {
    if (!f.absent_user_id) { toast.error('Say who is away'); return; }
    setBusy(true);
    try { const body = { ...f, cover_user_id: f.cover_user_id || null, shift_id: row.shift_id || null }; await (row.id ? hrAPI.updateCover(row.id, body) : hrAPI.addCover(body)); toast.success(f.cover_user_id ? 'Saved. The person covering gets a note.' : 'Saved'); onDone(); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const cancel = async () => { if (!await confirmAction({ title: `Cancel ${row.absent_name}’s time off?`, message: 'It no longer counts as leave.', confirmLabel: 'Cancel it', cancelLabel: 'Keep it', tone: 'danger' })) return; try { await hrAPI.cancelCover(row.id); toast.success('Cancelled'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not cancel it')); } };
  const others = people.filter((p) => p.id !== f.absent_user_id && !free.some((x) => x.id === p.id));
  return (
    <FormSheet open onClose={onClose} title={row.id ? `${row.absent_name}, ${span(row)}` : 'Someone is away'} busy={busy} onSave={save} testid="hr-cover">
      <Field label="Who? *"><select value={f.absent_user_id} onChange={set('absent_user_id')} disabled={!!row.id} className={inputCls} data-testid="hr-cover-absent"><option value="">Choose</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}{row.id && !people.some((p) => p.id === f.absent_user_id) && <option value={f.absent_user_id}>{row.absent_name}</option>}</select></Field>
      <div className="grid grid-cols-2 gap-3"><Field label="From"><input type="date" value={f.start_date} onChange={set('start_date')} className={inputCls} data-testid="hr-cover-from" /></Field><Field label="Until"><input type="date" min={f.start_date} value={f.end_date} onChange={set('end_date')} className={inputCls} data-testid="hr-cover-to" /></Field></div>
      <Group label="Why?" hint={['training', 'field_work'].includes(f.reason) ? 'Counts as a working day.' : 'Counts as a day off in attendance and pay.'}><Choice options={WHY} value={f.reason} onChange={set('reason')} testid="hr-cover-why" label="Why?" /></Group>
      <Field label="Who does their work?" hint="They get a note with what you write below."><select value={f.cover_user_id} onChange={set('cover_user_id')} className={inputCls} data-testid="hr-cover-who"><option value="">Nobody</option>{free.length > 0 && <optgroup label="Free on those days">{free.map((p) => <option key={p.id} value={p.id}>{p.name}{p.same_department ? ', same team' : p.same_branch ? ', same branch' : ''}</option>)}</optgroup>}{others.length > 0 && <optgroup label={free.length ? 'Others' : 'People'}>{others.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</optgroup>}</select></Field>
      <Field label="Open work to hand over"><textarea rows={3} value={f.handover_notes} onChange={set('handover_notes')} placeholder="Jobs in hand, customers to call, keys" className={box('h-auto py-2')} data-testid="hr-cover-notes" /></Field>
      {row.id && <button type="button" className="min-h-[44px] text-sm font-medium text-rose-700 underline" onClick={cancel} data-testid="hr-cover-cancel">Cancel this time off</button>}
    </FormSheet>
  );
}

export default function LeaveTab({ people, canEdit }) {
  const { user, isAdmin, isManager } = useAuth();
  const [rows, setRows] = useState(null);
  const [open, setOpen] = useState(null);
  const load = useCallback(() => hrAPI.covers().then((r) => setRows(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the leave')); setRows((x) => x || []); }), []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['hr', 'approvals'], load);
  if (!rows) return <Loading />;
  const today = todayISO(), asked = rows.filter((c) => c.status === 'asked'), agreed = rows.filter((c) => c.status === 'planned'), now = agreed.filter((c) => c.end_date >= today), past = agreed.filter((c) => c.end_date < today).reverse();
  const decide = async (c, yes) => {
    let reason; if (!yes) { reason = await askReason({ title: `Say no to ${c.absent_name}?`, message: span(c), label: 'Why?', confirmLabel: 'Say no' }); if (reason === null) return; }
    try { await (yes ? inboxAPI.approve('leave', c.id) : inboxAPI.reject('leave', c.id, reason)); toast.success(yes ? 'Agreed. They get a note.' : 'They get a note with your reason.'); load(); } catch (e) { toast.error(errText(e, 'Could not save')); }
  };
  const Row = ({ c }) => <li><button type="button" disabled={!canEdit} onClick={() => setOpen(c)} className="flex w-full items-center gap-3 px-4 py-3 text-left enabled:hover:bg-slate-50" data-testid={`hr-cover-${c.id}`}><span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">{c.absent_name}</span><span className="block text-xs text-slate-500">{[span(c), c.days > 1 && `${c.days} days`, whyLabel(c.reason).toLowerCase(), c.cover_name && `${c.cover_name} covers`].filter(Boolean).join(', ')}</span></span>{c.today && <Chip tone="green">Away today</Chip>}</button></li>;
  const add = canEdit && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setOpen({})} data-testid="hr-cover-new"><Plus className="mr-1.5 h-4 w-4" />Someone is away</Button>;
  return (
    <div className="space-y-4" data-testid="hr-cover">
      {asked.length > 0 && <Card title="Asked for" className="!px-0 !pb-0 [&>div:first-child]:px-4"><ul className="divide-y divide-slate-100">{asked.map((c) => { const own = c.absent_user_id === user?.id && !isAdmin; return <li key={c.id} className="px-4 py-3" data-testid={`leave-asked-${c.id}`}><p className="text-sm font-medium text-slate-900">{c.absent_name}, {span(c)}</p><p className="text-xs text-slate-600">{[c.days > 1 && `${c.days} days`, whyLabel(c.reason).toLowerCase(), c.handover_notes].filter(Boolean).join(', ')}</p>{(isAdmin || isManager) && !own && <div className="mt-2 flex gap-2"><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => decide(c, true)} data-testid="leave-yes">Agree</Button><Button variant="outline" className="h-11" onClick={() => decide(c, false)} data-testid="leave-no">Say no</Button></div>}</li>; })}</ul></Card>}
      {(now.length > 0 || past.length > 0) && add}
      {now.length === 0 && past.length === 0 && asked.length === 0 ? <Empty icon={CalendarOff} title="Nobody is away" text="People ask for leave on their Attendance page. You can also enter it here, and choose who does their work.">{add}</Empty> : <>
        {now.length > 0 && <Card title="Now and coming" className="!px-0 !pb-0 [&>div:first-child]:px-4"><ul className="divide-y divide-slate-100">{now.map((c) => <Row key={c.id} c={c} />)}</ul></Card>}
        {past.length > 0 && <Card title="Last 30 days" className="!px-0 !pb-0 [&>div:first-child]:px-4"><ul className="divide-y divide-slate-100">{past.map((c) => <Row key={c.id} c={c} />)}</ul></Card>}</>}
      <AwayForm row={open} people={people} onClose={() => setOpen(null)} onDone={load} />
    </div>
  );
}
