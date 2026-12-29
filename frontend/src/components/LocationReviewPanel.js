/* Projects whose district isn't known: type it, and they count in the district figures. */
import { useCallback, useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { locationReviewAPI } from '../utils/api';
import { Button } from './ui/button';
import { box, errText } from './kit/PageBits';

export function LocationReviewPanel({ onChanged }) {
  const [data, setData] = useState({ count: 0, items: [] });
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState('');
  const [f, setF] = useState({});
  const load = useCallback(() => locationReviewAPI.list().then((r) => setData(r.data)).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  if (!data.count) return null;
  const set = (id, k) => (e) => setF((x) => ({ ...x, [id]: { ...(x[id] || {}), [k]: e.target.value } }));
  const auto = async () => { setBusy('auto'); try { const r = await locationReviewAPI.autoResolve(); toast.success(r.data.resolved_count ? `${r.data.resolved_count} found from the address` : 'None could be found from the address'); await load(); onChanged?.(); } catch (e) { toast.error(errText(e, 'Could not look them up')); } finally { setBusy(''); } };
  const save = async (r) => {
    const d = f[r.id] || {};
    if (!d.district?.trim()) { toast.error('Type the district'); return; }
    setBusy(r.id);
    try { await locationReviewAPI.fix(r.id, { district: d.district.trim(), state: (d.state ?? r.state ?? '').trim() || null, pincode: (d.pincode ?? r.pincode ?? '').trim() || null }); toast.success(`${r.customer_name || 'Project'}: ${d.district.trim()}`); await load(); onChanged?.(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(''); }
  };
  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50 p-4" data-testid="location-review-panel">
      <div className="flex flex-wrap items-center gap-3"><p className="min-w-[14rem] flex-1 text-sm text-amber-950" data-testid="location-review-count">{data.count} {data.count === 1 ? 'project has' : 'projects have'} no district, so {data.count === 1 ? 'it isn’t' : 'they aren’t'} in the figures below.</p>
        <Button variant="outline" className="h-10 bg-white" disabled={busy === 'auto'} onClick={auto} data-testid="location-review-auto">{busy === 'auto' && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Find from the address</Button><Button variant="outline" className="h-10 bg-white" onClick={() => setOpen((x) => !x)} data-testid="location-review-toggle">{open ? 'Hide' : 'Type them in'}</Button></div>
      {open && <ul className="mt-3 max-h-96 divide-y divide-amber-200/70 overflow-y-auto">{data.items.map((r) => { const d = f[r.id] || {}; return (
        <li key={r.id} className="space-y-2 py-3" data-testid={`lr-row-${r.id}`}><p className="text-sm text-slate-900">{r.customer_name || 'No name'} <span className="text-xs text-slate-600">{[r.reference_number, r.location_text].filter(Boolean).join(', ')}</span></p>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-[1fr_1fr_8rem_auto]"><input value={d.district ?? ''} onChange={set(r.id, 'district')} onKeyDown={(e) => { if (e.key === 'Enter') save(r); }} placeholder="District" aria-label="District" className={box('h-10')} data-testid={`lr-district-${r.id}`} /><input value={d.state ?? r.state ?? ''} onChange={set(r.id, 'state')} placeholder="State" aria-label="State" className={box('h-10')} /><input value={d.pincode ?? r.pincode ?? ''} onChange={set(r.id, 'pincode')} inputMode="numeric" placeholder="PIN" aria-label="PIN" className={box('h-10')} /><Button className="h-10" disabled={busy === r.id} onClick={() => save(r)} data-testid={`lr-save-${r.id}`}>Save</Button></div></li>); })}</ul>}
    </div>
  );
}
