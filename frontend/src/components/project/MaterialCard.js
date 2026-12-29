/* The project's material: what the quotation needs, what went to the site, and once the job is finished what was used, brought back
 * or damaged. Returned pieces go back into stock; damaged ones are listed under Brand returns. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Loader2, Truck } from 'lucide-react';
import { toast } from 'sonner';
import { deliveriesAPI, reconciliationAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Card, Chip, box, errText, fmtDate } from '../kit/PageBits';
import { useLiveRefresh } from '../../lib/liveSync';
import { money, num } from '../accounts/bits';
import { qty } from '../stock/ItemPicker';

const small = box('h-10 px-2 text-right tabular-nums');
const n = (v) => num(v) || 0;
const COLS = [['qty_consumed', 'Used'], ['qty_returned', 'Brought back'], ['qty_damaged', 'Damaged'], ['qty_at_site', 'Left at site']];

export function SentCard({ projectId, done }) {
  const { can } = useAuth();
  const [plan, setPlan] = useState(null);
  const see = can('module_delivery_outbound');
  const load = useCallback(() => { if (see) deliveriesAPI.forProject(projectId).then((r) => setPlan(r.data)).catch(() => setPlan(null)); }, [projectId, see]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['deliveries', 'projects'], load);
  if (!plan || !plan.items.length) return null;
  const left = plan.items.filter((i) => i.left > 0);
  return (
    <Card title="Material for this job" sub={left.length ? (plan.items.some((i) => i.sent > 0) ? `${left.length} of ${plan.items.length} still to send` : done ? 'No delivery was recorded' : 'Nothing sent yet') : 'Everything has been sent'} testid="project-material"
      action={!done && can('module_delivery_outbound', 'create') && <Button asChild variant="outline" className="h-10"><Link to={`/dashboard/delivery-outbound?project=${projectId}`} data-testid="project-send"><Truck className="mr-1.5 h-4 w-4" />Send goods</Link></Button>}>
      <ul className="divide-y divide-slate-100 text-sm">{plan.items.map((i) => <li key={i.inventory_item_id || i.name} className="flex items-center gap-3 py-2"><span className="min-w-0 flex-1 text-slate-900">{i.name}</span><span className="shrink-0 text-right text-xs text-slate-500">{i.sent > 0 ? `${qty(i.sent)} of ${qty(i.quoted)} sent` : `${qty(i.quoted)} needed`}{!done && i.left > 0 && i.in_stock != null && i.in_stock < i.left && <span className="block font-medium text-amber-800">{i.in_stock > 0 ? `Only ${qty(i.in_stock)} in stock` : 'None in stock'}</span>}</span></li>)}</ul>
    </Card>
  );
}

export default function MaterialCheckCard({ projectId }) {
  const { isAdmin, isManager } = useAuth();
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => reconciliationAPI.get(projectId).then((r) => { setD(r.data); setOpen(r.data.status === 'submitted'); }).catch(() => setD(null)), [projectId]);
  useEffect(() => { load(); }, [load]);
  if (!d || !d.lines?.length) return null;
  const boss = isAdmin || isManager, done = d.status === 'verified', guess = d.lines.some((l) => l.issued_assumed);
  const gone = (l) => Math.round((n(l.qty_issued) - COLS.reduce((t, [k]) => t + n(l[k]), 0)) * 1000) / 1000;
  const lost = d.lines.reduce((t, l) => t + Math.max(gone(l), 0) * n(l.unit_cost), 0);
  const upd = (i, k, v) => setD((x) => ({ ...x, lines: x.lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)) }));
  const allUsed = () => setD((x) => ({ ...x, lines: x.lines.map((l) => ({ ...l, qty_consumed: Math.max(n(l.qty_issued) - n(l.qty_returned) - n(l.qty_damaged) - n(l.qty_at_site), 0) })) }));
  const save = async (status) => {
    const over = d.lines.find((l) => gone(l) < 0);
    if (over) { toast.error(`${over.name}: that adds up to more than the ${qty(over.qty_issued)} sent`); return; }
    setBusy(true);
    try {
      const r = await reconciliationAPI.submit(projectId, { status, lines: d.lines.map((l) => ({ ...l, qty_issued: n(l.qty_issued), ...Object.fromEntries(COLS.map(([k]) => [k, n(l[k])])) })) });
      toast.success(status === 'verified' ? 'Material check closed' : 'Saved'); if (r.data.note) toast.info(r.data.note, { duration: 9000 });
      await load(); if (status === 'verified') setOpen(false);
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <Card title="Material check" sub={done ? `Closed by ${d.verified_by_name || 'a manager'}${d.verified_at ? `, ${fmtDate(d.verified_at)}` : ''}` : d.status === 'submitted' ? `Filled in by ${d.reconciled_by_name}. A manager closes it.` : 'Where did the material go? What came back returns to stock.'} testid="material-reconciliation-card"
      action={<Button variant="outline" className="h-10" onClick={() => setOpen((x) => !x)} data-testid="recon-open">{open ? 'Hide' : done ? 'Look' : 'Fill in'}</Button>}>
      {!open ? (done || d.status === 'submitted') && <p className="text-sm text-slate-700">{lost > 0 ? <>Not accounted for: <b className="font-semibold">{money(Math.round(lost))}</b> of material.</> : 'All material is accounted for.'}</p> : <>
        {guess && <p className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">No delivery was recorded for this job, so “sent” is the quotation’s quantity. Correct it if it was different.</p>}
        <ul className="divide-y divide-slate-100">{d.lines.map((l, i) => { const g = gone(l); return (
          <li key={i} className="space-y-1.5 py-3" data-testid={`recon-line-${i}`}>
            <p className="flex flex-wrap items-baseline justify-between gap-2 text-sm"><span className="font-medium text-slate-900">{l.name}</span><span className="text-xs text-slate-500">{l.issued_assumed ? <label className="inline-flex items-center gap-1.5">sent <input type="number" min="0" step="any" value={l.qty_issued} onChange={(e) => upd(i, 'qty_issued', e.target.value)} className={box('h-8 w-20 px-2 text-right text-slate-900')} data-testid={`recon-issued-${i}`} /></label> : `${qty(l.qty_issued)} sent`}{l.qty_quoted > 0 && n(l.qty_quoted) !== n(l.qty_issued) ? `, ${qty(l.qty_quoted)} quoted` : ''}</span></p>
            <div className="grid grid-cols-4 gap-2">{COLS.map(([k, label]) => <label key={k}><span className="mb-0.5 block text-[11px] text-slate-500">{label}</span><input type="number" min="0" step="any" inputMode="decimal" value={l[k]} onFocus={(e) => e.target.select()} disabled={done && !boss} onChange={(e) => upd(i, k, e.target.value)} className={small} data-testid={`recon-${k}-${i}`} /></label>)}</div>
            {g !== 0 && <p className={`text-xs ${g < 0 ? 'font-medium text-rose-700' : 'text-amber-800'}`}>{g < 0 ? `${qty(-g)} more than was sent` : `${qty(g)} not accounted for`}</p>}
          </li>); })}</ul>
        {(!done || boss) && <div className="mt-2 flex flex-wrap justify-end gap-2"><Button variant="ghost" className="h-10" onClick={allUsed} data-testid="recon-all-used">The rest was used</Button><Button variant="outline" className="h-10" disabled={busy} onClick={() => save(done ? 'verified' : 'submitted')} data-testid="save-reconciliation-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button>{boss && !done && <Button className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={() => save('verified')} data-testid="verify-reconciliation-btn">Checked, close it</Button>}</div>}
        {lost > 0 && <Chip tone="amber" className="mt-2">Not accounted for: {money(Math.round(lost))}</Chip>}
      </>}
    </Card>
  );
}
