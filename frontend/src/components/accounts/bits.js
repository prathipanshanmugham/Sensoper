/* Small shared pieces of the Accounts screens: ways of paying, amounts, and the row of a movement. */
import { useEffect, useMemo, useState } from 'react';
import { accountsAPI, locationsAPI } from '../../utils/api';
import { todayISO, box } from '../kit/PageBits';

export const MODES = [['cash', 'Cash'], ['upi', 'UPI'], ['bank', 'Bank transfer'], ['cheque', 'Cheque'], ['card', 'Card']];
const OD = ['od', 'Overdraft'];
export const modeLabel = (m) => ([...MODES, OD].find(([k]) => k === m) || [m, 'Not noted'])[1];
let overdraft = null;          // is there one? asked once
let costTypes = null;
export const forgetOverdraft = () => { overdraft = null; };
/** What money spent for a site can be: [['transport', 'Transport'], …] (backend/project_costs.py). */
export function useCostTypes(on = true) {
  const [list, setList] = useState(costTypes || []);
  useEffect(() => { if (on && !costTypes) accountsAPI.ways().then((r) => { costTypes = (r.data.cost_types || []).map((x) => [x.key, x.label]); setList(costTypes); }).catch(() => {}); }, [on]);
  return list;
}
/** The branches this person works for, asked for once: [{id, short}]. With one or none there is nothing to choose. */
let branchList = null;
export function useBranches(on = true) {
  const [list, setList] = useState(branchList || []);
  useEffect(() => { if (on && !branchList) locationsAPI.list().then((r) => { branchList = (r.data || []).filter((b) => b.type !== 'warehouse').map((b) => ({ id: b.id, short: b.short || b.name })); setList(branchList); }).catch(() => {}); }, [on]);
  return list;
}
/** The ways of paying to offer: the overdraft account only when the company has one. */
export function usePayModes() {
  const [has, setHas] = useState(overdraft === true);
  useEffect(() => {
    if (overdraft !== null) { setHas(overdraft); return; }
    accountsAPI.ways().then((r) => { overdraft = !!r.data.overdraft; setHas(overdraft); }).catch(() => {});
  }, []);
  return useMemo(() => (has ? [...MODES, OD] : MODES), [has]);
}
export const IN_KINDS = [['advance', 'Customer advance'], ['interest', 'Interest'], ['refund', 'Refund from a supplier'], ['scrap', 'Scrap or old items sold'], ['loan', 'Loan received'], ['capital', "Owner's money put in"], ['other', 'Other']];
/** Exact rupees, paise only when there are some: ₹1,250 · ₹83.90 */
export const money = (v) => { const n = Number(v) || 0; return `${n < 0 ? '−' : ''}₹${Math.abs(n).toLocaleString('en-IN', { minimumFractionDigits: Number.isInteger(Math.round(n * 100) / 100) ? 0 : 2, maximumFractionDigits: 2 })}`; };
export const num = (v) => { const n = parseFloat(String(v ?? '').replace(/,/g, '')); return Number.isFinite(n) ? n : NaN; };

/** One choice out of a few, as buttons (44px tall for thumbs). */
export function Choice({ options, value, onChange, testid, label }) {
  return (
    <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label={label}>
      {options.map(([k, l]) => (
        <button key={k} type="button" role="radio" aria-checked={value === k} onClick={() => onChange(k)} data-testid={`${testid}-${k}`}
          className={`h-10 rounded-md border px-3 text-sm transition-colors ${value === k ? 'border-emerald-600 bg-emerald-50 font-medium text-emerald-900' : 'border-slate-300 bg-white text-slate-700 hover:border-slate-400'}`}>{l}</button>
      ))}
    </div>
  );
}

/** "How was it paid?" as buttons, with the overdraft account when the company has one. */
export function PayMode({ without = [], last = [], ...rest }) {
  const modes = usePayModes();
  return <Choice options={[...modes.filter(([k]) => !without.includes(k)), ...last]} {...rest} />;
}

/** A label above a group of buttons (a <label> would press the first one when tapped). */
export function Group({ label, hint, children }) {
  return <div className="space-y-1"><p className="text-xs font-medium text-slate-700">{label}</p>{children}{hint && <p className="text-xs text-slate-500">{hint}</p>}</div>;
}

const iso = (y, m, d) => `${new Date(y, m, d).getFullYear()}-${String(new Date(y, m, d).getMonth() + 1).padStart(2, '0')}-${String(new Date(y, m, d).getDate()).padStart(2, '0')}`;
export const PERIODS = [['month', 'This month'], ['last', 'Last month'], ['fy', 'This financial year'], ['dates', 'Pick dates']];
/** The dates of a named period; the financial year starts on 1 April. */
export function periodDates(k, today = todayISO()) {
  const [y, m] = today.split('-').map(Number);
  if (k === 'last') return [iso(y, m - 2, 1), iso(y, m - 1, 0)];
  if (k === 'fy') return [iso(m >= 4 ? y : y - 1, 3, 1), today];
  return [iso(y, m - 1, 1), today];
}
/** [params, picker]: which dates to show, and the control that changes them. */
export function usePeriod(start = 'month', testid = 'period') {
  const [k, setK] = useState(start);
  const [own, setOwn] = useState(() => periodDates('month'));
  const [from, to] = k === 'dates' ? own : periodDates(k);
  const params = useMemo(() => ({ date_from: from, date_to: to }), [from, to]);
  const picker = (
    <div className="flex flex-wrap items-end gap-2">
      <select value={k} onChange={(e) => setK(e.target.value)} aria-label="Period" className={box('w-auto pr-8')} data-testid={testid}>{PERIODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
      {k === 'dates' && <>
        <input type="date" aria-label="From" value={own[0]} max={own[1]} onChange={(e) => e.target.value && setOwn((x) => [e.target.value, x[1]])} className={box('w-auto')} data-testid={`${testid}-from`} />
        <input type="date" aria-label="To" value={own[1]} min={own[0]} onChange={(e) => e.target.value && setOwn((x) => [x[0], e.target.value])} className={box('w-auto')} data-testid={`${testid}-to`} />
      </>}
    </div>
  );
  return [params, picker, k];
}

export function AmountInput({ value, onChange, testid, autoFocus, placeholder = '0' }) {
  return (
    <div className="relative">
      <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500">₹</span>
      <input type="number" inputMode="decimal" step="0.01" min="0" value={value} autoFocus={autoFocus} onChange={(e) => onChange(e.target.value)} placeholder={placeholder}
        className={box('pl-7 text-base font-semibold tabular-nums')} data-testid={testid} />
    </div>
  );
}

/** A plain bar per row, widest first: label, amount, and a bar in proportion. */
export function Shares({ rows, color = '#257de0', empty = 'Nothing in this period' }) {
  const top = Math.max(...rows.map((r) => r.value), 1);
  if (!rows.length) return <p className="py-3 text-sm text-slate-500">{empty}</p>;
  return (
    <ul className="space-y-2.5">
      {rows.map((r) => (
        <li key={r.key}>
          <div className="flex items-baseline justify-between gap-3 text-sm"><span className="truncate text-slate-700">{r.label}</span><span className="shrink-0 font-medium tabular-nums text-slate-900">{money(r.value)}</span></div>
          <div className="mt-1 h-1.5 rounded-full bg-slate-100"><div className="h-1.5 rounded-full" style={{ width: `${Math.max(2, (r.value / top) * 100)}%`, background: color }} /></div>
        </li>
      ))}
    </ul>
  );
}
