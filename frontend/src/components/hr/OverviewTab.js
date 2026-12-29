/* HR at a glance: people, notice, open positions, interviews. */
import { useCallback, useEffect, useState } from 'react';
import { ArrowLeftRight, Briefcase, LogOut, Users } from 'lucide-react';
import { hrAPI } from '../../utils/api';
import { useLiveRefresh } from '../../lib/liveSync';
import { Card, Chip, Empty, Loading, Tile, Tiles, fmtDate } from '../kit/PageBits';
import { EXIT_TYPES, REASONS, label } from './hrBits';

export default function Overview({ onTab }) {
  const [d, setD] = useState(null);
  const load = useCallback(() => hrAPI.overview().then((r) => setD(r.data)).catch(() => setD(false)), []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['hr'], load);
  if (d === null) return <Loading />;
  if (!d) return <Empty title="Could not load HR numbers" />;
  const depts = Object.entries(d.by_department || {});
  const max = Math.max(1, ...depts.map(([, n]) => n));
  return (
    <div className="space-y-4" data-testid="hr-overview">
      <Tiles>
        <Tile label="People" value={d.headcount} sub={`${d.joined_this_month} joined this month, ${d.left_12m} left in a year (${d.attrition_pct}%)`} icon={Users} testid="hr-kpi-headcount" onClick={() => onTab('people')} />
        <Tile label="On notice" value={d.on_notice.length} sub={d.on_notice[0] ? `next: ${d.on_notice[0].name}, ${fmtDate(d.on_notice[0].last_working_day)}` : 'nobody'} icon={LogOut} tone={d.on_notice.length ? 'warn' : undefined} />
        <Tile label="Open positions" value={d.open_positions} sub={`${Object.values(d.pipeline).reduce((a, b) => a + b, 0)} candidates in process`} icon={Briefcase} onClick={() => onTab('hiring')} />
        <Tile label="Covering today" value={d.covers_today.length} sub={d.covers_today.length ? `${d.covers_today.map((c) => c.absent).slice(0, 2).join(', ')} away` : 'everyone is in'} icon={ArrowLeftRight} onClick={() => onTab('cover')} />
      </Tiles>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <Card title="People by department" testid="hr-by-dept">
          <ul className="space-y-2">{depts.map(([k, n]) => (
            <li key={k}><div className="flex justify-between text-xs"><span className="text-slate-700">{k}</span><span className="tabular-nums text-slate-900">{n}</span></div>
              <div className="mt-1 h-2 rounded-full bg-slate-100"><div className="h-2 rounded-full" style={{ width: `${(n / max) * 100}%`, background: '#2a78d6' }} /></div></li>))}</ul>
          {depts.some(([k]) => k === 'Not set') && <button type="button" onClick={() => onTab('people')} className="mt-2 text-xs text-emerald-700 underline">Set departments in People</button>}
        </Card>
        <Card title="Covering today" sub="Who is away and who is doing their work">
          {d.covers_today.length === 0 ? <p className="py-4 text-center text-xs text-slate-400">Everyone is in</p> : <ul className="space-y-1.5 text-sm">{d.covers_today.map((c, i) => (
            <li key={i}><b>{c.cover}</b> for {c.absent} <span className="text-xs text-slate-500">, {label(REASONS, c.reason)} until {fmtDate(c.until, { day: 'numeric', month: 'short' })}</span></li>))}</ul>}
        </Card>
        <Card title="Interviews this week">
          {d.interviews_week.length === 0 ? <p className="py-4 text-center text-xs text-slate-400">None planned</p> : <ul className="space-y-1.5 text-sm">{d.interviews_week.map((i, k) => (
            <li key={k}><b>{i.candidate}</b><span className="text-xs text-slate-500">, {new Date(i.at).toLocaleString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}, {i.interviewer || 'interviewer not set'}</span></li>))}</ul>}
        </Card>
      </div>
      {d.on_notice.length > 0 && (
        <Card title="Serving notice">
          <ul className="divide-y divide-slate-100 text-sm">{d.on_notice.map((e) => (
            <li key={e.id} className="flex items-center justify-between gap-2 py-1.5"><span><b>{e.name}</b><span className="text-xs text-slate-500">, {label(EXIT_TYPES, e.type)}</span></span><Chip tone={e.days_left <= 7 ? 'amber' : 'slate'}>Last day {fmtDate(e.last_working_day)}, {e.days_left} days</Chip></li>))}</ul>
        </Card>
      )}
    </div>
  );
}
