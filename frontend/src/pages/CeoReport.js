/* CEO report — the business on one page for a period: revenue (the one big number), money received, profit, spending,
 * cash and dues, then the 12-month trend, where revenue came from, the pipeline, what customers owe, spending, branches,
 * projects and stock. Every chart has its numbers printed beside it (and the trend has a table view).
 * Chart colours follow the validated reference palette: categorical slots in fixed order, an ordinal blue ramp for
 * ordered stages and age bands, one hue for single-series bars. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, AreaChart, Area, ReferenceDot } from 'recharts';
import { Download, Loader2, ArrowUpRight, ArrowDownRight, Minus, Table2, LineChart as LineIcon, PieChart, ChevronRight, Sunset } from 'lucide-react';
import { Button } from '../components/ui/button';
import { errText } from '../components/kit/PageBits';
import { statusLabel } from '../components/project/bits';
import { reportsAPI, companyAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLocationScope, LocationScopeSelect } from '../components/LocationScope';
import { generateCeoSummaryPDF } from '../utils/ceoSummaryPDF';

// reference palette (light): four categorical slots, ordinal blue ramp, chrome
export const VIZ = {
  s1: '#257de0', s2: '#f47230', s3: '#00b894', s4: '#c2388f', ramp: ['#84b9f3', '#338ced', '#1b64be', '#0e3d7e'], ramp5: ['#84b9f3', '#519ced', '#257de0', '#1b64be', '#0e3d7e'],
  grid: '#e7e7e7', axis: '#c2c2c2', ink2: '#666666', up: '#006c10', down: '#b42318',
};
const PERIODS = [['this_month', 'This month'], ['last_month', 'Last month'], ['this_quarter', 'This quarter'], ['this_fy', 'This year (FY)'], ['last_fy', 'Last year'], ['custom', 'Pick dates']];
const MIX = { sales: VIZ.s1, projects: VIZ.s2, online: VIZ.s3, amc: VIZ.s4 };

const rupees = (v) => `₹${Math.round(v || 0).toLocaleString('en-IN')}`;
export const compact = (v) => {
  const n = Math.abs(v || 0), s = v < 0 ? '−' : '';
  if (n >= 1e7) return `${s}₹${(n / 1e7).toFixed(n >= 1e8 ? 1 : 2).replace(/\.0+$/, '')} Cr`;
  if (n >= 1e5) return `${s}₹${(n / 1e5).toFixed(n >= 1e6 ? 1 : 2).replace(/\.0+$/, '')} L`;
  if (n >= 1e3) return `${s}₹${(n / 1e3).toFixed(1).replace(/\.0$/, '')}k`;
  return `${s}₹${Math.round(n)}`;
};
const monthName = (m) => new Date(`${m}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'short' });
const day = (d) => (d ? new Date(`${d}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) : '');

function Delta({ cur, prev, goodUp = true, against }) {
  if (!prev && !cur) return <span className="text-xs text-slate-400">No change</span>;
  if (!prev) return <span className="text-xs text-slate-500">Nothing {against === 'before' ? 'before' : `in ${against}`}</span>;
  const pct = ((cur - prev) / Math.abs(prev)) * 100;
  const flat = Math.abs(pct) < 0.5;
  const good = flat ? null : (pct > 0) === goodUp;
  const Icon = flat ? Minus : pct > 0 ? ArrowUpRight : ArrowDownRight;
  return (
    <span className={`inline-flex items-center gap-0.5 text-xs font-medium ${good == null ? 'text-slate-500' : good ? 'text-[#006c10]' : 'text-[#b42318]'}`}>
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />{flat ? 'Same' : `${pct > 0 ? '+' : '−'}${Math.abs(pct) >= 100 ? Math.round(Math.abs(pct)) : Math.abs(pct).toFixed(1)}%`}
      <span className="font-normal text-slate-500">&nbsp;vs {against}</span>
    </span>
  );
}

/** Limit, used and left to use, each on its own: an overdraft is not money in the bank. */
function OverdraftStat({ o }) {
  const pct = o.limit ? Math.min(100, Math.max(0, (o.used / o.limit) * 100)) : 0;
  return (
    <Link to="/dashboard/credits" className="col-span-2 rounded-xl border border-slate-200 bg-white p-3 hover:border-slate-300 sm:p-4" data-testid="ceo-overdraft">
      <p className="text-xs font-medium text-slate-500">Overdraft</p>
      {o.entered ? <>
        <div className="mt-1 grid grid-cols-3 gap-2">{[['Left to use', o.available], ['Used', o.used], ['Limit', o.limit]].map(([l, v]) => <div key={l}><p className={`font-['Outfit'] text-lg font-semibold tabular-nums tracking-tight sm:text-xl ${v < 0 ? 'text-rose-700' : 'text-slate-900'}`}>{compact(v)}</p><p className="text-xs text-slate-500">{l}</p></div>)}</div>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className={`h-full rounded-full ${pct >= 90 ? 'bg-rose-500' : 'bg-amber-500'}`} style={{ width: `${pct}%` }} /></div>
        <p className="mt-1.5 text-xs text-slate-500">From the statement of {day(o.as_of)}, updated since</p>
      </> : <p className="mt-1 text-sm text-slate-600">The limit is {compact(o.limit)}. Enter how much is used in Accounts.</p>}
    </Link>
  );
}

