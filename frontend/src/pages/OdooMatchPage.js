/* Match with Odoo: the same bill, payment or purchase in Odoo and here, and where the two differ. What matches what is worked out in
 * backend/odoo_match.py; this page shows it and lets people settle a difference. Nothing is ever changed in Odoo. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ArrowRight, CheckCircle2, Download, ExternalLink, GitCompareArrows, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { odooMatchAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Switch } from '../components/ui/switch';
import { Card, Chip, Empty, Loading, PageHeader, box, errText, fmtDate, todayISO } from '../components/kit/PageBits';
import { FormDialog } from '../components/kit/FormDialog';
import { askReason, confirmAction } from '../components/kit/confirm';
import { money } from '../components/accounts/bits';
import { ReceiveDialog } from '../components/accounts/MoneyDialogs';
import { odooLink } from '../components/odoo/FromOdoo';

const D = { day: 'numeric', month: 'short', year: '2-digit' };
const STATE = { differs: ['Differs', 'amber'], maybe: ['Maybe the same', 'blue'], only_odoo: ['Only in Odoo', 'violet'], only_here: ['Only here', 'slate'], not_billed: ['No bill in Odoo', 'amber'], same: ['Same', 'green'], order: ['Odoo order, shown here', 'green'], fine: ['Left as it is', 'slate'] };
const OPEN = ['differs', 'maybe', 'only_odoo', 'only_here', 'not_billed'];
const GLANCE = [['billed', 'Billed to customers'], ['received', 'Received'], ['owed', 'Customers still owe'], ['bought', 'Bought'], ['paid', 'Paid to suppliers']];
const MODEL = (o) => (o.kind === 'product' ? 'product.product' : o.kind === 'payment' ? 'account.payment' : 'account.move');
const plain = (v) => Number(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 });
const DIFF = {
  total: (d) => `The total is ${money(d.odoo)} in Odoo, ${money(d.here)} here.`, paid: (d) => `Paid so far: ${money(d.odoo)} in Odoo, ${money(d.here)} here.`, gst: (d) => `The GST is ${money(d.odoo)} in Odoo, ${money(d.here)} here.`,
  order: (d) => `The order is ${money(d.here)}, but ${money(d.odoo)} is billed in Odoo.`, gst_rate: (d) => `GST rate: ${plain(d.odoo)}% in Odoo, ${plain(d.here)}% here.`, cost: (d) => `Cost: ${money(d.odoo)} in Odoo, ${money(d.here)} here.`,
  price: (d) => `Selling price: ${money(d.odoo)} in Odoo, ${money(d.here)} here.`, stock: (d) => `Stock: ${plain(d.odoo)} in Odoo, ${plain(d.here)} here.`,
  returned: () => 'The goods came back here, but Odoo has no credit note for it.', cancelled: () => 'It is cancelled here, but not in Odoo.',
};
/** Paid in Odoo, but no payment record there to copy (it was matched on the bank statement): what to enter here. */
const unpaidHere = (r) => { const f = r.diffs.find((x) => x.what === 'paid' && x.odoo > x.here); return f && ['sale', 'project', 'credit', 'amc'].includes(r.here?.kind) && !(r.payments || []).length ? Math.min(f.odoo - f.here, r.here.left) : 0; };
const key = (r) => `${r.odoo?.id || ''}|${r.here?.id || ''}`;

function Side({ label, x, url, items }) {
  if (!x) return <div className="text-xs text-slate-400">{label}: nothing</div>;
  const out = url && x.odoo_id ? odooLink(url, MODEL(x), x.odoo_id) : null;
  return (
    <div className="flex items-baseline gap-2 text-xs text-slate-600">
      <span className="w-10 shrink-0 text-slate-500">{label}</span>
      <span className="min-w-0 flex-1">{x.link ? <Link to={x.link} className="font-medium text-slate-900 hover:underline">{x.number || x.label}</Link> : <span className="font-medium text-slate-900">{x.number || x.label}</span>}{x.day ? `, ${fmtDate(x.day, D)}` : ''}{x.ref && x.ref !== x.number ? `, ref. ${String(x.ref).slice(0, 40)}` : ''}{out && <a href={out} target="_blank" rel="noopener noreferrer" className="ml-1.5 inline-flex items-center gap-0.5 text-violet-800 hover:underline">Open<ExternalLink className="h-3 w-3" /></a>}</span>
      {!items && <span className="shrink-0 tabular-nums text-slate-900">{money(x.amount)}</span>}
    </div>
  );
}

