/* Accounts → Overview: what is in hand, in the bank and still to come; this month and the last six; the latest movements. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDownLeft, ArrowUpRight, Banknote, ChevronRight, GitCompareArrows, Landmark, Trash2, Users, Wallet } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { toast } from 'sonner';
import { accountsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import Can from '../Can';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Card, Loading, errText, fmtDate, inrShort } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import { money } from './bits';

const IN = '#257de0', OUT = '#f47230';
const SHORT = { day: 'numeric', month: 'short' };
const AGE = ['#84b9f3', '#338ced', '#1b64be', '#0e3d7e'];       // older = darker

export function AgeBar({ bands, total, picked, onPick }) {
  if (!total) return null;
  return (
    <div>
      <div className="flex h-2.5 gap-0.5 overflow-hidden rounded-full bg-slate-100">{bands.map((b, i) => b.value > 0 && <div key={b.key} style={{ width: `${(b.value / total) * 100}%`, background: AGE[i] }} title={`${b.label}: ${money(b.value)}`} />)}</div>
      <ul className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-slate-600">
        {bands.map((b, i) => { const line = <><span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: AGE[i] }} /><span className="flex-1 truncate text-left">{b.label}</span><span className="tabular-nums text-slate-900">{inrShort(b.value)}</span></>; return <li key={b.key}>{onPick && b.value > 0 ? <button type="button" onClick={() => onPick(picked === b.key ? '' : b.key)} aria-pressed={picked === b.key} className={`flex w-full items-center gap-1.5 rounded px-1 py-1 ${picked === b.key ? 'bg-slate-900/5 font-medium text-slate-900 ring-1 ring-slate-300' : 'hover:bg-slate-50'}`} data-testid={`age-${b.key}`}>{line}</button> : <span className={`flex items-center gap-1.5 ${onPick ? 'px-1 py-1' : ''}`}>{line}</span>}</li>; })}
      </ul>
    </div>
  );
}

/** The last count, then everything since: how the figure is made up. */
function BookSheet({ wallet, onClose, onChanged }) {
  const { can } = useAuth();
  const [b, setB] = useState(null);
  const load = useCallback(() => accountsAPI.cashBook(wallet).then((r) => setB(r.data)).catch((e) => { toast.error(errText(e)); onClose(); }), [wallet, onClose]);
  useEffect(() => { if (wallet) { setB(null); load(); } }, [wallet, load]);
  const cash = wallet === 'cash';
  const drop = async (l) => {
    if (!(await confirmAction({ title: `Delete this ${money(l.amount)} entry?`, message: `${l.what}. Both accounts change back.`, confirmLabel: 'Delete', tone: 'danger' }))) return;
    try { await accountsAPI.delete(l.ref); toast.success('Deleted'); load(); onChanged(); } catch (e) { toast.error(errText(e, 'Could not delete it')); }
  };
  return (
    <Sheet open={!!wallet} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-md" data-testid="book-sheet">
        <SheetHeader><SheetTitle className="font-['Outfit']">{cash ? 'Cash book' : 'Bank book'}</SheetTitle><SheetDescription className="text-xs">{cash ? 'From the last cash count' : 'From the last balance entered'}, newest first</SheetDescription></SheetHeader>
        {!b ? <Loading /> : (
          <ul className="mt-4 divide-y divide-slate-100 text-sm">
            <li className="flex items-baseline justify-between py-2.5 font-medium"><span>Now</span><span className="font-['Outfit'] text-lg tabular-nums">{money(b.amount)}</span></li>
            {[...b.lines].reverse().map((l, i) => (
              <li key={`${l.ref}-${i}`} className="flex items-start gap-3 py-2.5">
                <div className="min-w-0 flex-1"><p className="truncate text-slate-800">{l.what}</p><p className="text-xs text-slate-500">{fmtDate(l.date, SHORT)}, {l.kind}{l.by ? `, ${l.by}` : ''}</p></div>
                {l.mode === 'transfer' && can('module_credits', 'delete') && <button type="button" onClick={() => drop(l)} aria-label="Delete this entry" className="-m-1 p-1 text-slate-400 hover:text-rose-600"><Trash2 className="h-4 w-4" /></button>}
                <div className="shrink-0 text-right tabular-nums"><p className={l.dir === 'in' ? 'text-emerald-700' : 'text-slate-900'}>{l.dir === 'in' ? '+' : '−'}{money(l.amount)}</p><p className="text-xs text-slate-500">{money(l.balance)}</p></div>
              </li>
            ))}
            <li className="flex items-baseline justify-between py-2.5 text-slate-600"><span>{b.counted == null ? 'Never counted' : `${cash ? 'Counted' : 'Balance entered'} on ${fmtDate(b.counted_on, SHORT)}${b.counted_by ? ` by ${b.counted_by}` : ''}`}</span><span className="tabular-nums">{money(b.counted)}</span></li>
          </ul>
        )}
      </SheetContent>
    </Sheet>
  );
}

