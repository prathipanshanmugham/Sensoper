/* Asking for my own leave, and what was answered. */
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { hrAPI } from '../../utils/api';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import { Card, Chip, Field, box, errText, inputCls, todayISO } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { confirmAction } from '../kit/confirm';
import { Choice, Group } from '../accounts/bits';
import { STATE, WHY, span, whyLabel } from '../hr/LeaveTab';

export default function MyLeave() {
  const [rows, setRows] = useState([]);
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => hrAPI.covers({ mine: true }).then((r) => setRows(r.data || [])).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['hr', 'approvals'], load);
  const set = (k) => (e) => { const v = e?.target ? e.target.value : e; setF((x) => ({ ...x, [k]: v, ...(k === 'start_date' && v > x.end_date ? { end_date: v } : {}) })); };
  const ask = async () => { if (!f.start_date || !f.end_date) { toast.error('Choose the days'); return; } setBusy(true); try { const r = await hrAPI.askLeave({ ...f, notes: f.notes.trim() || null }); toast.success(r.data.status === 'asked' ? 'Asked. You get a note when it is decided.' : 'Saved'); setF(null); load(); } catch (e) { toast.error(errText(e, 'Could not ask')); } finally { setBusy(false); } };
  const back = async (c) => { if (!await confirmAction({ title: `Take back your leave, ${span(c)}?`, confirmLabel: 'Take it back', cancelLabel: 'Keep it' })) return; try { await hrAPI.takeBackLeave(c.id); load(); } catch (e) { toast.error(errText(e, 'Could not take it back')); } };
  const today = todayISO(), shown = rows.filter((c) => c.end_date >= today || c.status === 'asked' || c.status === 'refused').slice(0, 6);
  return (
    <Card title="My leave" action={<Button variant="outline" className="h-11" onClick={() => setF({ start_date: today, end_date: today, reason: 'leave', notes: '' })} data-testid="ask-leave">Ask for leave</Button>} testid="my-leave">
      {shown.length === 0 ? <p className="text-sm text-slate-500">No leave planned.</p> : <ul className="divide-y divide-slate-100">{shown.map((c) => { const [l, t] = STATE[c.status] || STATE.planned; return <li key={c.id} className="flex items-center gap-3 py-2 text-sm"><span className="min-w-0 flex-1 text-slate-900">{span(c)}<span className="block text-xs text-slate-500">{[whyLabel(c.reason), c.cover_name && `${c.cover_name} covers`, c.refused_why].filter(Boolean).join(', ')}</span></span><Chip tone={t}>{l}</Chip>{(c.status === 'asked' || (c.status === 'planned' && c.start_date > today)) && <button type="button" className="min-h-[44px] text-sm font-medium text-slate-600 underline" onClick={() => back(c)}>Take back</button>}</li>; })}</ul>}
      <FormDialog open={!!f} onClose={() => setF(null)} title="Ask for leave" text="Your manager says yes or no. Until then it isn’t leave." save="Ask" busy={busy} onSave={ask} testid="leave">{f && <>
        <div className="grid grid-cols-2 gap-3"><Field label="From"><input type="date" value={f.start_date} onChange={set('start_date')} className={inputCls} data-testid="leave-from" /></Field><Field label="Until"><input type="date" min={f.start_date} value={f.end_date} onChange={set('end_date')} className={inputCls} data-testid="leave-to" /></Field></div>
        <Group label="Why?"><Choice options={WHY.filter(([k]) => k !== 'field_work')} value={f.reason} onChange={set('reason')} testid="leave-why" label="Why?" /></Group>
        <Field label="Note for your manager"><textarea rows={2} value={f.notes} onChange={set('notes')} placeholder="Work to hand over, or anything they should know" className={box('h-auto py-2')} data-testid="leave-notes" /></Field></>}</FormDialog>
    </Card>
  );
}
