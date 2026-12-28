/* Check in, check out, and my own month. */
import { useCallback, useEffect, useState } from 'react';
import { Loader2, LogIn, LogOut } from 'lucide-react';
import { toast } from 'sonner';
import { attendanceAPI } from '../../utils/api';
import { getPosition } from '../../lib/geo';
import { dayLabel, localDate, timeOf } from '../../lib/format';
import { Button } from '../ui/button';
import { Card, Chip, Loading, errText, inputCls } from '../kit/PageBits';
import MyLeave from './MyLeave';
import { GpsLink, MonthNav, hm, monthOf } from './bits';

export default function MyDay() {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');
  const [now, setNow] = useState(Date.now());
  const [month, setMonth] = useState(monthOf());
  const [mine, setMine] = useState(null);
  const load = useCallback(() => { setFailed(false); attendanceAPI.today().then((r) => setData(r.data)).catch(() => setFailed(true)); }, []);
  const loadMonth = useCallback(() => attendanceAPI.myMonth(month).then((r) => setMine(r.data)).catch(() => setMine({ records: [] })), [month]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { loadMonth(); }, [loadMonth]);
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30000); return () => clearInterval(t); }, []);
  const rec = data?.record, open = rec && !rec.check_out, soFar = open ? Math.max(0, Math.floor((now - new Date(rec.check_in.at).getTime()) / 60000)) : null, overnight = open && rec.date !== data.date;
  const punch = async (kind) => {
    setBusy(true);
    try {
      const pos = await getPosition(), r = await (kind === 'in' ? attendanceAPI.checkIn : attendanceAPI.checkOut)({ ...pos, note });
      setData((d) => ({ ...d, record: r.data })); setNote(''); loadMonth();
      toast.success(kind === 'in' ? `Checked in at ${timeOf(r.data.check_in.at)}` : `Checked out. You worked ${hm(r.data.worked_minutes)}.`);
    } catch (e) { toast.error(e.response ? errText(e, 'Could not save') : e.message); } finally { setBusy(false); }
  };
  const Box = ({ label, value, punch: p, testid }) => <div className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">{label}</p><p className="font-semibold tabular-nums text-slate-900" data-testid={testid}>{value || 'Not yet'}</p><GpsLink punch={p} /></div>;
  return (
    <div className="space-y-4">
      <Card testid="attendance-card">
        <div className="flex items-start justify-between gap-3">
          <div><p className="text-sm text-slate-500">{dayLabel(localDate(), { long: true })}</p><p className="font-['Outfit'] text-3xl font-semibold tabular-nums text-slate-900" data-testid="attendance-clock">{new Date(now).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })}</p></div>
          {data && <Chip tone={!rec ? 'slate' : rec.check_out ? 'blue' : 'green'} testid="attendance-state">{!rec ? 'Not checked in' : rec.check_out ? 'Finished for today' : 'Working'}</Chip>}
        </div>
        {failed ? <div className="mt-4 text-sm text-slate-700">Could not load your day. <button type="button" className="min-h-[44px] font-medium text-emerald-700 underline" onClick={load}>Try again</button></div> : data === null ? <Loading /> : <>
          {rec && <div className="mt-4 grid grid-cols-3 gap-2 text-center"><Box label="Came in" value={timeOf(rec.check_in.at)} punch={rec.check_in} testid="attendance-in" /><Box label="Left" value={rec.check_out && timeOf(rec.check_out.at)} punch={rec.check_out} testid="attendance-out" /><Box label={rec.check_out ? 'Worked' : 'So far'} value={hm(rec.check_out ? rec.worked_minutes : soFar)} testid="attendance-hours" /></div>}
          {overnight && <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">You are still checked in from yesterday. Check out first.</p>}
          {!rec?.check_out && <div className="mt-4 space-y-3">
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} aria-label="Note" placeholder={rec ? 'Note, for example: left from the site' : 'Where are you working today?'} className={inputCls} data-testid="attendance-note" />
            <Button onClick={() => punch(rec ? 'out' : 'in')} disabled={busy} className={`h-14 w-full gap-2 text-base font-semibold text-white ${rec ? 'bg-slate-900 hover:bg-slate-800' : 'bg-emerald-600 hover:bg-emerald-700'}`} data-testid={rec ? 'check-out-btn' : 'check-in-btn'}>{busy ? <Loader2 className="h-5 w-5 animate-spin" /> : rec ? <LogOut className="h-5 w-5" /> : <LogIn className="h-5 w-5" />}{busy ? 'Getting your location' : rec ? 'Check out' : 'Check in'}</Button>
            <p className="text-center text-xs text-slate-500">Your location is saved with the time. Allow it when the phone asks.</p>
          </div>}
        </>}
      </Card>
      <MyLeave />
      <Card className="!px-0 !pb-0" testid="my-month-list">
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 pb-3"><div><h2 className="font-['Outfit'] text-base font-semibold text-slate-900">My month</h2>{mine && <p className="text-sm text-slate-600" data-testid="my-month-summary">{mine.days_present || 0} {mine.days_present === 1 ? 'day' : 'days'}{mine.worked_minutes ? `, ${hm(mine.worked_minutes)}` : ''}</p>}</div><MonthNav value={month} onChange={setMonth} testid="my-month" /></div>
        <ul className="divide-y divide-slate-100 border-t border-slate-100">
          {(mine?.records || []).length === 0 && <li className="px-4 py-6 text-center text-sm text-slate-500">No check-ins this month.</li>}
          {(mine?.records || []).map((r) => <li key={r.id} className="flex items-center justify-between gap-3 px-4 py-3 text-sm"><span className="font-medium text-slate-900">{dayLabel(r.date)}</span><span className="text-right tabular-nums text-slate-700">{timeOf(r.check_in?.at)} to {r.check_out ? timeOf(r.check_out.at) : <span className="text-amber-800">no check-out</span>}{r.worked_minutes != null && <span className="block text-xs text-slate-500">{hm(r.worked_minutes)}</span>}</span></li>)}
        </ul>
      </Card>
    </div>
  );
}