function WalletCard({ icon: Icon, title, b, onCount, onOpen, testid }) {
  const cash = b.wallet === 'cash';
  const days = b.counted_on ? Math.round((Date.now() - new Date(`${b.counted_on}T00:00:00`)) / 86400000) : null;
  return (
    <section className="flex flex-col rounded-xl border border-slate-200 bg-white p-4" data-testid={testid}>
      <p className="flex items-center gap-1.5 text-sm font-medium text-slate-600"><Icon className="h-4 w-4" />{title}</p>
      <p className={`mt-1 font-['Outfit'] text-3xl font-semibold tabular-nums tracking-tight ${b.amount < 0 ? 'text-rose-700' : 'text-slate-900'}`} data-testid={`${testid}-amount`}>{b.counted == null && !b.movements ? '—' : money(b.amount)}</p>
      <p className="mt-1 flex-1 text-xs leading-relaxed text-slate-500">
        {b.counted == null ? (cash ? 'Count the cash once, and this keeps itself up to date.' : 'Enter the balance once, and this keeps itself up to date.')
          : <>{cash ? 'Counted' : 'Entered as'} {money(b.counted)} on {fmtDate(b.counted_on, SHORT)}{b.cash_in > 0 && `, ${money(b.cash_in)} in`}{b.cash_out > 0 && `, ${money(b.cash_out)} out`}{b.cash_in > 0 || b.cash_out > 0 ? ' since.' : '. Nothing entered since.'}{days > 30 ? ` That was ${days} days ago, so check it again.` : ''}</>}
        {b.amount < 0 && ' More went out than came in, so something wasn’t entered.'}
      </p>
      <div className="mt-3 flex gap-2">
        <Can module="module_credits" action="create"><Button variant="outline" size="sm" className="h-9" onClick={onCount} data-testid={`${testid}-count`}>{cash ? 'Count cash' : 'Enter balance'}</Button></Can>
        {b.movements > 0 && <Button variant="ghost" size="sm" className="h-9 text-slate-600" onClick={onOpen} data-testid={`${testid}-book`}>See {b.movements} {b.movements === 1 ? 'entry' : 'entries'}</Button>}
      </div>
    </section>
  );
}

/** The overdraft: the limit, what is used and what is left, each on its own. */
export function OverdraftCard({ x, onEnter }) {
  const days = x.as_of ? Math.round((Date.now() - new Date(`${x.as_of}T00:00:00`)) / 86400000) : null;
  const pct = Math.min(100, Math.max(0, x.used_pct || 0));
  return (
    <section className="flex flex-col rounded-xl border border-slate-200 bg-white p-4" data-testid="overdraft-card">
      <p className="flex items-center gap-1.5 text-sm font-medium text-slate-600"><Landmark className="h-4 w-4 shrink-0" /><span className="truncate">Overdraft, left to use</span></p>
      {x.entered ? <>
        <p className={`mt-1 font-['Outfit'] text-3xl font-semibold tabular-nums tracking-tight ${x.available < 0 ? 'text-rose-700' : 'text-slate-900'}`} data-testid="overdraft-available">{money(x.available)}</p>
        <div className="mt-2 h-2.5 overflow-hidden rounded-full bg-slate-100" role="img" aria-label={`${x.used_pct}% of the limit is used`}><div className={`h-full rounded-full ${pct >= 90 ? 'bg-rose-500' : 'bg-amber-500'}`} style={{ width: `${pct}%` }} /></div>
        <dl className="mt-2 grid grid-cols-2 gap-2 text-xs text-slate-600"><div><dt>Used</dt><dd className="font-medium tabular-nums text-slate-900" data-testid="overdraft-used">{money(x.used)}</dd></div><div className="text-right"><dt>Limit</dt><dd className="font-medium tabular-nums text-slate-900" data-testid="overdraft-limit">{money(x.limit)}</dd></div></dl>
        <p className="mt-2 flex-1 text-xs leading-relaxed text-slate-500">{x.name}. {x.moves > 0 ? `The bank said ${money(x.stated)} used on ${fmtDate(x.as_of, SHORT)}, and ${x.moves} ${x.moves === 1 ? 'entry' : 'entries'} since` : `From the bank statement of ${fmtDate(x.as_of, SHORT)}`}.{x.interest_month > 0 && ` Interest is about ${inrShort(x.interest_month)} a month.`}{days > 15 ? ` That was ${days} days ago, so enter it again.` : ''}</p>
      </> : <>
        <p className="mt-1 font-['Outfit'] text-3xl font-semibold text-slate-900">—</p>
        <p className="mt-1 flex-1 text-xs leading-relaxed text-slate-500">The limit is {money(x.limit)}. Enter once how much of it is used, and this keeps itself up to date.</p>
      </>}
      <div className="mt-3 flex gap-2">
        <Can module="module_loans" action="edit"><Button variant="outline" size="sm" className="h-9" onClick={onEnter} data-testid="overdraft-enter">Enter balance</Button></Can>
        <Button asChild variant="ghost" size="sm" className="h-9 text-slate-600"><Link to={`/dashboard/loans?loan=${x.id}`}>See entries</Link></Button>
      </div>
    </section>
  );
}

