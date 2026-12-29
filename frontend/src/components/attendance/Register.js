/* The month at a glance: everyone's days, and the Excel file for the accountant. */
import { useCallback, useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { toast } from 'sonner';
import { attendanceAPI } from '../../utils/api';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import Can from '../Can';
import { Card, Empty, Loading, errText } from '../kit/PageBits';
import { CELL, MonthNav, hm, monthLabel, monthOf } from './bits';

const days = (n) => `${n} ${n === 1 ? 'day' : 'days'}`;

export default function Register() {
  const [month, setMonth] = useState(monthOf());
  const [data, setData] = useState(null);
  const [openId, setOpenId] = useState('');
  const load = useCallback(() => attendanceAPI.register(month).then((r) => setData(r.data)).catch((e) => toast.error(errText(e, 'Could not load the register'))), [month]);
  useEffect(() => { setData(null); load(); }, [load]);
  useLiveRefresh(['attendance'], load);
  const download = async () => {
    try {
      const XLSX = await import('xlsx'), wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([[`Attendance, ${monthLabel(month)}`], [], ['Name', ...data.days.map((d) => Number(d.slice(8))), 'Days', 'Half days', 'Absent', 'Hours'],
        ...data.rows.map((r) => [r.name, ...r.cells, r.present, r.half_days, r.absent, +(r.worked_minutes / 60).toFixed(1)]), [], ...Object.entries(data.legend).map(([k, v]) => [k, v])]), 'Register');
      XLSX.writeFile(wb, `Attendance_${month}.xlsx`);
    } catch { toast.error('Could not make the file'); }
  };
  const cell = (c) => <span title={data.legend[c]} className={`inline-flex h-7 min-w-[28px] items-center justify-center rounded px-1 text-[11px] font-semibold ${CELL[c] || ''}`}>{c}</span>;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><MonthNav value={month} onChange={setMonth} testid="register-month" /><Can module="module_attendance" action="export"><Button variant="outline" onClick={download} disabled={!data?.rows.length} className="h-11" data-testid="register-download"><Download className="mr-1.5 h-4 w-4" />Excel</Button></Can></div>
      {!data ? <Loading /> : data.rows.length === 0 ? <Empty title="Nobody to show yet" /> : <>
        {/* on a phone: one line each, the days open on a tap */}
        <Card className="!p-0 md:hidden"><ul className="divide-y divide-slate-100">{data.rows.map((r) => <li key={r.id}>
          <button type="button" aria-expanded={openId === r.id} onClick={() => setOpenId((x) => (x === r.id ? '' : r.id))} className="flex min-h-[56px] w-full items-center justify-between gap-3 px-4 py-2 text-left"><span className="min-w-0 truncate text-sm font-medium text-slate-900">{r.name}</span><span className="shrink-0 text-right text-sm tabular-nums text-slate-900">{days(r.present + r.half_days / 2)}<span className={`block text-xs ${r.absent ? 'text-rose-700' : 'text-slate-500'}`}>{r.absent ? `${days(r.absent)} absent` : hm(r.worked_minutes) || 'No hours yet'}</span></span></button>
          {openId === r.id && <div className="grid grid-cols-7 gap-1 px-4 pb-4">{data.days.map((d, i) => <span key={d} className="text-center text-[11px] text-slate-500">{Number(d.slice(8))}<span className="block">{cell(r.cells[i])}</span></span>)}</div>}
        </li>)}</ul></Card>
        <div className="hidden overflow-x-auto rounded-xl border border-slate-200 bg-white md:block" data-testid="register-table"><table className="min-w-full text-xs"><thead className="text-slate-500"><tr><th className="sticky left-0 z-10 bg-white px-3 py-2 text-left font-medium">Name</th>{data.days.map((d) => <th key={d} className="px-0.5 py-2 text-center font-medium tabular-nums">{Number(d.slice(8))}</th>)}<th className="px-2 py-2 text-right font-medium">Days</th><th className="px-2 py-2 text-right font-medium">Absent</th><th className="px-3 py-2 text-right font-medium">Hours</th></tr></thead>
          <tbody className="divide-y divide-slate-100">{data.rows.map((r) => <tr key={r.id}><td className="sticky left-0 z-10 max-w-[160px] truncate bg-white px-3 py-1 text-sm font-medium text-slate-900">{r.name}</td>{r.cells.map((c, i) => <td key={i} className="px-px py-1 text-center">{cell(c)}</td>)}<td className="px-2 text-right text-sm tabular-nums">{r.present + r.half_days / 2}</td><td className={`px-2 text-right text-sm tabular-nums ${r.absent ? 'text-rose-700' : ''}`}>{r.absent}</td><td className="px-3 text-right text-sm tabular-nums">{(r.worked_minutes / 60).toFixed(1)}</td></tr>)}</tbody></table></div>
        <ul className="flex flex-wrap gap-x-4 gap-y-2 text-xs text-slate-600">{Object.entries(data.legend).map(([k, v]) => <li key={k} className="flex items-center gap-1.5">{cell(k)}{v}</li>)}</ul>
        <p className="text-xs text-slate-500">Holidays come from the Calendar, leave from HR, and the weekly day off from the payroll settings. Payroll counts the same days.</p>
      </>}
    </div>
  );
}
