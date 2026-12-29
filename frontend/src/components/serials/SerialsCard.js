/* The serial numbers of one purchase, delivery, sale or project: what should have one, what has one, and entering the rest. */
import { useCallback, useEffect, useState } from 'react';
import { Barcode, FileDown, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { companyAPI, serialsAPI } from '../../utils/api';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import { Card, Chip, errText } from '../kit/PageBits';
import { qty } from '../stock/ItemPicker';
import SerialEntry from './SerialEntry';
import SerialSheet from './SerialSheet';
import { DcrChip } from './bits';

export default function SerialsCard({ place, id, project = null, bare = false, onChanged }) {
  const [d, setD] = useState(null);
  const [entry, setEntry] = useState(null);
  const [open, setOpen] = useState(null);
  const [all, setAll] = useState(null);           // the item whose numbers are all shown
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => serialsAPI.at(place, id).then((r) => setD(r.data)).catch(() => setD(null)), [place, id]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['serials', 'deliveries', 'purchases'], load);
  if (!d || (!d.lines.length && !(project && d.can_enter))) return null;
  const have = d.rows.length, need = d.lines.reduce((t, l) => t + (l.extra ? 0 : l.qty), 0), wrong = d.needs_dcr && d.rows.some((r) => r.dcr === false);
  const of = (l) => d.rows.filter((r) => (l.item_id && r.item_id ? r.item_id === l.item_id : (r.item_name || '').toLowerCase() === (l.name || '').toLowerCase()));
  const print = async () => {
    setBusy(true);
    try { const [cp, m] = await Promise.all([companyAPI.getActive(project.location_id).catch(() => ({ data: null })), import('../../utils/serialListPDF')]); await m.serialListPDF(project, d.rows, cp.data); } catch (e) { toast.error(errText(e, 'Could not make the list')); } finally { setBusy(false); }
  };
  const body = <>
    {wrong && <p className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950" data-testid="ndcr-warning">Some panels here are NDCR, and this project has a subsidy. It is paid only for DCR panels.</p>}
    <ul className="divide-y divide-slate-100 text-sm">{d.lines.map((l) => { const its = of(l), show = all === l.key ? its : its.slice(0, 6), left = Math.max(l.qty - l.have, 0); return (
      <li key={l.key} className="py-2.5" data-testid={`serials-${l.kind}`}>
        <div className="flex items-start gap-3"><p className="min-w-0 flex-1 text-slate-900">{l.name} <DcrChip dcr={l.dcr} /><span className="block text-xs text-slate-500">{l.extra ? `${l.have} here, not in the quotation` : `${l.have} of ${qty(l.qty)} have their number`}</span></p>
          {d.can_enter && left > 0 ? <Button size="sm" variant="outline" className="h-9 shrink-0" onClick={() => setEntry(l)} data-testid={`serials-enter-${l.kind}`}>Enter numbers</Button> : !l.extra && left === 0 && <Chip tone="green">All</Chip>}</div>
        {show.length > 0 && <div className="mt-1.5 flex flex-wrap gap-1.5">{show.map((r) => <button key={r.id} type="button" onClick={() => setOpen(r.id)} className={`rounded-md border px-2 py-1 text-xs tabular-nums hover:border-emerald-400 ${r.claim ? 'border-amber-300 bg-amber-50 text-amber-950' : r.needs_dcr ? 'border-violet-300 bg-violet-50 text-violet-900' : 'border-slate-200 text-slate-700'}`} data-testid={`serial-${r.serial}`}>{r.serial}</button>)}
          {its.length > show.length && <button type="button" onClick={() => setAll(l.key)} className="px-1 text-xs text-emerald-700 hover:underline">and {its.length - show.length} more</button>}</div>}
      </li>); })}</ul>
    <div className="mt-1 flex flex-wrap gap-2">{project && d.can_enter && <Button variant="ghost" size="sm" className="h-9 text-slate-600" onClick={() => setEntry({ other: true })} data-testid="serials-other">{d.lines.length ? 'Another make was fitted' : 'Enter numbers'}</Button>}</div>
    <SerialEntry open={!!entry} place={place} refId={id} line={entry?.other ? null : entry} store={(entry && d.store?.[entry.item_id]) || []} onClose={() => setEntry(null)} onSaved={() => { load(); onChanged?.(); }} />
    <SerialSheet id={open} onClose={() => setOpen(null)} onChanged={() => { load(); onChanged?.(); }} />
  </>;
  if (bare) return <div data-testid="serials-card"><p className="mb-1 flex items-center gap-1.5 text-sm font-semibold"><Barcode className="h-4 w-4 text-slate-500" />Serial numbers<span className="font-normal text-slate-500">{have} of {qty(need)}</span></p>{body}</div>;
  return <Card title="Serial numbers" sub={need ? `${have} of ${qty(need)} entered` : have ? `${have} entered` : 'Of the panels, inverter and battery at the site'} testid="serials-card" action={project && have > 0 && <Button variant="outline" className="h-10" disabled={busy} onClick={print} data-testid="serials-print">{busy ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <FileDown className="mr-1.5 h-4 w-4" />}List for the EB</Button>}>{body}</Card>;
}
