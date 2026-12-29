/* Maintenance at a glance: what runs, what has to be done, and how the contracts have grown. */
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ChevronRight } from 'lucide-react';
import { Card, Tile, Tiles, inrShort } from '../kit/PageBits';
import { money } from '../accounts/bits';
import { qty } from '../stock/ItemPicker';
import { SYSTEM_TYPE_OPTIONS } from './amcCommon';

const BLUE = '#257de0', ORANGE = '#f47230';
const month = (k) => new Date(`${k}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'short' });
const n = (c, one, many = `${one}s`) => `${c} ${c === 1 ? one : many}`;

function Bars({ rows, text }) {
  const top = Math.max(1, ...rows.map((r) => r.value));
  return <ul className="space-y-2.5">{rows.map((r) => <li key={r.name}><p className="mb-1 flex justify-between gap-3 text-sm"><span className="truncate text-slate-700">{r.name}</span><span className="shrink-0 tabular-nums text-slate-900">{text(r)}</span></p><span className="block h-2 rounded-r bg-slate-100"><span className="block h-2 rounded-r" style={{ width: `${Math.max(1.5, (r.value / top) * 100)}%`, background: BLUE }} /></span></li>)}</ul>;
}

export default function AmcOverview({ d, contracts, offers, onTab }) {
  const noPrice = contracts.filter((c) => ['active', 'upcoming'].includes(c.status) && !(c.value > 0)).length;
  const todo = [
    d.overdue_visits > 0 && ['visits', `${n(d.overdue_visits, 'visit is', 'visits are')} late`],
    d.expired > 0 && ['contracts:expired', `${n(d.expired, 'contract has', 'contracts have')} ended and ${d.expired === 1 ? 'isn’t' : 'aren’t'} renewed`],
    d.expiring_60 > 0 && ['contracts:ending', `${n(d.expiring_60, 'contract ends', 'contracts end')} within 60 days`],
    d.outstanding > 0 && ['contracts:owing', `${money(d.outstanding)} to collect from customers`],
    noPrice > 0 && ['contracts:noprice', `${n(noPrice, 'contract has', 'contracts have')} no price, so ${noPrice === 1 ? 'it is' : 'they are'} never billed`],
    offers > 0 && ['offers', `${n(offers, 'customer is', 'customers are')} ready for an offer`],
    d.quotes_open > 0 && ['quotes', `${n(d.quotes_open, 'quotation waits', 'quotations wait')} for an answer${d.quotes_open_value ? `, worth ${money(d.quotes_open_value)}` : ''}`],
  ].filter(Boolean);
  const months = (d.monthly || []).map((m) => ({ month: month(m.month), New: m.new, Renewed: m.renewals })), any = months.some((m) => m.New || m.Renewed);
  const kinds = Object.entries(d.count_by_type || {}).map(([k, v]) => ({ name: (SYSTEM_TYPE_OPTIONS.find(([x]) => x === k) || [k, k])[1], value: v, kw: d.capacity_by_type?.[k] || 0 })).sort((a, b) => b.value - a.value);
  const places = (d.top_districts || []).map((r) => ({ name: r.district, value: r.contracts, kw: r.kw }));
  const say = (r) => `${r.value}${r.kw ? `, ${qty(r.kw)} kW` : ''}`;
  return (
    <div className="space-y-4" data-testid="amc-overview">
      <Tiles>
        <Tile label="Running contracts" value={d.active_contracts} sub={d.total_kw ? `${qty(d.total_kw)} kW looked after` : 'No plant sizes entered'} onClick={() => onTab('contracts:active')} testid="amc-kpi-active" />
        <Tile label="Worth a year" value={inrShort(d.arr)} sub="Before GST" testid="amc-kpi-arr" />
        <Tile label="To collect" value={money(d.outstanding)} sub={d.total_billed ? `${money(d.total_collected)} received of ${money(d.total_billed)} billed` : 'Nothing billed yet'} tone={d.outstanding ? 'warn' : undefined} onClick={() => onTab('contracts:owing')} testid="amc-kpi-outstanding" />
        <Tile label="Visits planned" value={d.visits_next_30} sub={d.overdue_visits ? `Next 30 days. ${d.overdue_visits} late` : 'Next 30 days'} tone={d.overdue_visits ? 'bad' : undefined} onClick={() => onTab('visits')} testid="amc-kpi-visits-next" />
      </Tiles>
      {todo.length > 0 && <Card title="To do" className="!px-0 !pb-0 [&>div:first-child]:px-4" testid="amc-todo"><ul className="divide-y divide-slate-100">{todo.map(([to, text]) => <li key={text}><button type="button" onClick={() => onTab(to)} className="flex w-full items-center gap-3 px-4 py-3 text-left text-sm text-slate-900 hover:bg-slate-50" data-testid={`amc-todo-${to.replace(':', '-')}`}><span className="flex-1">{text}</span><ChevronRight className="h-4 w-4 shrink-0 text-slate-300" /></button></li>)}</ul></Card>}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        {any && <Card title="Contracts started" sub="Last 12 months" testid="amc-chart-monthly"><p className="mb-2 flex gap-4 text-xs text-slate-600">{[['New', BLUE], ['Renewed', ORANGE]].map(([l, c]) => <span key={l} className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: c }} />{l}</span>)}</p>
          <ResponsiveContainer width="100%" height={200}><BarChart data={months} margin={{ top: 4, right: 4, left: -28, bottom: 0 }}><CartesianGrid vertical={false} stroke="#e2e8f0" /><XAxis dataKey="month" tick={{ fontSize: 12, fill: '#475569' }} axisLine={false} tickLine={false} /><YAxis allowDecimals={false} tick={{ fontSize: 12, fill: '#475569' }} axisLine={false} tickLine={false} /><Tooltip cursor={{ fill: 'rgba(148,163,184,0.12)' }} /><Bar dataKey="New" stackId="a" fill={BLUE} stroke="#fff" strokeWidth={1} /><Bar dataKey="Renewed" stackId="a" fill={ORANGE} stroke="#fff" strokeWidth={1} radius={[3, 3, 0, 0]} /></BarChart></ResponsiveContainer></Card>}
        {kinds.length > 0 && <Card title="Running contracts by kind of system"><Bars rows={kinds} text={say} /></Card>}
        {places.length > 1 && <Card title="Running contracts by district" testid="amc-top-districts"><Bars rows={places} text={say} /></Card>}
      </div>
    </div>
  );
}