function Stat({ label, value, children, to, testid }) {
  const body = (
    <div className="h-full rounded-xl border border-slate-200 bg-white p-4" data-testid={testid}>
      <p className="text-xs font-medium text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tracking-tight text-slate-900">{value}</p>
      <div className="mt-1 min-h-[18px]">{children}</div>
    </div>
  );
  return to ? <Link to={to} className="block h-full rounded-xl transition-shadow hover:shadow-[0_2px_8px_rgba(15,23,42,0.06)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500/40">{body}</Link> : body;
}

function Card({ title, sub, to, children, testid, action }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5" data-testid={testid}>
      <div className="mb-3 flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
          {sub && <p className="text-xs text-slate-500">{sub}</p>}
        </div>
        {action}
        {to && <Link to={to} className="inline-flex shrink-0 items-center text-xs font-medium text-emerald-700 hover:underline">Open<ChevronRight className="h-3.5 w-3.5" /></Link>}
      </div>
      {children}
    </section>
  );
}

/** Horizontal bars with the value printed — one colour per bar (single series) or an ordinal ramp. */
function Bars({ rows, colors, fmt = rupees, max, testid, sub }) {
  const top = max ?? Math.max(1, ...rows.map((r) => r.value || 0));
  return (
    <ul className="space-y-2.5" data-testid={testid}>
      {rows.map((r, i) => (
        <li key={r.key || r.label} title={`${r.label}: ${fmt(r.value)}`}>
          <div className="mb-1 flex items-baseline gap-2 text-sm">
            <span className="min-w-0 flex-1 truncate text-slate-700">{r.label}</span>
            {sub && <span className="text-xs tabular-nums text-slate-500">{sub(r)}</span>}
            <span className="font-medium tabular-nums text-slate-900">{fmt(r.value)}</span>
          </div>
          <div className="h-2 rounded-r bg-slate-100">
            <div className="h-2 rounded-r" style={{ width: `${r.value > 0 ? Math.max(1.5, (r.value / top) * 100) : 0}%`, background: Array.isArray(colors) ? colors[i % colors.length] : colors }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function TrendTip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-medium text-slate-900">{new Date(`${label}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })}</p>
      {payload.map((p) => (
        <p key={p.dataKey} className="flex items-center gap-2 text-slate-700">
          <span className="h-0.5 w-3 rounded" style={{ background: p.color }} />{p.name}<span className="ml-auto pl-3 font-medium tabular-nums text-slate-900">{rupees(p.value)}</span>
        </p>
      ))}
    </div>
  );
}

const SERIES = [['revenue', 'Revenue', VIZ.s1], ['received', 'Money received', VIZ.s2], ['spent', 'Spent', VIZ.s3]];
const SHORT = { revenue: 'Revenue', received: 'Received', spent: 'Spent' };

function EndLabel({ viewBox, value, name, color, offset = 0 }) {   // direct label at a line's last point
  if (!viewBox) return null;
  return <text x={viewBox.x + 8} y={viewBox.y + 4 + offset} fill={VIZ.ink2} fontSize={11}><tspan fill={color}>●</tspan> {name} {compact(value)}</text>;
}

export default function CeoReport({ embedded = false }) {
  const { user, isAdmin, can } = useAuth();
  const whole = isAdmin || !user?.location_ids?.length;          // the daily summary is about the whole company
  const scope = useLocationScope('ceo_location_scope');
  const [period, setPeriod] = useState(() => { try { return localStorage.getItem('sensoper.ceo.period') || 'this_month'; } catch { return 'this_month'; } });
  const [range, setRange] = useState({ start: '', end: '' });
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [table, setTable] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);

  const load = useCallback(async () => {
    if (!scope.ready) return;
    if (period === 'custom' && !(range.start && range.end)) return;
    setLoading(true);
    try {
      const params = { period, location_id: scope.locationId || undefined, ...(period === 'custom' ? range : {}) };
      setData((await reportsAPI.get('ceo', params)).data);
    } catch (e) { toast.error(errText(e, 'Couldn’t load the report')); } finally { setLoading(false); }
  }, [period, range, scope.locationId, scope.ready]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { try { localStorage.setItem('sensoper.ceo.period', period); } catch { /* optional */ } }, [period]);

  const narrow = typeof window !== 'undefined' && window.innerWidth < 640;       // the names are in the legend; there is no room beside the lines
  const trend = data?.trend || [];
  const lastIdx = trend.length - 1;
  const h = data?.headline;
  const against = data?.period?.prev_label || 'before';
  const mixTotal = useMemo(() => (data?.mix || []).reduce((n, m) => n + m.value, 0), [data]);
  const gp = h?.gross_profit;
  const todo = data ? [...(data.approvals > 0 ? [{ text: `${data.approvals} ${data.approvals === 1 ? 'request waits' : 'requests wait'} for your approval.`, link: '/dashboard/approvals' }] : []), ...(data.checks || [])] : [];

  const pdf = async () => {
    setPdfBusy(true);
    try {
      const cp = await companyAPI.getActive().then((r) => r.data).catch(() => ({}));
      await generateCeoSummaryPDF({ data, company: cp, locationLabel: scope.locationLabel });
    } catch { toast.error('Couldn’t make the PDF'); } finally { setPdfBusy(false); }
  };

  return (
    <div className={embedded ? 'space-y-4' : 'mx-auto max-w-7xl space-y-4 p-4 sm:p-6'} data-testid="ceo-report">
      {/* one filter row for everything below */}
      <div className="flex flex-wrap items-end gap-3">
        {!embedded && (
          <div className="mr-auto min-w-0">
            <h1 className="flex items-center gap-2.5 font-['Outfit'] text-2xl font-semibold tracking-tight text-slate-900">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700 ring-1 ring-emerald-100"><PieChart className="h-[18px] w-[18px]" /></span>CEO report
            </h1>
          </div>
        )}
        <div className={`flex flex-wrap items-center gap-2 ${embedded ? 'mr-auto' : ''}`}>
          <div className="flex flex-wrap rounded-lg border border-slate-200 bg-white p-0.5" role="radiogroup" aria-label="Period" data-testid="ceo-period">
            {PERIODS.map(([k, l]) => (
              <button key={k} type="button" role="radio" aria-checked={period === k} onClick={() => setPeriod(k)} data-testid={`ceo-period-${k}`}
                className={`h-8 rounded-md px-2.5 text-sm ${period === k ? 'bg-slate-900 font-medium text-white' : 'text-slate-600 hover:bg-slate-100'}`}>{l}</button>
            ))}
          </div>
          {period === 'custom' && (
            <span className="flex items-center gap-1.5">
              <input type="date" aria-label="From" className="h-9 rounded-md border border-slate-200 px-2 text-sm" value={range.start} onChange={(e) => setRange((r) => ({ ...r, start: e.target.value }))} data-testid="ceo-from" />
              <span className="text-slate-400">to</span>
              <input type="date" aria-label="To" className="h-9 rounded-md border border-slate-200 px-2 text-sm" value={range.end} onChange={(e) => setRange((r) => ({ ...r, end: e.target.value }))} data-testid="ceo-to" />
            </span>
          )}
          <div className="w-full sm:w-56"><LocationScopeSelect scope={scope} testIdPrefix="ceo-location" /></div>
          {whole && <Button asChild variant="outline" className="h-9 gap-1.5"><Link to="/dashboard/daily-summary" data-testid="ceo-day"><Sunset className="h-4 w-4" />Daily summary</Link></Button>}
          <Button variant="outline" className="h-9 gap-1.5" onClick={pdf} disabled={!data || pdfBusy} data-testid="ceo-pdf">{pdfBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}PDF</Button>
        </div>
      </div>

      {!data ? (
        <div className="flex h-64 items-center justify-center rounded-xl border border-slate-200 bg-white">
          {period === 'custom' && !(range.start && range.end) ? <p className="text-sm text-slate-500">Pick the two dates.</p> : <Loader2 className="h-6 w-6 animate-spin text-emerald-600" />}
        </div>
      ) : (
        <div className={`space-y-4 transition-opacity ${loading ? 'opacity-60' : ''}`}>
          <p className="text-sm text-slate-600"><b className="font-medium text-slate-900">{data.period.label}</b>{scope.locationId ? `, ${scope.locationLabel}` : ''}, compared with {against}</p>

          {/* the one big number: revenue, with its 12 months */}
          <section className="grid gap-4 rounded-xl border border-slate-200 bg-white p-4 sm:p-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]" data-testid="ceo-hero">
            <div className="min-w-0">
              <p className="text-sm font-medium text-slate-500">Revenue</p>
              <p className="mt-1 text-5xl font-semibold tracking-tight text-slate-900" data-testid="ceo-revenue">{compact(h.revenue.value)}</p>
              <p className="mt-1 text-sm text-slate-500">{rupees(h.revenue.value)}</p>
              <div className="mt-2"><Delta cur={h.revenue.value} prev={h.revenue.prev} against={against} /></div>
              {data.target && (
                <div className="mt-4 max-w-sm" data-testid="ceo-target">
                  <div className="mb-1 flex justify-between text-xs text-slate-600"><span>Monthly target {compact(data.target.target)}</span><span className="font-medium text-slate-900">{Math.round((data.target.achieved / data.target.target) * 100)}%</span></div>
                  <div className="h-2 rounded-full bg-[#cce3fd]"><div className="h-2 rounded-full bg-[#257de0]" style={{ width: `${Math.min(100, (data.target.achieved / data.target.target) * 100)}%` }} /></div>
                </div>
              )}
            </div>
            <div className="min-w-0" aria-label="Revenue, last 12 months">
              <p className="mb-1 text-xs text-slate-500">Last 12 months</p>
              <div className="h-[140px]">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={trend} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                    <defs><linearGradient id="ceoRev" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={VIZ.s1} stopOpacity={0.18} /><stop offset="100%" stopColor={VIZ.s1} stopOpacity={0} /></linearGradient></defs>
                    <XAxis dataKey="month" tickFormatter={monthName} tick={{ fontSize: 11, fill: VIZ.ink2 }} axisLine={{ stroke: VIZ.axis }} tickLine={false} interval={1} padding={{ left: 12, right: 12 }} />
                    <YAxis hide domain={[0, 'auto']} />
                    <Tooltip content={<TrendTip />} cursor={{ stroke: VIZ.axis }} />
                    <Area type="monotone" dataKey="revenue" name="Revenue" stroke={VIZ.s1} strokeWidth={2} fill="url(#ceoRev)" dot={false} activeDot={{ r: 4, stroke: '#fff', strokeWidth: 2 }} />
                    {lastIdx >= 0 && <ReferenceDot x={trend[lastIdx].month} y={trend[lastIdx].revenue} r={4} fill={VIZ.s1} stroke="#fff" strokeWidth={2} />}
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>
          </section>

          <div className={`grid grid-cols-2 gap-3 ${h.overdraft ? 'md:grid-cols-4' : 'md:grid-cols-3 xl:grid-cols-6'}`}>
            <Stat label="Money received" value={compact(h.received.value)} to="/dashboard/credits?section=in" testid="ceo-received"><Delta cur={h.received.value} prev={h.received.prev} against="before" /></Stat>
            <Stat label={gp.margin_pct != null ? `Gross profit, ${gp.margin_pct}%` : 'Gross profit'} value={gp.known > 0 || gp.value ? compact(gp.value) : '—'} testid="ceo-profit">
              {gp.unknown > 0 ? <span className="text-xs text-slate-500">On the {compact(gp.known)} of sales whose cost is known</span> : <Delta cur={gp.value} prev={gp.prev} against="before" />}
            </Stat>
            <Stat label="Spent" value={compact(h.spent.value)} to="/dashboard/credits?section=out" testid="ceo-spent"><Delta cur={h.spent.value} prev={h.spent.prev} goodUp={false} against="before" /></Stat>
            <Stat label="Cash in hand" value={compact(h.cash_in_hand.value)} to="/dashboard/credits" testid="ceo-cash">
              <span className="text-xs text-slate-500">{h.cash_in_hand.counted_on ? `Counted ${day(h.cash_in_hand.counted_on)}, updated since` : 'Count the cash once in Accounts'}</span>
            </Stat>
            <Stat label="In the bank" value={h.bank.counted == null ? '—' : compact(h.bank.value)} to="/dashboard/credits" testid="ceo-bank">
              <span className="text-xs text-slate-500">{h.bank.counted == null ? 'Enter the balance once in Accounts' : `Entered ${day(h.bank.as_of)}, updated since`}</span>
            </Stat>
            <Stat label="Customers owe us" value={compact(h.owed_to_us.value)} to="/dashboard/credits?section=dues" testid="ceo-owed">
              <span className="text-xs text-slate-500">{compact(h.owed_to_us.overdue)} of it late{h.owed_to_us.running > 0 ? `; ${compact(h.owed_to_us.running)} more on ${h.owed_to_us.running_projects} running ${h.owed_to_us.running_projects === 1 ? 'project' : 'projects'}` : ''}</span>
            </Stat>
            {h.overdraft && <OverdraftStat o={h.overdraft} />}
          </div>

          {todo.length > 0 && (
            <section className="rounded-xl border border-amber-200 bg-amber-50 p-4" data-testid="ceo-checks">
              <h2 className="text-sm font-semibold text-amber-950">To do, so these figures are complete</h2>
              <ul className="mt-1.5 space-y-1 text-sm text-amber-950">{todo.map((c) => <li key={c.text}><Link to={c.link} className="inline-flex items-start gap-1 hover:underline"><ChevronRight className="mt-0.5 h-4 w-4 shrink-0" />{c.text}</Link></li>)}</ul>
            </section>
          )}

          <Card title="Month by month" sub="Revenue, money received and spending over the last 12 months" testid="ceo-trend"
            action={<button type="button" onClick={() => setTable((t) => !t)} className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100" data-testid="ceo-trend-table">
              {table ? <LineIcon className="h-3.5 w-3.5" /> : <Table2 className="h-3.5 w-3.5" />}{table ? 'Chart' : 'Table'}</button>}>
            {!table && (
              <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600" aria-hidden="true">
                {SERIES.map(([k, l, c]) => <span key={k} className="inline-flex items-center gap-1.5"><span className="h-0.5 w-4 rounded" style={{ background: c }} />{l}</span>)}
              </div>
            )}
            {table ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[520px] text-sm">
                  <thead className="text-left text-xs text-slate-500"><tr><th className="py-1.5 pr-3 font-medium">Month</th>{SERIES.map(([k, l]) => <th key={k} className="py-1.5 pr-3 text-right font-medium">{l}</th>)}<th className="py-1.5 text-right font-medium">Gross profit</th></tr></thead>
                  <tbody className="tabular-nums">{trend.map((r) => <tr key={r.month} className="border-t border-slate-100"><td className="py-1.5 pr-3 text-slate-700">{new Date(`${r.month}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })}</td>{SERIES.map(([k]) => <td key={k} className="py-1.5 pr-3 text-right text-slate-900">{rupees(r[k])}</td>)}<td className="py-1.5 text-right text-slate-900">{rupees(r.gross_profit)}</td></tr>)}</tbody>
                </table>
              </div>
            ) : (
              <div className="h-[260px]">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={trend} margin={{ top: 8, right: narrow ? 8 : 124, bottom: 0, left: 4 }}>
                    <CartesianGrid stroke={VIZ.grid} vertical={false} />
                    <XAxis dataKey="month" tickFormatter={monthName} tick={{ fontSize: 11, fill: VIZ.ink2 }} axisLine={{ stroke: VIZ.axis }} tickLine={false} />
                    <YAxis tickFormatter={compact} tick={{ fontSize: 11, fill: VIZ.ink2 }} axisLine={false} tickLine={false} width={64} />
                    <Tooltip content={<TrendTip />} cursor={{ stroke: VIZ.axis }} />
                    {SERIES.map(([k, l, c], si) => (
                      <Line key={k} type="monotone" dataKey={k} name={l} stroke={c} strokeWidth={2} dot={false} activeDot={{ r: 4, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false}
                        label={(p) => (p.index === lastIdx && !narrow ? <EndLabel key={k} viewBox={{ x: p.x, y: p.y }} value={p.value} name={SHORT[k] || l} color={c} offset={(si - 1) * 13} /> : null)} />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Where revenue came from" sub={data.period.label} to="/dashboard/sales" testid="ceo-mix">
              {mixTotal > 0 ? (
                <>
                  <div className="flex h-7 w-full gap-0.5 overflow-hidden" role="img" aria-label={(data.mix || []).map((m) => `${m.label} ${rupees(m.value)}`).join(', ')}>
                    {data.mix.filter((m) => m.value > 0).map((m) => {
                      const share = (m.value / mixTotal) * 100;
                      const color = MIX[m.key];
                      return <div key={m.key} className="flex items-center rounded-[4px] px-2 text-xs font-medium text-white" style={{ width: `${share}%`, background: color }} title={`${m.label}: ${rupees(m.value)} (${Math.round(share)}%)`}>{share >= 12 ? `${Math.round(share)}%` : ''}</div>;
                    })}
                  </div>
                  <ul className="mt-3 space-y-1.5 text-sm">
                    {data.mix.map((m) => (
                      <li key={m.key} className="flex items-center gap-2">
                        <span className="h-2.5 w-2.5 rounded-sm" style={{ background: MIX[m.key] }} />
                        <span className="flex-1 text-slate-700">{m.label}</span><span className="font-medium tabular-nums text-slate-900">{rupees(m.value)}</span>
                      </li>
                    ))}
                  </ul>
                </>
              ) : <p className="py-6 text-center text-sm text-slate-500">No revenue in this period yet.</p>}
              {(data.received_by_mode || []).length > 0 && (
                <p className="mt-4 border-t border-slate-100 pt-3 text-xs text-slate-600">
                  <span className="font-medium text-slate-700">Money received by </span>
                  {data.received_by_mode.map((m) => `${m.label} ${compact(m.value)}`).join(', ')}
                </p>
              )}
            </Card>

            <Card title="Sales pipeline" sub="Open leads by stage today; won in this period" to="/dashboard/leads" testid="ceo-pipeline">
              <Bars rows={data.pipeline.stages.map((s) => ({ key: s.key, label: s.label, value: s.count, money: s.value }))} colors={VIZ.ramp5} fmt={(v) => v.toLocaleString('en-IN')}
                sub={(r) => (r.money ? compact(r.money) : '')} testid="ceo-pipeline-bars" />
              <dl className="mt-4 grid grid-cols-3 gap-2 border-t border-slate-100 pt-3 text-xs">
                <div><dt className="text-slate-500">New leads</dt><dd className="text-base font-semibold text-slate-900">{h.new_leads.value}</dd><dd><Delta cur={h.new_leads.value} prev={h.new_leads.prev} against="before" /></dd></div>
                <div><dt className="text-slate-500">Quotations open</dt><dd className="text-base font-semibold text-slate-900">{compact(data.pipeline.quotes_open_value)}</dd><dd className="text-slate-500">sent or confirmed</dd></div>
                <div><dt className="text-slate-500">Quotations won</dt><dd className="text-base font-semibold text-slate-900">{data.pipeline.quotes_won}</dd><dd className="text-slate-500">{data.pipeline.quote_win_rate != null ? `${data.pipeline.quote_win_rate}% of decided` : compact(data.pipeline.quotes_won_value)}</dd></div>
              </dl>
              {(data.pipeline.projects_waiting.count > 0 || data.pipeline.projects_in_draft.count > 0) && <p className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-600">Solar quotations: {[data.pipeline.projects_waiting.count > 0 && `${data.pipeline.projects_waiting.count} waiting for approval (${compact(data.pipeline.projects_waiting.value)})`, data.pipeline.projects_in_draft.count > 0 && `${data.pipeline.projects_in_draft.count} in draft (${compact(data.pipeline.projects_in_draft.value)})`].filter(Boolean).join(', ')}.</p>}
            </Card>

            <Card title="What customers owe, by age" sub="Unpaid bills today, by how long they have been due" to="/dashboard/credits?section=dues" testid="ceo-owed-card">
              <Bars rows={data.owed.bands} colors={VIZ.ramp} testid="ceo-owed-bars" />
              {data.owed.top.length > 0 && (
                <div className="mt-4 border-t border-slate-100 pt-3">
                  <p className="mb-1.5 text-xs font-medium text-slate-700">Owe the most</p>
                  <ol className="space-y-1 text-sm">{data.owed.top.map((d) => <li key={d.name} className="flex gap-2"><span className="min-w-0 flex-1 truncate text-slate-700">{d.name}</span><span className="tabular-nums text-slate-900">{rupees(d.value)}</span></li>)}</ol>
                </div>
              )}
            </Card>

            <Card title="Spending" sub={`${data.period.label}, entered in Accounts`} to="/dashboard/credits?section=out" testid="ceo-spending">
              <Bars rows={data.spending.by_type} colors={VIZ.s1} testid="ceo-spending-bars" />
              <dl className="mt-4 grid grid-cols-2 gap-2 border-t border-slate-100 pt-3 text-xs">
                <div><dt className="text-slate-500">Purchases placed</dt><dd className="text-base font-semibold text-slate-900">{compact(data.spending.purchases.value)}</dd><dd><Delta cur={data.spending.purchases.value} prev={data.spending.purchases.prev} goodUp={false} against="before" /></dd></div>
                <div><dt className="text-slate-500">Purchase orders still open</dt><dd className="text-base font-semibold text-slate-900">{compact(data.spending.open_po_value)}</dd><dd className="text-slate-500">{data.spending.open_po_count} order{data.spending.open_po_count === 1 ? '' : 's'} not yet received</dd></div>
              </dl>
              {data.spending.in_both > 0 && <p className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-600">{data.spending.in_both} {data.spending.in_both === 1 ? 'purchase is' : 'purchases are'} both here and in Odoo, and counted once.</p>}
            </Card>

            {data.consolidated && data.branches.length > 0 && (
              <Card title="Branches" sub={`Revenue, ${data.period.label}`} to="/dashboard/branch-profit" testid="ceo-branches">
                <Bars rows={data.branches.map((b) => ({ key: b.id || 'none', label: b.name, value: b.revenue }))} colors={VIZ.s1} />
              </Card>
            )}

            <Card title="Who sold the most" sub={`Direct sales and projects won, ${data.period.label}`} to={can('module_reports') ? '/dashboard/performance' : undefined} testid="ceo-people">
              {data.people.length ? <Bars rows={data.people.map((p) => ({ label: p.name, value: p.revenue }))} colors={VIZ.s1} /> : <p className="py-4 text-center text-sm text-slate-500">No sales in this period yet.</p>}
            </Card>

            <Card title="Projects" sub="Solar systems won and finished" to="/dashboard/projects" testid="ceo-projects">
              <dl className="grid grid-cols-2 gap-3 text-xs">
                <div><dt className="text-slate-500">kW won</dt><dd className="text-2xl font-semibold text-slate-900">{Math.round(data.projects.kw_won.value * 10) / 10}</dd><dd><Delta cur={data.projects.kw_won.value} prev={data.projects.kw_won.prev} against="before" /></dd></div>
                <div><dt className="text-slate-500">kW installed</dt><dd className="text-2xl font-semibold text-slate-900">{Math.round(data.projects.kw_completed.value * 10) / 10}</dd><dd><Delta cur={data.projects.kw_completed.value} prev={data.projects.kw_completed.prev} against="before" /></dd></div>
              </dl>
              {data.projects.by_stage.length > 0 && (
                <p className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-600">
                  <span className="font-medium text-slate-700">All projects now: </span>{data.projects.by_stage.map((x) => `${statusLabel(x.key)} ${x.count}`).join(', ')}{data.projects.win_rate != null ? `. ${data.projects.win_rate}% of decided quotations were won.` : ''}
                </p>
              )}
            </Card>

            <Card title="Stock" sub="What we hold today, and what sold best" to="/dashboard/inventory?show=low" testid="ceo-stock">
              <dl className="grid grid-cols-2 gap-3 text-xs">
                <div><dt className="text-slate-500">Stock value (at cost)</dt><dd className="text-2xl font-semibold text-slate-900">{compact(data.stock.value)}</dd></div>
                <div><dt className="text-slate-500">Low on stock</dt><dd className={`text-2xl font-semibold ${data.stock.low ? 'text-[#b42318]' : 'text-slate-900'}`}>{data.stock.low}</dd><dd className="text-slate-500">items to reorder</dd></div>
              </dl>
              {data.stock.top_items.length > 0 && (
                <div className="mt-3 border-t border-slate-100 pt-3">
                  <p className="mb-1.5 text-xs font-medium text-slate-700">Best sellers, {data.period.label}</p>
                  <ol className="space-y-1 text-sm">{data.stock.top_items.map((t) => <li key={t.name} className="flex gap-2"><span className="min-w-0 flex-1 truncate text-slate-700">{t.name}</span><span className="text-xs tabular-nums text-slate-500">{t.units.toLocaleString('en-IN')} sold</span><span className="tabular-nums text-slate-900">{compact(t.revenue)}</span></li>)}</ol>
                </div>
              )}
            </Card>
          </div>
          <p className="text-center text-xs text-slate-500">
            Revenue is what was sold in the period, with GST: direct sales (and orders confirmed in Odoo), solar projects approved, online orders and maintenance contracts. Profit is before GST.
            Spending is what is entered in Accounts; material bought is shown on its own. <Link to="/dashboard/health-score" className="font-medium text-emerald-700 hover:underline">Company health score</Link>
          </p>
        </div>
      )}
    </div>
  );
}
