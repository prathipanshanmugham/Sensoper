/* Shifts, and who works which one this week. */
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Check, ChevronLeft, ChevronRight, Copy, Loader2, Plus } from 'lucide-react';
import { hrAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../ui/select';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Card, Empty, Field, Loading, addDaysISO, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { REASONS, label } from './hrBits';

function ShiftDialog({ open, initial, onOpenChange, onSaved }) {
  const [f, setF] = useState(null);
  useEffect(() => { if (open) setF(initial || { name: '', start: '09:00', end: '18:00', break_minutes: 60, color: '', active: true }); }, [open, initial]);
  if (!f) return null;
  const save = async () => {
    try { if (f.id) await hrAPI.updateShift(f.id, { ...f, break_minutes: Number(f.break_minutes) || 0, color: f.color || null }); else await hrAPI.addShift({ ...f, break_minutes: Number(f.break_minutes) || 0, color: f.color || null }); onSaved(); onOpenChange(false); }
    catch (e) { toast.error(errText(e)); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm" data-testid="hr-shift-dialog">
        <DialogHeader><DialogTitle>{f.id ? 'Edit shift' : 'New shift'}</DialogTitle></DialogHeader>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Name *" className="col-span-2"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="General, Early, Site…" className="h-11" data-testid="hr-shift-name" /></Field>
          <Field label="Starts"><input type="time" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} className={inputCls} data-testid="hr-shift-start" /></Field>
          <Field label="Ends"><input type="time" value={f.end} onChange={(e) => setF({ ...f, end: e.target.value })} className={inputCls} /></Field>
          <Field label="Break (minutes)" className="col-span-2"><Input type="number" inputMode="numeric" value={f.break_minutes} onChange={(e) => setF({ ...f, break_minutes: e.target.value })} className="h-11" /></Field>
        </div>
        <DialogFooter><Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={!f.name.trim()} className="bg-emerald-600 text-white" data-testid="hr-shift-save">Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function Shifts({ shifts, canEdit, reloadShifts }) {
  const [week, setWeek] = useState(todayISO());
  const [ros, setRos] = useState(null);
  const [edits, setEdits] = useState({});
  const [dlg, setDlg] = useState(null);
  const [saving, setSaving] = useState(false);
  const [day, setDay] = useState(null);
  const load = useCallback(() => hrAPI.roster(week).then((r) => { setRos(r.data); setEdits({}); }).catch(() => setRos(false)), [week]);
  useEffect(() => { load(); }, [load]);
  const n = Object.keys(edits).length;
  const save = async () => {
    setSaving(true);
    try { await hrAPI.saveRoster(Object.entries(edits).map(([k, v]) => { const [user_id, date] = k.split('|'); return { user_id, date, shift_id: v === 'default' ? null : v }; })); toast.success('Roster saved'); load(); }
    catch (e) { toast.error(errText(e)); } finally { setSaving(false); }
  };
  const copy = async () => {
    const next = addDaysISO(ros.days[0], 7);
    try { const r = await hrAPI.copyWeek(ros.days[0], next); toast.success(`Copied ${r.data.copied} entries to next week`); } catch (e) { toast.error(errText(e)); }
  };
  if (ros === null) return <Loading />;
  if (!ros) return <Empty title="Could not load the roster" />;
  const t = todayISO();
  const shownDay = day && ros.days.includes(day) ? day : (ros.days.includes(t) ? t : ros.days[0]);
  const cellBody = (p, c) => {
    const key = `${p.id}|${c.date}`;
    const val = edits[key] ?? (c.set ? (c.shift_id || 'default') : 'default');
    return (
      <>
        {canEdit ? (
          <Select value={val} onValueChange={(v) => setEdits((e) => ({ ...e, [key]: v }))}>
            <SelectTrigger className="h-9 text-xs sm:h-8" aria-label={`${p.name} on ${c.date}`}><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value="default">{!c.set && c.off ? (c.holiday ? `Holiday, ${c.holiday}` : 'Weekly day off') : p.default_shift_id ? `Usual (${(shifts.find((s) => s.id === p.default_shift_id) || {}).name || 'shift'})` : 'No shift'}</SelectItem>
              {shifts.map((s) => <SelectItem key={s.id} value={s.id}>{s.name} {s.start}</SelectItem>)}<SelectItem value="off">Day off</SelectItem></SelectContent>
          </Select>
        ) : <span className="text-xs">{c.off ? 'Day off' : c.shift_name || '—'}</span>}
        <span className="mt-0.5 block text-[10px] leading-tight">
          {c.away && <span className="block text-amber-900">Away, {c.away.cover ? `${c.away.cover} covers` : label(REASONS, c.away.reason)}</span>}
          {c.covering_for && <span className="block text-violet-800">Covers {c.covering_for}</span>}
          {c.check_in && <span className={c.late_minutes ? 'font-semibold text-rose-700' : 'text-slate-500'}>In {new Date(c.check_in).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })}{c.late_minutes ? `, ${c.late_minutes} min late` : ''}</span>}
          {c.missing && <span className="text-rose-700">No check-in</span>}
        </span>
      </>
    );
  };
  return (
    <div className="space-y-3" data-testid="hr-shifts">
      <Card title="Shifts" action={canEdit && <Button size="sm" variant="outline" className="h-8 gap-1" onClick={() => setDlg({})} data-testid="hr-shift-new"><Plus className="h-3.5 w-3.5" />New shift</Button>}>
        {shifts.length === 0 ? <p className="text-xs text-slate-500">No shifts yet. Add one, for example General, 09:00 to 18:00, then set each person’s usual shift under People.</p> : (
          <div className="flex flex-wrap gap-2">{shifts.map((s) => <button key={s.id} type="button" disabled={!canEdit} onClick={() => setDlg(s)} className="rounded-lg border border-slate-200 px-3 py-1.5 text-left text-sm hover:border-emerald-300"><b>{s.name}</b> <span className="text-xs text-slate-500">{s.start}–{s.end}{s.overnight ? ' (next day)' : ''}</span></button>)}</div>)}
      </Card>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" size="icon" onClick={() => setWeek(addDaysISO(ros.days[0], -7))} aria-label="Previous week"><ChevronLeft className="h-5 w-5" /></Button>
        <p className="font-medium text-slate-900" data-testid="hr-week-label">{fmtDate(ros.days[0], { day: 'numeric', month: 'short' })} – {fmtDate(ros.days[6])}</p>
        <Button variant="ghost" size="icon" onClick={() => setWeek(addDaysISO(ros.days[0], 7))} aria-label="Next week"><ChevronRight className="h-5 w-5" /></Button>
        <div className="ml-auto flex gap-2">
          {canEdit && <Button variant="outline" className="h-9 gap-1" onClick={copy} data-testid="hr-week-copy"><Copy className="h-4 w-4" />Copy to next week</Button>}
          {canEdit && n > 0 && <Button className="h-9 gap-1 bg-emerald-600 text-white" onClick={save} disabled={saving} data-testid="hr-roster-save">{saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}Save {n} change{n === 1 ? '' : 's'}</Button>}
        </div>
      </div>
      <div className="space-y-2 sm:hidden" data-testid="hr-roster-phone">
        <div className="grid grid-cols-7 gap-1">{ros.days.map((d) => {
          const dt = new Date(`${d}T00:00:00`);
          return (
            <button key={d} type="button" onClick={() => setDay(d)} aria-pressed={d === shownDay}
              className={`rounded-lg border py-1.5 text-center ${d === shownDay ? 'border-emerald-500 bg-emerald-50 text-emerald-800' : 'border-slate-200 bg-white text-slate-600'}`}>
              <span className="block text-[11px]">{dt.toLocaleDateString('en-IN', { weekday: 'short' })}</span>
              <b className={`block text-sm ${d === t ? 'underline decoration-2 underline-offset-2' : ''}`}>{dt.getDate()}</b>
            </button>);
        })}</div>
        <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">{ros.people.map((p) => {
          const c = p.cells.find((x) => x.date === shownDay);
          if (!c) return null;
          return (
            <li key={p.id} className={`flex items-start gap-3 p-3 ${c.away ? 'bg-amber-50' : ''}`}>
              <div className="min-w-0 flex-1"><span className="block font-medium text-slate-900">{p.name}</span><span className="text-[11px] text-slate-500">{p.designation || p.department || ''}</span></div>
              <div className="w-40 shrink-0">{cellBody(p, c)}</div>
            </li>);
        })}</ul>
      </div>
      <div className="hidden overflow-x-auto rounded-xl border border-slate-200 bg-white sm:block" data-testid="hr-roster">
        <table className="w-full min-w-[860px] text-sm">
          <thead className="bg-slate-50 text-xs text-slate-500"><tr><th className="sticky left-0 z-10 bg-slate-50 p-2 text-left font-medium">Person</th>
            {ros.days.map((d) => <th key={d} className={`p-2 text-left font-medium ${d === t ? 'text-emerald-700' : ''}`}>{new Date(`${d}T00:00:00`).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric' })}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">{ros.people.map((p) => (
            <tr key={p.id}>
              <td className="sticky left-0 z-10 bg-white p-2"><span className="block font-medium text-slate-900">{p.name}</span><span className="text-[11px] text-slate-500">{p.designation || p.department || ''}</span></td>
              {p.cells.map((c) => (
                <td key={c.date} className={`min-w-[7.5rem] p-1.5 align-top ${c.away ? 'bg-amber-50' : ''}`}>{cellBody(p, c)}</td>
              ))}
            </tr>))}</tbody>
        </table>
      </div>
      <p className="text-[11px] text-slate-500">Late means more than {ros.grace_minutes} minutes after the shift starts. Usual shifts are set under People; Sundays and holidays are free unless you give a shift here.</p>
      <ShiftDialog open={!!dlg} initial={dlg?.id ? dlg : null} onOpenChange={(o) => !o && setDlg(null)} onSaved={() => { reloadShifts(); load(); }} />
    </div>
  );
}