const Tip = ({ active, payload, label }) => active && payload?.length ? (
  <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-md"><p className="mb-1 font-medium text-slate-900">{label}</p>{payload.map((p) => <p key={p.dataKey} className="flex items-center justify-between gap-4 text-slate-600"><span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm" style={{ background: p.fill }} />{p.dataKey === 'in' ? 'In' : 'Out'}</span><span className="tabular-nums text-slate-900">{money(p.value)}</span></p>)}</div>
) : null;

export default function Overview({ refresh, onCount, goto }) {
  const { user } = useAuth();
  const [d, setD] = useState(null);
  const [book, setBook] = useState(null);
  const [failed, setFailed] = useState('');
  const load = useCallback(() => accountsAPI.overview().then((r) => { setD(r.data); setFailed(''); }).catch((e) => setFailed(errText(e, 'Could not load the accounts'))), []);
  useEffect(() => { load(); }, [load, refresh]);
  const closeBook = useCallback(() => setBook(null), []);
  if (failed && !d) return <div className="py-16 text-center"><p className="text-sm text-slate-600">{failed}</p><Button variant="outline" className="mt-3" onClick={load}>Try again</Button></div>;
  if (!d) return <Loading />;
  const { cash, bank, overdrafts = [], owed, month, months, recent } = d;
  const used = months.some((m) => m.in || m.out);
  const od = overdrafts.filter((x) => x.entered);
  const usable = cash.amount + bank.amount + od.reduce((t, x) => t + x.available, 0);
  return (
    <div className="space-y-4" data-testid="accounts-overview">
      {d.looks_like_receipts > 0 && user?.role === 'admin' && (
        <Link to="/dashboard/data-check" className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950 hover:border-amber-300" data-testid="fix-receipts">
          <span className="flex-1">{d.looks_like_receipts === 1 ? 'One older entry was' : `${d.looks_like_receipts} older entries were`} typed as a balance but {d.looks_like_receipts === 1 ? 'looks' : 'look'} like money received, so the cash and bank figures are off. Put {d.looks_like_receipts === 1 ? 'it' : 'them'} right on Data check.</span><ChevronRight className="h-4 w-4 shrink-0" />
        </Link>
      )}
      {d.odoo_differs > 0 && <Link to="/dashboard/odoo-match" className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-800 hover:border-slate-300" data-testid="odoo-differs"><GitCompareArrows className="h-4 w-4 shrink-0 text-amber-700" /><span className="flex-1">Odoo and Sensoper differ in {d.odoo_differs} {d.odoo_differs === 1 ? 'place' : 'places'}</span><ChevronRight className="h-4 w-4 shrink-0 text-slate-400" /></Link>}
      <div className={`grid gap-3 ${overdrafts.length ? 'md:grid-cols-2 xl:grid-cols-4' : 'lg:grid-cols-3'}`}>
        <WalletCard icon={Wallet} title="Cash in hand" b={cash} onCount={() => onCount('cash', cash.amount)} onOpen={() => setBook('cash')} testid="wallet-cash" />
        <WalletCard icon={Banknote} title="Bank balance" b={bank} onCount={() => onCount('bank', bank.amount)} onOpen={() => setBook('bank')} testid="wallet-bank" />
        {overdrafts.map((x) => <OverdraftCard key={x.id} x={x} onEnter={() => onCount('od', x.entered ? x.used : null, x)} />)}
        <section className="rounded-xl border border-slate-200 bg-white p-4" data-testid="owed-card">
          <button type="button" onClick={() => goto('dues')} className="flex w-full items-center gap-1.5 text-left text-sm font-medium text-slate-600 hover:text-slate-900"><Users className="h-4 w-4" />Customers owe you<ChevronRight className="ml-auto h-4 w-4 text-slate-400" /></button>
          <p className="mt-1 font-['Outfit'] text-3xl font-semibold tabular-nums tracking-tight text-slate-900" data-testid="owed-total">{money(Math.round(owed.total))}</p>
          <p className="mb-3 mt-1 text-xs text-slate-500">{owed.bills} {owed.bills === 1 ? 'bill' : 'bills'}{owed.overdue > 0 ? `, ${inrShort(owed.overdue)} of it late` : ', none late'}{owed.running > 0 ? `. ${inrShort(owed.running)} more to collect on ${owed.running_projects} running ${owed.running_projects === 1 ? 'project' : 'projects'}` : ''}.</p>
          <AgeBar bands={owed.bands} total={owed.total} />
        </section>
      </div>
      {od.length > 0 && bank.counted != null && <p className="rounded-xl bg-slate-100 px-4 py-3 text-sm text-slate-700" data-testid="usable">You can pay up to <b className="font-['Outfit'] font-semibold tabular-nums text-slate-900">{money(usable)}</b> today: {money(cash.amount)} cash, {money(bank.amount)} in the bank and {money(usable - cash.amount - bank.amount)} left on the overdraft.</p>}
      <div className="grid gap-3 lg:grid-cols-5">
        <Card className="lg:col-span-3" title={`${month.label} so far`} testid="month-card">
          <div className="grid grid-cols-3 gap-3 border-b border-slate-100 pb-3">
            {[['Money in', month.in, 'in'], ['Money out', month.out, 'out'], [month.in - month.out >= 0 ? 'Left over' : 'More out than in', Math.abs(month.in - month.out)]].map(([l, v, to]) => (
              <button key={l} type="button" disabled={!to} onClick={() => to && goto(to)} className="text-left enabled:hover:opacity-80"><span className="flex items-center gap-1.5 text-xs text-slate-500">{to && <span className="h-2 w-2 rounded-sm" style={{ background: to === 'in' ? IN : OUT }} />}{l}</span><span className="block font-['Outfit'] text-lg font-semibold tabular-nums text-slate-900">{money(Math.round(v))}</span></button>
            ))}
          </div>
          {used ? (
            <div className="h-56 pt-3 lg:h-72"><ResponsiveContainer width="100%" height="100%"><BarChart data={months} margin={{ top: 4, right: 0, left: 0, bottom: 0 }} barGap={2}>
              <CartesianGrid vertical={false} stroke="#eef2f6" /><XAxis dataKey="label" tickLine={false} axisLine={false} tick={{ fontSize: 12, fill: '#64748b' }} /><YAxis tickLine={false} axisLine={false} width={62} tick={{ fontSize: 11, fill: '#64748b' }} tickFormatter={inrShort} />
              <Tooltip content={<Tip />} cursor={{ fill: '#f8fafc' }} /><Bar dataKey="in" fill={IN} radius={[4, 4, 0, 0]} maxBarSize={22} /><Bar dataKey="out" fill={OUT} radius={[4, 4, 0, 0]} maxBarSize={22} />
            </BarChart></ResponsiveContainer></div>
          ) : <p className="py-8 text-center text-sm text-slate-500">No payments entered in the last six months.</p>}
        </Card>
        <Card className="lg:col-span-2" title="Latest entries" testid="recent-card">
          {recent.length ? <ul className="divide-y divide-slate-100">{recent.map((r) => (
            <li key={`${r.kind}-${r.id}-${r.item ?? ''}`} className="flex items-center gap-3 py-2">
              <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${r.dir === 'in' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'}`}>{r.dir === 'in' ? <ArrowDownLeft className="h-4 w-4" /> : <ArrowUpRight className="h-4 w-4" />}</span>
              <div className="min-w-0 flex-1"><p className="truncate text-sm text-slate-800">{r.what}</p><p className="text-xs text-slate-500">{fmtDate(r.day, SHORT)}</p></div>
              <span className={`shrink-0 text-sm font-medium tabular-nums ${r.dir === 'in' ? 'text-emerald-700' : 'text-slate-900'}`}>{r.dir === 'in' ? '+' : '−'}{money(r.amount)}</span>
            </li>))}</ul> : <p className="py-6 text-center text-sm text-slate-500">Nothing entered yet.</p>}
        </Card>
      </div>
      <BookSheet wallet={book} onClose={closeBook} onChanged={load} />
    </div>
  );
}
