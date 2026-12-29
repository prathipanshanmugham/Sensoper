/* The day on one page, for the owner: sales, money received, spending and profit, what is in hand and what needs a look. Kept every
 * evening, told in the bell and, once the company's number is linked, on WhatsApp. */
import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ChevronLeft, ChevronRight, RefreshCw, Settings2, Share2, Sunset } from 'lucide-react';
import { toast } from 'sonner';
import { ownerAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { whatsappLinked } from '../lib/whatsapp';
import { Button } from '../components/ui/button';
import { Card, Empty, Field, Loading, PageHeader, PillTabs, addDaysISO, box, errText, fmtDate, inputCls, todayISO } from '../components/kit/PageBits';
import { FormDialog } from '../components/kit/FormDialog';
import { Records, rupees, tone } from '../components/owner/bits';
import { compact } from './CeoReport';

const WHAT = [['sales', 'Sales'], ['received', 'Received'], ['spent', 'Spent']];
const dayName = (d) => (d === todayISO() ? 'Today' : d === addDaysISO(todayISO(), -1) ? 'Yesterday' : fmtDate(d, { weekday: 'long' }));

/** The last two weeks, one figure at a time; a bar opens its day. */
function Fortnight({ days, day, onPick }) {
  const [k, setK] = useState('sales');
  const top = Math.max(1, ...days.map((x) => x[k])), best = days.reduce((a, b) => (b[k] > a[k] ? b : a), days[0]);
  return (
    <Card title="Last 14 days" testid="day-fortnight" action={<PillTabs tabs={WHAT} value={k} onChange={setK} label="Figure" testid="day-what" />}>
      <div className="flex h-28 items-end gap-1 sm:gap-2">{days.map((x, i) => (
        <button key={x.day} type="button" onClick={() => onPick(x.day)} aria-label={`${fmtDate(x.day)}: ${rupees(x[k])}`} title={`${fmtDate(x.day, { weekday: 'short', day: 'numeric', month: 'short' })}: ${rupees(x[k])}`} className="group flex h-full min-w-0 flex-1 flex-col justify-end" data-testid={`day-bar-${x.day}`}>
          {x === best && x[k] > 0 && <span className="relative block h-4"><span className={`absolute bottom-0 whitespace-nowrap text-[11px] tabular-nums text-slate-600 ${i > days.length - 3 ? 'right-0' : i < 2 ? 'left-0' : 'left-1/2 -translate-x-1/2'}`}>{compact(x[k])}</span></span>}
          <span className={`block w-full rounded-t ${x.day === day ? 'bg-[#0e3d7e]' : 'bg-[#84b9f3] group-hover:bg-[#257de0]'}`} style={{ height: `${x[k] ? Math.max(3, (x[k] / top) * 74) : 1}px` }} />
          <span className={`mt-1 border-t border-slate-200 pt-1 text-center text-[11px] tabular-nums ${x.day === day ? 'font-semibold text-slate-900' : 'text-slate-500'}`}>{Number(x.day.slice(8))}</span>
        </button>))}</div>
    </Card>
  );
}

function Setup({ open, now, onClose, onDone }) {
  const [f, setF] = useState(now);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setF({ ...now, phones: (now.phones || []).map((p) => p.replace(/^91/, '')).join('\n') }); }, [open, now]);
  const save = async () => { setBusy(true); try { await ownerAPI.daySettings({ on: f.on, hour: f.hour, phones: String(f.phones || '').split(/[\n,;]+/).map((x) => x.trim()).filter(Boolean) }); toast.success('Saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  return (
    <FormDialog open={open} onClose={onClose} title="Summary every evening" text="Kept as the day stood, and told in the bell to admins and those who may open the CEO report." busy={busy} onSave={save} testid="day-setup">
      <label className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={!!f.on} onChange={(e) => setF({ ...f, on: e.target.checked })} data-testid="day-on" />Make it every evening</label>
      {f.on && <Field label="At" hint="After the day’s sales and expenses are entered."><input type="time" min="12:00" max="23:59" value={f.hour || ''} onChange={(e) => setF({ ...f, hour: e.target.value })} className={inputCls} data-testid="day-hour" /></Field>}
      {f.on && <Field label="Also send it on WhatsApp to" hint={whatsappLinked() ? 'One number a line. The text goes out as soon as Meta has approved the message “Summary of the day”.' : 'One number a line. It starts once the company’s number is linked under WhatsApp.'}><textarea rows={3} inputMode="tel" value={f.phones} onChange={(e) => setF({ ...f, phones: e.target.value })} placeholder="98765 43210" className={box('h-auto py-2')} data-testid="day-phones" /></Field>}
    </FormDialog>
  );
}

export default function DailySummaryPage() {
  const { isAdmin } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [d, setD] = useState(null);
  const [no, setNo] = useState('');
  const [setup, setSetup] = useState(false);
  const [busy, setBusy] = useState(false);
  const day = sp.get('date') || todayISO();
  const go = (x) => setSp(x && x !== todayISO() ? { date: x } : {}, { replace: true });
  const load = useCallback(() => ownerAPI.day(day).then((r) => { setD(r.data); setNo(''); }).catch((e) => setNo(errText(e, 'Could not load the day'))), [day]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['sales', 'projects', 'accounts'], load, { enabled: day === todayISO() });
  if (no && !d) return <div className="p-4"><Empty icon={Sunset} title="No summary to show" text={no}><Button asChild variant="outline"><Link to="/dashboard/ceo-report">Open the CEO report</Link></Button></Empty></div>;
  if (!d) return <Loading />;
  const s = d.stand, m = d.month, moving = d.date !== day;
  const share = async () => {
    if (navigator.share) { try { await navigator.share({ text: d.text }); } catch { /* closed again */ } return; }
    window.open(`https://wa.me/?text=${encodeURIComponent(d.text)}`, '_blank', 'noopener');
  };
  const again = async () => { setBusy(true); try { await ownerAPI.dayAgain(day); await load(); toast.success('Worked out again from the records'); } catch (e) { toast.error(errText(e, 'Could not work it out')); } finally { setBusy(false); } };
  const big = [
    ['Sales', d.revenue.value, `${d.revenue.count || 'No'} ${d.revenue.count === 1 ? 'sale' : 'sales'}`, 'sales'],
    ['Money received', d.received.value, d.received.modes.slice(0, 2).map((x) => `${x.label} ${compact(x.value)}`).join(', ') || 'Nothing came in', 'received'],
    ['Spent', d.spent.value, d.spent.other > 0 ? `and ${rupees(d.spent.other)} to suppliers and other` : `${d.spent.count || 'No'} ${d.spent.count === 1 ? 'payment' : 'payments'}`, 'spent'],
    ['Profit', d.profit.value, d.profit.unknown > 0 ? `Without ${rupees(d.profit.unknown)} of sales whose cost isn’t known` : `Gross ${rupees(d.profit.gross)}, less running costs`, 'profit'],
  ];
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="daily-summary-page">
      <PageHeader icon={Sunset} title="Daily summary">
        <Button className="h-11 flex-1 bg-emerald-600 text-white hover:bg-emerald-700 sm:flex-none" onClick={share} data-testid="day-share"><Share2 className="mr-1.5 h-4 w-4" />Share</Button>
        {isAdmin && <Button variant="outline" className="h-11" onClick={() => setSetup(true)} data-testid="day-settings"><Settings2 className="mr-1.5 h-4 w-4" />Every evening</Button>}
      </PageHeader>
      <div className="flex items-center gap-2">
        <Button variant="outline" size="icon" className="h-11 w-11 shrink-0" onClick={() => go(addDaysISO(day, -1))} aria-label="The day before" data-testid="day-back"><ChevronLeft className="h-5 w-5" /></Button>
        <label className="relative flex h-11 min-w-0 flex-1 items-center justify-center rounded-md border border-slate-300 bg-white px-3 text-sm sm:max-w-xs"><span className="truncate"><b className="font-semibold text-slate-900">{dayName(day)}</b> <span className="text-slate-600">{fmtDate(day)}</span></span><input type="date" value={day} max={todayISO()} onChange={(e) => e.target.value && go(e.target.value)} aria-label="Day" className="absolute inset-0 h-full w-full cursor-pointer opacity-0" data-testid="day-date" /></label>
        <Button variant="outline" size="icon" className="h-11 w-11 shrink-0" disabled={day >= todayISO()} onClick={() => go(addDaysISO(day, 1))} aria-label="The day after" data-testid="day-next"><ChevronRight className="h-5 w-5" /></Button>
      </div>
      <div className={`space-y-4 transition-opacity ${moving ? 'opacity-50' : ''}`}>
        <section className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 lg:grid-cols-4" data-testid="day-figures">{big.map(([l, v, sub, k]) => (
          <div key={k} className="bg-white p-4" data-testid={`day-${k}`}><p className="text-xs font-medium text-slate-500">{l}</p><p className={`mt-1 font-['Outfit'] text-2xl font-semibold tabular-nums tracking-tight ${tone(v)}`}>{rupees(v)}</p><p className="mt-0.5 text-xs text-slate-500">{sub}</p></div>))}</section>
        {s?.looks?.length > 0 && <Card title={d.today ? 'To look at' : 'What waited that evening'} className="!border-amber-200 !bg-amber-50/70" testid="day-looks"><ul>{s.looks.map((x) => <li key={x.text}><Link to={x.link} className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900 hover:underline"><span className="flex-1">{x.text}</span><ChevronRight className="h-4 w-4 shrink-0 text-slate-400" /></Link></li>)}</ul></Card>}
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title={d.today ? `${m.label} so far` : `1 to ${Number(d.date.slice(8))} ${m.label}`} testid="day-month">
            <dl className="grid grid-cols-2 gap-3">{[['Sales', m.sales], ['Received', m.received], ['Spent', m.spent], ['Profit', m.profit]].map(([l, v]) => <div key={l}><dt className="text-xs text-slate-500">{l}</dt><dd className={`text-lg font-semibold tabular-nums ${tone(v)}`}>{rupees(v)}</dd></div>)}</dl>
            {m.unknown > 0 && <p className="mt-2 text-xs text-slate-500">The profit leaves out {rupees(m.unknown)} of sales whose cost isn’t known. <Link to="/dashboard/data-check?group=costs" className="font-medium text-emerald-700 underline">Enter the costs</Link></p>}
          </Card>
          {s ? <Card title={d.today ? 'In hand now' : 'In hand that evening'} testid="day-hand"><dl className="grid grid-cols-2 gap-3">
            <div><dt className="text-xs text-slate-500">Cash</dt><dd className={`text-lg font-semibold tabular-nums ${tone(s.cash)}`}>{rupees(s.cash)}</dd></div>
            <div><dt className="text-xs text-slate-500">Bank</dt><dd className="text-lg font-semibold tabular-nums">{s.bank == null ? '—' : <span className={tone(s.bank)}>{rupees(s.bank)}</span>}</dd></div>
            {s.overdraft && <div><dt className="text-xs text-slate-500">Overdraft left to use</dt><dd className="text-lg font-semibold tabular-nums">{s.overdraft.entered ? rupees(s.overdraft.available) : '—'}</dd><dd className="text-xs text-slate-500">of {rupees(s.overdraft.limit)}</dd></div>}
            <div><dt className="text-xs text-slate-500">Customers owe</dt><dd className="text-lg font-semibold tabular-nums">{rupees(s.owed)}</dd>{s.late > 0 && <dd className="text-xs text-rose-700">{rupees(s.late)} of it late</dd>}</div></dl></Card>
            : <Card title="In hand that evening" testid="day-hand"><p className="text-sm text-slate-600">Nothing was kept that evening, so only what the records say about the day is shown.</p></Card>}
        </div>
        <Fortnight days={d.days} day={day} onPick={go} />
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Sold" testid="day-sold"><Records rows={d.revenue.list} empty="Nothing was sold." /></Card>
          <Card title="Money received" testid="day-in"><Records rows={d.received.list} empty="No money came in." /></Card>
          <Card title="Spent" testid="day-out" sub={d.profit.for_sites > 0 ? `${rupees(d.profit.for_sites)} of it for sites, which counts in the project’s own profit` : undefined}><Records rows={d.spent.list} empty="Nothing was spent." /></Card>
          <Card title="Work" testid="day-work"><ul className="space-y-1.5 text-sm text-slate-800">
            <li>{d.work.finished ? `${d.work.finished} ${d.work.finished === 1 ? 'installation' : 'installations'} finished, ${d.work.kw} kW` : 'No installation was finished'}{d.work.sites > 0 && `; work on ${d.work.sites} ${d.work.sites === 1 ? 'site' : 'sites'}`}</li>
            <li>{d.work.leads || 'No'} new {d.work.leads === 1 ? 'lead' : 'leads'}, {d.work.calls || 'no'} {d.work.calls === 1 ? 'call or visit' : 'calls and visits'} to leads</li>
            {s && <li>{s.people.day_off ? `${s.people.day_off}, ${s.people.present} came to work` : `${s.people.present} of ${s.people.expected} at work`}{s.people.missing.length > 0 && !s.people.day_off && <span className="block text-xs text-slate-500">Not marked present: {s.people.missing.join(', ')}</span>}</li>}
            {s && s.people.reports_due > 0 && <li>{s.people.reports} of {s.people.reports_due} daily reports{s.people.no_report.length > 0 && <span className="block text-xs text-slate-500">Still to come: {s.people.no_report.join(', ')}</span>}</li>}
            {s?.promised_tomorrow?.length > 0 && <li>Promised for the next day: {s.promised_tomorrow.map((x) => `${x.who} ${rupees(x.amount)}`).join(', ')}</li>}</ul>
            {d.work.finished_list.length > 0 && <div className="mt-2 border-t border-slate-100"><Records rows={d.work.finished_list} /></div>}</Card>
        </div>
        <p className="flex flex-wrap items-center gap-x-3 text-xs text-slate-500">{d.today ? 'Worked out now from what is entered so far.' : d.kept_at ? `Kept on ${new Date(d.kept_at).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}.` : 'Worked out now from the records of that day.'}
          {!d.today && d.kept_at && <button type="button" onClick={again} disabled={busy} className="inline-flex min-h-[44px] items-center gap-1 font-medium text-emerald-700 underline" data-testid="day-again"><RefreshCw className={`h-3.5 w-3.5 ${busy ? 'animate-spin' : ''}`} />Work it out again, for what was entered late</button>}</p>
      </div>
      <Setup open={setup} now={d.settings} onClose={() => setSetup(false)} onDone={load} />
    </div>
  );
}
