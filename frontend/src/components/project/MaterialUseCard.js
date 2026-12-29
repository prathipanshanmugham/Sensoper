/* What the quotation needs of each material against what the job took. The numbers come from backend/consumption.py. */
import { useCallback, useEffect, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { projectsAPI } from '../../utils/api';
import { useLiveRefresh } from '../../lib/liveSync';
import { Card, Chip } from '../kit/PageBits';
import { money } from '../accounts/bits';
import { qty } from '../stock/ItemPicker';

const more = (r) => (r.lump ? r.over_value > 0 : r.diff > 0);
function Told({ r, hidden }) {
  if (!r.started) return <span className="text-xs text-slate-500">Not sent yet</span>;
  const same = r.lump ? Math.abs(r.over_value || 0) < 1 : Math.abs(r.diff) < 0.001;
  if (r.lump && hidden) return <span className="text-xs text-slate-500">{(r.items || []).length} item{(r.items || []).length === 1 ? '' : 's'} sent</span>;
  if (same) return <Chip tone="green">As quoted</Chip>;
  const words = r.lump ? `${money(Math.abs(Math.round(r.over_value)))} ${r.over_value > 0 ? 'more' : 'less'}` : `${qty(Math.abs(r.diff))} ${r.diff > 0 ? 'more' : 'fewer'}`;
  return <span className="text-right"><Chip tone={more(r) ? 'amber' : 'slate'}>{words}</Chip>{!r.lump && !hidden && Math.abs(r.over_value) >= 1 && <span className={`mt-0.5 block text-xs tabular-nums ${r.over_value > 0 ? 'text-amber-800' : 'text-slate-500'}`}>{r.over_value > 0 ? '+' : '−'}{money(Math.abs(Math.round(r.over_value)))}</span>}</span>;
}

export default function MaterialUseCard({ projectId }) {
  const [d, setD] = useState(null);
  const [open, setOpen] = useState('');
  const load = useCallback(() => projectsAPI.materialUse(projectId).then((r) => setD(r.data)).catch(() => setD(null)), [projectId]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['deliveries', 'projects', 'inventory'], load);
  if (!d || d.state === 'none' || !d.rows.length) return null;
  const waste = d.hidden ? [] : [[d.damaged, 'damaged'], [d.missing, 'not accounted for'], [d.at_site, 'still at the site']].filter(([v]) => v >= 1);
  const sub = d.hidden ? undefined : d.over >= 1 ? `${money(Math.round(d.over))} more than the quotation allowed` : d.finished && d.over <= -1 ? `${money(Math.round(-d.over))} less than the quotation allowed` : 'Within what the quotation allowed';
  return (
    <Card title="Material, quoted and taken" sub={sub} testid="material-use" action={d.state !== 'checked' && d.finished ? <Chip tone="amber">Not checked yet</Chip> : null}>
      <ul className="divide-y divide-slate-100 text-sm">{d.rows.map((r) => (
        <li key={r.key} className="py-2" data-testid={`use-${r.lump ? r.key.slice(5) : r.item_id || r.name}`}>
          <div className="flex items-start gap-3"><div className="min-w-0 flex-1">
            <p className="text-slate-900">{r.name}</p>
            <p className="text-xs text-slate-500">{r.lump ? (d.hidden ? 'Quoted per kW' : `${money(Math.round(r.quoted_value))} allowed, ${money(Math.round(r.actual_value))} taken`) : `${qty(r.quoted)} quoted, ${qty(r.actual)} taken`}{r.damaged > 0 ? `, ${qty(r.damaged)} damaged` : ''}{r.missing > 0 ? `, ${qty(r.missing)} not accounted for` : ''}{r.at_site > 0 ? `, ${qty(r.at_site)} still at the site` : ''}</p>
            {r.lump && r.items.length > 0 && <button type="button" onClick={() => setOpen((x) => (x === r.key ? '' : r.key))} aria-expanded={open === r.key} className="mt-0.5 flex items-center gap-1 text-xs text-emerald-700"><ChevronDown className={`h-3.5 w-3.5 transition-transform ${open === r.key ? '' : '-rotate-90'}`} />{r.items.length} {r.items.length === 1 ? 'item' : 'items'}</button>}
          </div><Told r={r} hidden={d.hidden} /></div>
          {open === r.key && <ul className="mt-1 space-y-1 border-l border-slate-200 pl-3 text-xs text-slate-600">{r.items.map((x) => <li key={x.key} className="flex justify-between gap-3"><span className="min-w-0">{x.name}</span><span className="shrink-0 tabular-nums">{qty(x.actual)}{!d.hidden && x.unit_cost > 0 ? `, ${money(Math.round(x.actual * x.unit_cost))}` : ''}</span></li>)}</ul>}
        </li>))}</ul>
      {waste.length > 0 && <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-950">{waste.map(([v, l]) => `${money(Math.round(v))} ${l}`).join(', ')}.</p>}
      {!d.hidden && d.no_cost.length > 0 && <p className="mt-2 text-xs text-slate-500">No cost is known for {d.no_cost.slice(0, 3).join(', ')}, so {d.no_cost.length === 1 ? 'it isn’t' : 'they aren’t'} in the rupees.</p>}
    </Card>
  );
}
