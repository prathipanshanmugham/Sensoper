/* Solution kits: parts that belong together, added to a quotation in one tap. */
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Boxes, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { kitCategoriesAPI, materialKitsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Card, Chip, Empty, Loading, PageHeader, box, errText } from '../components/kit/PageBits';
import { money } from '../components/accounts/bits';
import KitForm from '../components/kits/KitForm';
import KitKinds from '../components/kits/KitKinds';

export default function MaterialKitsPage() {
  const { isAdmin, can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const kind = sp.get('kind') || '';
  const [kits, setKits] = useState(null);
  const [kinds, setKinds] = useState([]);
  const [open, setOpen] = useState(null);
  const [cats, setCats] = useState(false);
  const load = useCallback(() => Promise.all([materialKitsAPI.getAll({ include_off: true }), kitCategoriesAPI.list({ include_retired: true })]).then(([k, c]) => { setKits(k.data || []); setKinds(c.data || []); }).catch((e) => { toast.error(errText(e, 'Could not load the kits')); setKits((x) => x || []); }), []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['inventory'], load);
  if (!kits) return <Loading />;
  const label = (k) => kinds.find((c) => c.slug === k)?.label || k, shown = kits.filter((k) => !kind || k.category === kind), used = kinds.filter((c) => kits.some((k) => k.category === c.slug));
  const add = can('module_kits', 'create') && <Button className="h-11 flex-1 bg-emerald-600 text-white hover:bg-emerald-700 sm:flex-none" onClick={() => setOpen({ category: kind || 'on-grid' })} data-testid="add-kit-btn"><Plus className="mr-1.5 h-4 w-4" />New kit</Button>;
  return (
    <div className="mx-auto max-w-4xl space-y-4 px-4 py-5" data-testid="kits-page">
      <PageHeader icon={Boxes} title="Solution kits">{kits.length > 0 && add}{isAdmin && <Button variant="outline" className="h-11" onClick={() => setCats(true)} data-testid="manage-kit-categories-btn">Kinds</Button>}</PageHeader>
      {used.length > 1 && <select value={kind} onChange={(e) => setSp(e.target.value ? { kind: e.target.value } : {}, { replace: true })} aria-label="Kind" className={box('sm:w-64')} data-testid="kit-filter"><option value="">Every kind</option>{used.map((c) => <option key={c.slug} value={c.slug}>{c.label}</option>)}</select>}
      {shown.length === 0 ? <Empty icon={Boxes} title="No kits yet" text="Make one for the plant you sell most: panels, inverter, structure and cables. In a new project it fills the material list in one tap.">{add}</Empty> : <Card className="!p-0"><ul className="divide-y divide-slate-100" data-testid="kits-grid">{shown.map((k) => <li key={k.id}><button type="button" onClick={() => setOpen(k)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`kit-card-${k.id}`}>
        <span className="min-w-0 flex-1"><span className={`block text-sm font-medium ${k.active ? 'text-slate-900' : 'text-slate-400'}`}>{k.name}</span><span className="block text-xs text-slate-500">{[label(k.category), k.system_type && k.capacity_kw > 0 && `${k.capacity_kw} kW`, `${k.lines.length} ${k.lines.length === 1 ? 'part' : 'parts'}`, !k.active && 'off'].filter(Boolean).join(', ')}</span></span>
        <span className="shrink-0 text-right">{k.slab_price || k.price > 0 ? <span className="block text-sm font-semibold tabular-nums text-slate-900">{money(Math.round(k.slab_price ? k.slab_price.total + (k.slab_price.gst_amount || 0) : k.price_with_gst))}</span> : null}{k.without_price > 0 && !k.slab_price ? <Chip tone="amber">{k.without_price} without a price</Chip> : k.can_make != null ? <span className={`text-xs ${k.can_make ? 'text-slate-500' : 'text-rose-700'}`}>{k.can_make ? `stock for ${k.can_make}` : 'not enough stock'}</span> : null}</span></button></li>)}</ul></Card>}
      <KitForm kit={open} kinds={kinds} canEdit={open?.id ? can('module_kits', 'edit') : can('module_kits', 'create')} canDelete={can('module_kits', 'delete')} onClose={() => setOpen(null)} onDone={load} />
      <KitKinds open={cats} kinds={kinds} onClose={() => setCats(false)} onChanged={load} />
    </div>
  );
}
