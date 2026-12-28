/* Words and small parts for the attendance page. */
import { ChevronLeft, ChevronRight, MapPin } from 'lucide-react';
import { mapsLink } from '../../lib/geo';

export const hm = (mins) => (!mins ? (mins === 0 ? '0 min' : '') : `${Math.floor(mins / 60)} h ${mins % 60 ? `${mins % 60} min` : ''}`.trim());
export const monthOf = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
const shiftMonth = (m, n) => { const [y, mo] = m.split('-').map(Number); return monthOf(new Date(y, mo - 1 + n, 1)); };
export const monthLabel = (m) => { const [y, mo] = m.split('-').map(Number); return new Date(y, mo - 1, 1).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }); };
/** What a day shows for someone, on the team list. */
export const STATE = { checked_in: ['Working', 'green'], checked_out: ['Finished', 'blue'], absent: ['Not in', 'slate'], off: ['Day off', 'slate'], leave: ['Leave', 'amber'], duty: ['Training or field work', 'violet'] };
/** The letters of the monthly register. */
export const CELL = { P: 'bg-emerald-100 text-emerald-900', 'P*': 'bg-amber-100 text-amber-900', H: 'bg-sky-100 text-sky-900', D: 'bg-violet-100 text-violet-900', L: 'bg-amber-50 text-amber-800', A: 'bg-rose-100 text-rose-800', W: 'bg-slate-100 text-slate-500', HO: 'bg-slate-100 text-slate-500', '': '' };

export function GpsLink({ punch }) {
  if (!punch || punch.lat == null) return null;
  return <a href={mapsLink(punch.lat, punch.lng)} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()} className="inline-flex min-h-[32px] items-center gap-0.5 text-xs text-emerald-700 underline"><MapPin className="h-3 w-3" />Map</a>;
}

export function MonthNav({ value, onChange, testid }) {
  const last = value >= monthOf(), btn = 'flex h-11 w-11 items-center justify-center rounded-md border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-40';
  return (
    <div className="flex items-center gap-1" data-testid={testid}>
      <button type="button" onClick={() => onChange(shiftMonth(value, -1))} className={btn} aria-label="Previous month"><ChevronLeft className="h-4 w-4" /></button>
      <span className="flex h-11 min-w-[150px] flex-1 items-center justify-center rounded-md border border-slate-300 bg-white px-3 text-sm font-medium text-slate-900">{monthLabel(value)}</span>
      <button type="button" disabled={last} onClick={() => onChange(shiftMonth(value, 1))} className={btn} aria-label="Next month"><ChevronRight className="h-4 w-4" /></button>
    </div>
  );
}