export default function OdooMatchPage() {
  const { isAdmin, can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const tab = sp.get('tab') || 'sales';
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState('');
  const [start, setStart] = useState('');
  const [show, setShow] = useState('open');
  const [busy, setBusy] = useState('');
  const [pick, setPick] = useState(null);           // choosing by hand which record here it is
  const [pay, setPay] = useState(null);
  const [all, setAll] = useState(false);
  const load = useCallback(() => odooMatchAPI.look({ section: tab, start: start || undefined }).then((r) => { setD(r.data); setFailed(''); }).catch((e) => setFailed(errText(e, 'Could not compare'))), [tab, start]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { setShow('open'); setAll(false); }, [tab]);
  useLiveRefresh(['odoo', 'money', 'purchases'], load);
  const rows = useMemo(() => d?.rows?.[tab] || [], [d, tab]);
  const shown = useMemo(() => rows.filter((r) => { const s = r.fine && OPEN.includes(r.state) ? 'fine' : r.state; return show === 'open' ? OPEN.includes(s) : show === 'same' ? ['same', 'order'].includes(s) : s === show; }), [rows, show]);
  if (failed) return <div className="mx-auto max-w-4xl px-4 py-5"><Empty title={failed}><Button variant="outline" onClick={load}>Try again</Button></Empty></div>;
  if (!d) return <Loading />;
  const s = d.settings, sec = d.sections.find((x) => x.key === tab) || {}, mayAdd = can('module_credits', 'create'), mayEdit = can('module_credits', 'edit');
  const anyOn = d.sections.some((x) => x.on);
  const act = async (id, fn, quiet) => { setBusy(id); try { const r = await fn(); if (!quiet) toast.success(r.data.message); await load(); return true; } catch (e) { toast.error(errText(e, 'That didn’t work')); return false; } finally { setBusy(''); } };
  const decide = (r, say, note = '') => act(key(r), () => odooMatchAPI.decide({ odoo: r.odoo?.id, here: r.here?.id, say, note }));
  const leave = async (r) => { const note = await askReason({ title: 'Leave it as it is?', message: 'It stays different, and isn’t listed here again.', label: 'Why is it right?', placeholder: 'Entered in Odoo only, a discount given here…', confirmLabel: 'Leave it', tone: 'default' }); if (note) decide(r, 'fine', note); };
  const owing = shown.filter((r) => tab === 'sales' && r.state === 'only_odoo' && r.odoo.left >= 1);
  const addAll = async () => {
    if (!(await confirmAction({ title: `Add ${owing.length} unpaid Odoo bills here?`, message: `${money(owing.reduce((t, r) => t + r.odoo.left, 0))} is added to what customers owe.`, confirmLabel: 'Add them' }))) return;
    setBusy('all'); let n = 0;
    for (const r of owing) { try { await odooMatchAPI.addDue(r.odoo.odoo_id); n += 1; } catch (e) { toast.error(`${r.odoo.number}: ${errText(e)}`); } }
    toast.success(`${n} added to customer dues`); setBusy(''); load();
  };
  const saveStart = async (v) => { setStart(v); if (isAdmin && v) { try { await odooMatchAPI.settings({ start: v }); } catch (e) { toast.error(errText(e)); } } };
  const count = async (v) => {
    if (v && !(await confirmAction({ title: 'Count Odoo’s money here?', message: 'Bills and payments that are only in Odoo are added to customer dues, money in and money out, and move cash in hand and the bank balance. What is in both counts once. You can switch it off again.', confirmLabel: 'Count it' }))) return;
    act('count', async () => { await odooMatchAPI.settings({ count: v }); return { data: { message: v ? 'Odoo’s money counts here now' : 'Only what is entered here counts' } }; });
  };
  const filters = [['open', `To settle (${sec.open || 0})`], ...OPEN.filter((k) => sec[k]).map((k) => [k, `${STATE[k][0]} (${sec[k]})`]), ['same', `Same (${(sec.same || 0) + (sec.order || 0)})`], ...(sec.fine ? [['fine', `Left as it is (${sec.fine})`]] : [])];
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="odoo-match-page">
      <PageHeader icon={GitCompareArrows} title="Match with Odoo" sub={d.checked ? `Compared after the last sync, ${new Date(d.checked).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}` : 'Odoo’s bills and payments beside the ones entered here'}>
        <Button asChild variant="outline" className="h-10"><Link to="/dashboard/reports?type=odoo_match"><Download className="mr-1.5 h-4 w-4" />Report</Link></Button>
      </PageHeader>
      {!anyOn ? <Empty icon={GitCompareArrows} title="Odoo’s bills and payments aren’t synced yet" text="Switch on “Invoices & bills” and “Payments” on the Odoo sync page. They come in with the next sync."><Button asChild className="h-10 bg-emerald-600 text-white hover:bg-emerald-700"><Link to="/dashboard/odoo">Open Odoo sync</Link></Button></Empty> : <>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-slate-700"><label className="flex items-center gap-2">Compare from<input type="date" max={todayISO()} value={start || s.from} onChange={(e) => e.target.value && saveStart(e.target.value)} className={box('h-10 w-auto')} data-testid="match-from" /></label></div>
        {d.glance && <Card title="Both systems at a glance" sub={d.glance.drafts ? `${d.glance.drafts} bill${d.glance.drafts === 1 ? ' is' : 's are'} still a draft in Odoo and not counted` : undefined} testid="match-glance">
          <div className="-mx-1 overflow-x-auto px-1"><table className="w-full text-sm"><thead><tr className="border-b border-slate-200 text-xs text-slate-500"><th className="py-1.5 text-left font-medium" /><th className="py-1.5 pl-3 text-right font-medium">Odoo</th><th className="py-1.5 pl-3 text-right font-medium">Here</th><th className="py-1.5 pl-3 text-right font-medium">Difference</th></tr></thead>
            <tbody className="tabular-nums">{GLANCE.map(([k, l]) => { const o = d.glance.odoo[k] || 0, h = d.glance.here[k] || 0, off = Math.round(o - h); return <tr key={k} className="border-b border-slate-100 last:border-0"><td className="py-1.5 text-slate-700">{l}</td><td className="whitespace-nowrap py-1.5 pl-3 text-right">{money(Math.round(o))}</td><td className="whitespace-nowrap py-1.5 pl-3 text-right">{money(Math.round(h))}</td><td className={`whitespace-nowrap py-1.5 pl-3 text-right ${Math.abs(off) > 1 ? 'font-medium text-amber-800' : 'text-emerald-700'}`}>{Math.abs(off) > 1 ? money(Math.abs(off)) : 'Same'}</td></tr>; })}</tbody></table></div>
          {isAdmin && <label className="mt-3 flex items-start gap-3 border-t border-slate-100 pt-3"><Switch checked={s.count} onCheckedChange={count} disabled={busy === 'count'} data-testid="match-count" /><span className="text-sm"><b className="font-medium text-slate-900">Count Odoo’s money in Accounts</b><span className="block text-slate-600">{s.count ? 'What is only in Odoo is in customer dues, money in and money out here, each once.' : 'Off: Accounts shows only what is entered here.'}</span></span></label>}
        </Card>}
        <div className="-mx-4 overflow-x-auto px-4"><div className="flex min-w-max gap-1.5" role="tablist" aria-label="What to compare">{d.sections.map((x) => <button key={x.key} type="button" role="tab" aria-selected={tab === x.key} disabled={!x.on} onClick={() => setSp({ tab: x.key }, { replace: true })} data-testid={`match-tab-${x.key}`}
          className={`flex h-10 items-center gap-1.5 rounded-lg border px-3 text-sm disabled:opacity-40 ${tab === x.key ? 'border-emerald-600 bg-emerald-50 font-medium text-emerald-900' : 'border-slate-200 bg-white text-slate-700'}`}>{x.label}{x.on && (x.open ? <span className="rounded-full bg-amber-100 px-1.5 text-xs font-semibold text-amber-900">{x.open}</span> : <CheckCircle2 className="h-4 w-4 text-emerald-600" />)}</button>)}</div></div>
        <div className="flex flex-wrap items-center gap-2"><select value={show} onChange={(e) => { setShow(e.target.value); setAll(false); }} aria-label="Which ones" className={box('w-auto pr-8')} data-testid="match-show">{filters.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          {owing.length > 1 && mayAdd && <Button variant="outline" className="h-11" disabled={!!busy} onClick={addAll} data-testid="match-add-all">{busy === 'all' && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Add all {owing.length} unpaid bills here</Button>}</div>
        {shown.length === 0 ? <Empty icon={CheckCircle2} title={show === 'open' ? 'Nothing to settle' : 'Nothing here'} text={show === 'open' ? `Everything in ${String(sec.label).toLowerCase()} is the same in Odoo and here, or was looked at.` : undefined} /> : (
          <Card className="!p-0" testid="match-rows"><ul className="divide-y divide-slate-100">{(all ? shown : shown.slice(0, 60)).map((r) => { const [label, tone] = STATE[r.fine && OPEN.includes(r.state) ? 'fine' : r.state], x = r.odoo || r.here, b = busy === key(r), said = r.fine && OPEN.includes(r.state); return (
            <li key={key(r)} className="space-y-1.5 px-4 py-3" data-testid={`match-${r.odoo?.odoo_id || r.here?.ref_id || r.here?.id}`}>
              <div className="flex items-start gap-2"><p className="min-w-0 flex-1 text-sm font-medium text-slate-900">{x.who}</p><Chip tone={tone}>{r.state === 'order' && !r.here ? 'On an Odoo order' : label}</Chip></div>
              {tab === 'items' ? <Side label="Item" x={r.here} items /> : <><Side label="Odoo" x={r.odoo} url={s.url} /><Side label="Here" x={r.here} /></>}
              {r.diffs.length > 0 && <ul className="text-sm text-amber-900">{r.diffs.map((f) => <li key={f.what}>{DIFF[f.what]?.(f)}</li>)}</ul>}
              {r.state === 'only_odoo' && tab === 'sales' && !said && <p className="text-sm text-slate-600">{r.odoo.left >= 1 ? `${money(r.odoo.left)} is still to be paid on it.` : 'It is paid in full in Odoo.'}</p>}
              {r.state === 'not_billed' && <p className="text-sm text-slate-600">{tab === 'sales' ? 'The order is confirmed in Odoo, but no invoice was made there.' : 'The goods came in, but the supplier’s bill isn’t in Odoo.'}</p>}
              {r.state === 'only_here' && !said && <p className="text-sm text-slate-600">{r.twin ? `It is ${r.twin} in Odoo, without the supplier’s bill there.` : 'Not found in Odoo. Enter it there, or leave it.'}</p>}
              {said && <p className="text-sm text-slate-600">Left as it is by {r.fine.by}{r.fine.note ? `: ${r.fine.note}` : ''}</p>}
              {(mayEdit || mayAdd) && <div className="flex flex-wrap gap-2 pt-0.5">
                {b && <Loader2 className="h-5 w-5 animate-spin self-center text-emerald-600" />}
                {!b && said && mayEdit && <Button size="sm" variant="outline" className="h-9" onClick={() => decide(r, 'undo')}>Look at it again</Button>}
                {!b && !said && r.state === 'maybe' && mayEdit && <><Button size="sm" className="h-9 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => decide(r, 'same')} data-testid="match-same">The same one</Button><Button size="sm" variant="outline" className="h-9" onClick={() => decide(r, 'not_same')} data-testid="match-apart">Two different ones</Button></>}
                {!b && !said && (r.payments || []).map((p) => mayAdd && <Button key={p.id} size="sm" className="h-9 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => act(key(r), () => odooMatchAPI.recordPayment(p.id, r.here.id))} data-testid={`match-pay-${p.id}`}>Record {money(p.amount)} of {fmtDate(p.day, { day: 'numeric', month: 'short' })} here</Button>)}
                {!b && !said && mayAdd && unpaidHere(r) >= 1 && <Button size="sm" className="h-9 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setPay({ type: r.here.kind, id: r.here.ref_id, customer: r.here.who, ref: r.here.number, balance: r.here.left, suggest: unpaidHere(r) })} data-testid={`match-enter-${r.here.ref_id}`}>Record {money(unpaidHere(r))} here</Button>}
                {!b && !said && r.pays && mayAdd && <Button size="sm" className="h-9 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => act(key(r), () => odooMatchAPI.recordPayment(r.odoo.odoo_id, r.pays.here))} data-testid={`match-pay-${r.odoo.odoo_id}`}>Record it on {r.pays.number || r.pays.label}</Button>}
                {!b && !said && tab === 'sales' && r.state === 'only_odoo' && r.odoo.left >= 1 && mayAdd && <Button size="sm" className="h-9 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => act(key(r), () => odooMatchAPI.addDue(r.odoo.odoo_id))} data-testid={`match-add-${r.odoo.odoo_id}`}>Add as a due here</Button>}
                {!b && !said && r.state === 'only_odoo' && mayEdit && rows.some((o) => o.state === 'only_here' && !o.fine) && <Button size="sm" variant="outline" className="h-9" onClick={() => setPick(r)}>It is here already…</Button>}
                {!b && !said && ['same', 'differs'].includes(r.state) && r.odoo?.odoo_id && tab !== 'items' && mayEdit && <Button size="sm" variant="ghost" className="h-9 text-slate-600" onClick={() => decide(r, 'not_same')}>Not the same one</Button>}
                {!b && !said && OPEN.includes(r.state) && r.state !== 'maybe' && mayEdit && <Button size="sm" variant="ghost" className="h-9 text-slate-600" onClick={() => leave(r)} data-testid="match-leave">Leave it</Button>}
              </div>}
            </li>); })}</ul>
            {shown.length > 60 && !all && <div className="border-t border-slate-100 p-3 text-center"><Button variant="outline" className="h-10" onClick={() => setAll(true)}>Show all {shown.length}</Button></div>}
          </Card>)}
      </>}
      <ReceiveDialog open={!!pay} preset={pay} onClose={() => setPay(null)} onDone={load} />
      <PickHere row={pick} rows={rows} onClose={() => setPick(null)} onPick={async (h) => { if (await act(key(pick), () => odooMatchAPI.decide({ odoo: pick.odoo.id, here: h.id, say: 'same' }))) setPick(null); }} />
    </div>
  );
}

function PickHere({ row, rows, onClose, onPick }) {
  const [id, setId] = useState('');
  useEffect(() => { setId(''); }, [row]);
  const near = useMemo(() => (row ? rows.filter((r) => r.state === 'only_here' && !r.fine).map((r) => r.here).sort((a, b) => Math.abs(a.amount - row.odoo.amount) - Math.abs(b.amount - row.odoo.amount)).slice(0, 40) : []), [row, rows]);
  if (!row) return null;
  return (
    <FormDialog open onClose={onClose} title={`Which one here is ${row.odoo.number || row.odoo.who}?`} text={`${row.odoo.who}, ${money(row.odoo.amount)}, ${fmtDate(row.odoo.day, D)}. The nearest amounts come first.`} save="It is this one" onSave={() => { const h = near.find((x) => x.id === id); if (h) onPick(h); else toast.error('Pick one of them'); }} testid="match-pick">
      <ul className="-mx-2 max-h-[50vh] divide-y divide-slate-100 overflow-y-auto">{near.map((h) => <li key={h.id}><label className={`flex cursor-pointer items-center gap-3 rounded-md px-2 py-2.5 ${id === h.id ? 'bg-emerald-50' : 'hover:bg-slate-50'}`}><input type="radio" name="here" checked={id === h.id} onChange={() => setId(h.id)} className="h-4 w-4 accent-emerald-600" /><span className="min-w-0 flex-1 text-sm"><span className="block truncate font-medium text-slate-900">{h.who}</span><span className="block text-xs text-slate-500">{[h.number || h.label, fmtDate(h.day, D)].join(', ')}</span></span><span className="shrink-0 text-sm tabular-nums">{money(h.amount)}</span></label></li>)}</ul>
    </FormDialog>
  );
}

/** Shown on other pages while the two systems differ. */
export function MatchHint({ open }) {
  return open > 0 ? <Link to="/dashboard/odoo-match" className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-950 hover:border-amber-300"><span className="flex-1">Odoo and Sensoper differ in {open} place{open === 1 ? '' : 's'}.</span><ArrowRight className="h-4 w-4" /></Link> : null;
}
