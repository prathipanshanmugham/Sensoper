/* Who is in on a day. A forgotten check-in or check-out is put right here. */
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { attendanceAPI } from '../../utils/api';
import { dayLabel, localDate, timeOf } from '../../lib/format';
import { useLiveRefresh } from '../../lib/liveSync';
import { DateNav } from '../FormBits';
import { Card, Chip, Field, Loading, PillTabs, errText, inputCls } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { GpsLink, STATE, hm } from './bits';

const hhmm = (iso) => { if (!iso) return ''; const d = new Date(iso); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };

function Correct({ row, date, onClose, onSaved }) {
  const rec = row?.record;
  const [f, setF] = useState({ in: '', out: '', note: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (row) setF({ in: hhmm(row.record?.check_in?.at), out: hhmm(row.record?.check_out?.at), note: '' }); }, [row]);
  const set = (k) => (e) => { const v = e.target.value; setF((x) => ({ ...x, [k]: v })); };
  const save = async () => {
    if (!f.in) { toast.error('Enter when they came in'); return; }
    if (!f.note.trim()) { toast.error('Say why'); return; }
    setBusy(true);
    try {
      const body = { check_in_at: f.in, check_out_at: f.out || null, note: f.note.trim() };
      await (rec ? attendanceAPI.correct(rec.id, body) : attendanceAPI.addMissed({ ...body, user_id: row.id, date }));
      toast.success('Saved'); onSaved(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={!!row} onClose={onClose} title={rec ? 'Correct the times' : 'Add a day they worked'} text={row ? `${row.name}, ${dayLabel(date, { long: true })}` : ''} busy={busy} onSave={save} testid="fix">
      <div className="grid grid-cols-2 gap-3"><Field label="Came in *"><input type="time" value={f.in} onChange={set('in')} className={inputCls} data-testid="fix-in" /></Field><Field label="Left" hint="After midnight counts as the next day"><input type="time" value={f.out} onChange={set('out')} className={inputCls} data-testid="fix-out" /></Field></div>
      <Field label="Why? *" hint="Your name is saved with the change."><input value={f.note} onChange={set('note')} placeholder="Forgot to check out" className={inputCls} data-testid="fix-note" /></Field>
      {rec?.corrections?.length > 0 && <ul className="space-y-1 border-t border-slate-100 pt-3 text-xs text-slate-600">{rec.corrections.map((c, i) => <li key={i}>{[c.by, c.note, timeOf(c.at)].filter(Boolean).join(', ')}</li>)}</ul>}
    </FormDialog>
  );
}

export default function TeamDay() {
  const [date, setDate] = useState(localDate());
  const [data, setData] = useState(null);
  const [fix, setFix] = useState(null);
  const [filter, setFilter] = useState('all');
  const load = useCallback(() => attendanceAPI.team(date).then((r) => setData(r.data)).catch((e) => toast.error(errText(e, 'Could not load the team'))), [date]);
  useEffect(() => { setData(null); load(); }, [load]);
  useLiveRefresh(['attendance'], load);
  const s = data?.summary, rows = (data?.rows || []).filter((r) => filter === 'all' || (filter === 'in' ? r.record : filter === 'out' ? r.status === 'absent' : ['leave', 'duty', 'off'].includes(r.status) && !r.record));
  return (
    <div className="space-y-4">
      <DateNav value={date} onChange={setDate} testid="team-date" />
      {!data ? <Loading /> : <>
        {(data.holiday || data.day_off) && <p className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700" data-testid="team-holiday">{data.holiday ? `Holiday: ${data.holiday}` : 'Weekly day off'}</p>}
        <PillTabs tabs={[['all', `Everyone (${s.people})`], ['in', `Came in (${s.present})`], ['out', `Not in (${s.absent})`], ['away', `Leave or day off (${s.away + s.off})`]]} value={filter} onChange={setFilter} label="Show" testid="team-filter" />
        <Card className="!p-0"><ul className="divide-y divide-slate-100" data-testid="team-list">
          {rows.length === 0 && <li className="px-4 py-6 text-center text-sm text-slate-500">Nobody here.</li>}
          {rows.map((r) => { const [label, tone] = STATE[r.status] || STATE.absent; return (
            <li key={r.id} className="flex items-center gap-3 px-4 py-2" data-testid={`team-row-${r.id}`}>
              <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium text-slate-900">{r.name}</p>{r.record ? <p className="flex flex-wrap items-center gap-x-1.5 text-xs tabular-nums text-slate-600">{timeOf(r.record.check_in?.at)} <GpsLink punch={r.record.check_in} />{r.record.check_out ? <>to {timeOf(r.record.check_out.at)} <GpsLink punch={r.record.check_out} />, {hm(r.record.worked_minutes)}</> : date < localDate() ? <span className="text-amber-800">no check-out</span> : null}</p> : null}</div>
              <Chip tone={tone}>{label}</Chip>
              <button type="button" onClick={() => setFix(r)} className="min-h-[44px] shrink-0 px-1 text-sm font-medium text-emerald-700 underline" aria-label={`${r.record ? 'Correct' : 'Add a day for'} ${r.name}`} data-testid={`fix-${r.id}`}>{r.record ? 'Correct' : 'Add'}</button>
            </li>); })}
        </ul></Card>
      </>}
      <Correct row={fix} date={date} onClose={() => setFix(null)} onSaved={load} />
    </div>
  );
}
