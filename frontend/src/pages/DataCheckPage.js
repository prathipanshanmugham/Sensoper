/* Data check (admins): older records that make the figures wrong, and one tap to put each right.
 * What is wrong and what a fix does is decided in backend/data_check.py; this page only shows it. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, CheckCircle2, ChevronDown, ChevronRight, Loader2, SearchCheck } from 'lucide-react';
import { toast } from 'sonner';
import { accountsAPI, dataCheckAPI } from '../utils/api';
import { Button } from '../components/ui/button';
import { Chip, Empty, Loading, PageHeader, errText, box } from '../components/kit/PageBits';
import { confirmAction } from '../components/kit/confirm';
import { IN_KINDS, money, num, usePayModes } from '../components/accounts/bits';
import { useAuth } from '../contexts/AuthContext';

const GROUPS = [['company', 'Company'], ['money', 'Money'], ['gst', 'GST'], ['costs', 'Costs and purchases'], ['projects', 'Projects'], ['stock', 'Stock'], ['people', 'People']];
const selCls = box('h-10 w-auto max-w-full pr-8');

/** An older balance entry that was really money received: whose bill it paid, and how. */
function ReceiptFix({ row, onDone }) {
  const [to, setTo] = useState(row.suggest[0] ? '0' : row.interest ? 'interest' : 'other');
  const [mode, setMode] = useState(row.mode === 'cash' ? 'cash' : 'bank');
  const modes = usePayModes();
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const s = row.suggest[Number(to)];
    setBusy(true);
    try { toast.success((await accountsAPI.toReceipt(row.id, s && /^\d$/.test(to) ? { against: s.against, id: s.id, mode } : { against: 'other', category: to, mode })).data.message); onDone(); }
    catch (e) { toast.error(errText(e, 'Could not record it')); } finally { setBusy(false); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select value={to} onChange={(e) => setTo(e.target.value)} aria-label="What it was for" className={selCls} data-testid={`receipt-to-${row.id}`}>
        {row.suggest.map((s, i) => <option key={s.id} value={String(i)}>{s.label}</option>)}
        {IN_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
      </select>
      <select value={mode} onChange={(e) => setMode(e.target.value)} aria-label="How it was paid" className={selCls}>{modes.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      <Button size="sm" className="h-10" disabled={busy} onClick={save} data-testid={`receipt-fix-${row.id}`}>{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Record as received</Button>
    </div>
  );
}

function RowFix({ check, row, fix }) {
  const { action } = check;
  const [v, setV] = useState(action?.kind === 'number' ? '2' : action?.kind === 'option' ? row.options?.[0]?.id : '');
  const [keep, setKeep] = useState('price');
  if (!action || row.open_only || (check.key === 'company' && !row.value)) return row.link ? <Button asChild size="sm" variant="outline" className="h-10"><Link to={row.link}>Open<ChevronRight className="ml-1 h-4 w-4" /></Link></Button> : null;
  const go = (value) => fix([row.id], value);
  if (action.kind === 'choose') return <div className="flex flex-wrap gap-1.5">{action.choices.map(([k, l]) => <button key={k} type="button" onClick={() => go(k)} className="h-9 rounded-md border border-slate-300 bg-white px-2.5 text-sm text-slate-700 hover:border-emerald-500 hover:text-emerald-800" data-testid={`fix-${row.id}-${k}`}>{l}</button>)}</div>;
  if (action.kind === 'option') return <div className="flex flex-wrap items-center gap-2"><select value={v} onChange={(e) => setV(e.target.value)} aria-label="Choose" className={selCls}>{row.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select><Button size="sm" className="h-10" onClick={() => go(v)}>{action.label}</Button></div>;
  if (action.kind === 'cost') return (
    <div className="space-y-2">
      <p className="text-sm text-slate-700">Cost {money(row.cost)} becomes <span className="font-semibold">{money(row.new_cost)}</span> before {row.gst_pct}% GST. {keep === 'price' ? <>It still sells at {money(row.sells_at)}, a margin of {Math.round(row.new_margin_pct * 10) / 10}%.</> : <>The margin stays {Math.round(row.margin_pct * 10) / 10}%, so it sells at {money(row.new_cost * (1 + row.margin_pct / 100))}.</>}</p>
      <div className="flex flex-wrap items-center gap-2"><select value={keep} onChange={(e) => setKeep(e.target.value)} aria-label="What to keep" className={selCls}><option value="price">Keep the selling price</option><option value="margin">Keep the margin %</option></select><Button size="sm" className="h-10" onClick={() => go(keep)} data-testid={`fix-${row.id}`}>{action.label}</Button></div>
    </div>
  );
  if (action.kind === 'amount' || action.kind === 'number') return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (Number.isFinite(num(v)) && (action.kind === 'number' || num(v) > 0)) go(num(v)); else toast.error('Enter a number'); }}>
      <label className="space-y-1"><span className="block text-xs text-slate-500">{action.hint}</span><input type="number" step="any" min="0" inputMode="decimal" value={v} onChange={(e) => setV(e.target.value)} className={box('h-10 w-36')} data-testid={`fix-value-${row.id}`} /></label>
      <Button type="submit" size="sm" className="h-10" data-testid={`fix-${row.id}`}>{action.label}</Button>
    </form>
  );
  return <Button size="sm" className="h-10" onClick={() => go()} data-testid={`fix-${row.id}`}>{action.label}{action.label === 'Move' && row.value ? ` to ${row.value.replace(/_/g, ' ')}` : ''}</Button>;
}

function CheckCard({ check, open, onToggle, onChanged }) {
  const [picked, setPicked] = useState([]);
  const [value, setValue] = useState(check.action?.kind === 'number' ? '2' : 'cash');
  const { action, rows } = check;
  useEffect(() => { setPicked((p) => p.filter((id) => rows.some((r) => r.id === id))); }, [rows]);
  const fix = async (ids, v) => { try { toast.success((await dataCheckAPI.fix(check.key, ids, v)).data.message || 'Corrected'); onChanged(); } catch (e) { toast.error(errText(e, 'Could not correct it')); } };
  const ok = async (ids) => { if (!(await confirmAction({ title: 'Leave it as it is?', message: 'It won’t be listed here again.', confirmLabel: 'It’s right' }))) return; try { await dataCheckAPI.ok(check.key, ids); onChanged(); } catch (e) { toast.error(errText(e)); } };
  const can = rows.filter((r) => !r.open_only);          // the others can only be opened
  const many = action?.all && can.length > 1;
  const likely = (check.key === 'cost_gst' ? can.filter((r) => r.likely) : can).map((r) => r.id);
  return (
    <section className="rounded-xl border border-slate-200 bg-white" data-testid={`check-${check.key}`}>
      <button type="button" onClick={onToggle} aria-expanded={open} className="flex w-full items-start gap-3 px-4 py-3.5 text-left">
        <span className="min-w-0 flex-1"><span className="block text-sm font-semibold text-slate-900">{check.title}</span><span className="mt-0.5 block text-sm text-slate-500">{check.why}</span></span>
        <Chip tone="amber" className="mt-0.5">{check.count}</Chip><ChevronDown className={`mt-0.5 h-4 w-4 shrink-0 text-slate-400 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div className="border-t border-slate-100">
          {many && (
            <div className="flex flex-wrap items-center gap-2 bg-slate-50 px-4 py-2.5 text-sm">
              <label className="flex items-center gap-2"><input type="checkbox" className="h-4 w-4 accent-emerald-600" checked={picked.length > 0 && picked.length === likely.length} onChange={(e) => setPicked(e.target.checked ? likely : [])} data-testid={`pick-all-${check.key}`} />{picked.length ? `${picked.length} picked` : check.key === 'cost_gst' ? 'Pick all that surely include GST' : can.length < rows.length ? `Pick the ${can.length} with a suggestion` : 'Pick all'}</label>
              {picked.length > 0 && <>
                {action.kind === 'choose' && <select value={value} onChange={(e) => setValue(e.target.value)} aria-label={action.label} className={box(selCls, 'h-9')}>{action.choices.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>}
                {action.kind === 'number' && <input type="number" min="0" step="any" value={value} onChange={(e) => setValue(e.target.value)} aria-label={action.hint} className={box('h-9 w-20')} />}
                <Button size="sm" className="h-9" onClick={() => fix(picked, action.kind === 'number' ? num(value) : action.kind === 'choose' ? value : action.kind === 'cost' ? 'price' : undefined)} data-testid={`fix-many-${check.key}`}>{action.kind === 'choose' ? 'Save' : action.many || action.label} ({picked.length})</Button>
              </>}
            </div>
          )}
          <ul className="divide-y divide-slate-100">
            {rows.map((r) => (
              <li key={r.id} className="flex gap-3 px-4 py-3" data-testid={`row-${r.id}`}>
                {many && r.open_only && <span className="w-4 shrink-0" />}
                {many && !r.open_only && <input type="checkbox" aria-label={r.title} className="mt-1 h-4 w-4 shrink-0 accent-emerald-600" checked={picked.includes(r.id)} onChange={(e) => setPicked((p) => (e.target.checked ? [...p, r.id] : p.filter((x) => x !== r.id)))} />}
                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex items-start gap-3"><div className="min-w-0 flex-1"><p className="text-sm font-medium text-slate-900">{r.title}{r.sure && <Chip tone="green" className="ml-2">Checked against Odoo</Chip>}</p><p className="text-sm text-slate-500">{r.detail}</p></div>
                    {check.key !== 'bank_today' && <button type="button" onClick={() => ok([r.id])} className="flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-800" data-testid={`ok-${r.id}`}><Check className="h-3.5 w-3.5" />{check.key === 'same_purchase' ? 'Two purchases' : ['entered_twice', 'same_item'].includes(check.key) ? 'Two different ones' : 'It’s right'}</button>}</div>
                  {action?.kind === 'receipt' ? <ReceiptFix row={r} onDone={onChanged} /> : <RowFix check={check} row={r} fix={fix} />}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

export default function DataCheckPage() {
  const { user } = useAuth();
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState(null);
  const only = new URLSearchParams(window.location.search).get('group');          // from Accounts → GST
  const load = useCallback(() => dataCheckAPI.run().then((r) => { setD(r.data); setFailed(''); }).catch((e) => setFailed(errText(e, 'Could not run the check'))), []);
  useEffect(() => { load(); }, [load]);
  const left = useMemo(() => (d?.checks || []).filter((c) => c.count), [d]);
  const clean = (d?.checks || []).filter((c) => !c.count);
  const groups = only ? [...GROUPS].sort((a, b) => (b[0] === only) - (a[0] === only)) : GROUPS;
  if (user?.role !== 'admin') return <div className="p-8"><Empty icon={SearchCheck} title="Only admins can use Data check" /></div>;
  return (
    <div className="mx-auto max-w-3xl space-y-5 px-4 py-5" data-testid="data-check-page">
      <PageHeader icon={SearchCheck} title="Data check" sub="Older records that make the figures wrong. Nothing changes until you tap." />
      {failed ? <Empty title={failed}><Button variant="outline" onClick={load}>Try again</Button></Empty> : !d ? <Loading /> : <>
        {left.length === 0 && <Empty icon={CheckCircle2} title="Nothing to put right" text="Every check passes. Look again after a big import or a month end." />}
        {groups.map(([g, label]) => { const cs = left.filter((c) => c.group === g); return cs.length > 0 && (
          <div key={g} className="space-y-2"><h2 className="font-['Outfit'] text-base font-semibold text-slate-900">{label}</h2>{cs.map((c) => <CheckCard key={c.key} check={c} open={open === c.key} onToggle={() => setOpen((o) => (o === c.key ? null : c.key))} onChanged={load} />)}</div>
        ); })}
        {clean.length > 0 && left.length > 0 && <div className="rounded-xl border border-slate-200 bg-white px-4 py-3"><p className="text-sm font-medium text-slate-900">Already fine</p><ul className="mt-1 space-y-1">{clean.map((c) => <li key={c.key} className="flex items-center gap-2 text-sm text-slate-600"><CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />{c.title}</li>)}</ul></div>}
      </>}
    </div>
  );
}
