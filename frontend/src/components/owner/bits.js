/* What the owner's pages share: the period to look at, a bar with its amount, and lines that open the record behind them. */
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronRight } from 'lucide-react';
import { box, fmtDate } from '../kit/PageBits';
import { money } from '../accounts/bits';

const SPANS = [['this_month', 'This month'], ['last_month', 'Last month'], ['this_quarter', 'This quarter'], ['this_fy', 'This financial year'], ['last_fy', 'Last financial year'], ['custom', 'Pick dates']];

/** [params or null while the dates are missing, the control]. The choice is remembered on this device under `name`. */
export function useSpan(name, first = 'this_month') {
  const key = `sensoper.span.${name}`;
  const [k, setK] = useState(() => { try { const v = localStorage.getItem(key); return SPANS.some(([x]) => x === v && x !== 'custom') ? v : first; } catch { return first; } });
  const [own, setOwn] = useState({ start: '', end: '' });
  useEffect(() => { try { localStorage.setItem(key, k); } catch { /* optional */ } }, [key, k]);
  const params = useMemo(() => (k !== 'custom' ? { period: k } : own.start && own.end ? { period: k, ...own } : null), [k, own]);
  const picker = (
    <div className="flex min-w-[9.5rem] flex-1 flex-wrap items-end gap-2 sm:flex-none">
      <select value={k} onChange={(e) => setK(e.target.value)} aria-label="Period" className={box('w-auto min-w-[9.5rem] flex-1 pr-8 sm:flex-none')} data-testid={`${name}-period`}>{SPANS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
      {k === 'custom' && <>
        <input type="date" aria-label="From" value={own.start} max={own.end || undefined} onChange={(e) => setOwn((x) => ({ ...x, start: e.target.value }))} className={box('w-auto flex-1')} data-testid={`${name}-from`} />
        <input type="date" aria-label="To" value={own.end} min={own.start || undefined} onChange={(e) => setOwn((x) => ({ ...x, end: e.target.value }))} className={box('w-auto flex-1')} data-testid={`${name}-to`} />
      </>}
    </div>
  );
  return [params, picker];
}

export const rupees = (v) => money(Math.round(Number(v) || 0));
/** Red below zero, with the minus sign beside it. */
export const tone = (v) => (v < 0 ? 'text-rose-700' : 'text-slate-900');

/** A line of a sum: what, how much, and a word about it. `sum` is a result with a rule above it. */
export function Line({ label, value, note, sum, minus, link }) {
  const v = minus ? -Math.abs(value) : value;
  const body = <><span className={`min-w-0 flex-1 ${sum ? 'font-semibold text-slate-900' : 'text-slate-700'}`}>{label}{note && <span className="block text-xs font-normal text-slate-500">{note}</span>}</span><span className={`shrink-0 tabular-nums ${sum ? `font-semibold ${tone(v)}` : 'text-slate-900'}`}>{rupees(v)}</span></>;
  return <li className={`text-sm ${sum ? 'border-t border-slate-300' : ''}`}>{link ? <Link to={link} className="flex items-baseline gap-3 py-2 hover:underline">{body}</Link> : <span className="flex items-baseline gap-3 py-2">{body}</span>}</li>;
}

/** Records behind a figure. Rows: {who, what, amount, link, day}. */
export function Records({ rows, empty, limit = 8, testid, fmt = rupees }) {
  const [all, setAll] = useState(false);
  if (!rows?.length) return <p className="py-2 text-sm text-slate-500">{empty}</p>;
  const shown = all ? rows : rows.slice(0, limit);
  return (
    <>
      <ul className="divide-y divide-slate-100" data-testid={testid}>{shown.map((r, i) => {
        const body = <><span className="min-w-0 flex-1"><span className="block truncate text-sm text-slate-900">{r.who}</span>{(r.what || r.day) && <span className="block truncate text-xs text-slate-500">{[r.day && fmtDate(r.day, { day: 'numeric', month: 'short' }), r.what].filter(Boolean).join(', ')}</span>}</span>
          {r.amount != null && <span className={`shrink-0 text-sm tabular-nums ${tone(r.amount)}`}>{fmt(r.amount)}</span>}{r.link && <ChevronRight className="h-4 w-4 shrink-0 text-slate-300" />}</>;
        const cls = 'flex min-h-[44px] items-center gap-3 py-2';
        return <li key={i}>{r.link ? <Link to={r.link} className={`${cls} hover:bg-slate-50`}>{body}</Link> : <span className={cls}>{body}</span>}</li>;
      })}</ul>
      {rows.length > limit && <button type="button" onClick={() => setAll((x) => !x)} className="min-h-[44px] text-sm font-medium text-emerald-700 underline">{all ? 'Show less' : `Show all ${rows.length}`}</button>}
    </>
  );
}
