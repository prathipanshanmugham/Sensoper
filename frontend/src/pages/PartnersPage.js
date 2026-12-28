/* Labour and subcontractors: who installs for us, how good they are and what we owe them. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ChevronRight, HardHat, Plus, Search, Tag, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { partnersAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '../components/ui/dialog';
import { Card, Chip, Empty, Loading, PageHeader, Stars, Tile, Tiles, box, errText } from '../components/kit/PageBits';
import { askReason, confirmAction } from '../components/kit/confirm';
import { useLiveRefresh } from '../lib/liveSync';
import { money } from '../components/accounts/bits';
import PartnerForm from '../components/partners/PartnerForm';
import { STATE, typeLabel } from '../components/partners/bits';

const SORT = { name: ['By name', (a, b) => a.name.localeCompare(b.name)], owed: ['Most to pay first', (a, b) => (b.running_balance || 0) - (a.running_balance || 0)], rating: ['Best rated first', (a, b) => (b.rating || 0) - (a.rating || 0)], work: ['Most work first', (a, b) => (b.lifetime_business || 0) - (a.lifetime_business || 0)] };

function SkillsDialog({ open, onClose, onChanged }) {
  const [tags, setTags] = useState([]);
  const [name, setName] = useState('');
  const load = useCallback(() => partnersAPI.tags.list().then((r) => setTags(r.data || [])).catch(() => {}), []);
  useEffect(() => { if (open) load(); }, [open, load]);
  const run = async (fn) => { try { await fn(); await load(); onChanged(); return true; } catch (e) { toast.error(errText(e)); return false; } };
  const rename = async (t) => { const v = await askReason({ title: `Rename “${t.tag}”`, label: 'New name', placeholder: t.tag, confirmLabel: 'Rename', tone: 'default' }); if (v) run(() => partnersAPI.tags.rename(t.id, v)); };
  const remove = async (t) => { if (await confirmAction({ title: `Remove “${t.tag}” from the list?`, message: 'Those who already have it keep it.', confirmLabel: 'Remove', tone: 'danger' })) run(() => partnersAPI.tags.remove(t.id)); };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92dvh] max-w-md overflow-y-auto" data-testid="tag-admin-dialog">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">Kinds of work</DialogTitle><DialogDescription className="sr-only">Skills to choose from</DialogDescription></DialogHeader>
        <div className="flex gap-2"><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Pump installation" aria-label="New kind of work" className={box()} data-testid="new-tag-input" /><Button className="h-11" disabled={!name.trim()} onClick={async () => { if (await run(() => partnersAPI.tags.create(name.trim()))) setName(''); }} data-testid="add-tag-btn">Add</Button></div>
        <ul className="divide-y divide-slate-100 text-sm">{tags.map((t) => <li key={t.id} className="flex items-center gap-2 py-1.5"><button type="button" className="min-w-0 flex-1 text-left hover:underline" onClick={() => rename(t)}>{t.tag}</button><Button variant="ghost" size="icon" className="h-9 w-9 text-slate-400 hover:text-rose-700" aria-label={`Remove ${t.tag}`} onClick={() => remove(t)}><Trash2 className="h-4 w-4" /></Button></li>)}</ul>
      </DialogContent>
    </Dialog>
  );
}

export default function PartnersPage() {
  const navigate = useNavigate();
  const { isAdmin, can } = useAuth();
  const [rows, setRows] = useState(null);
  const [find, setFind] = useState('');
  const [state, setState] = useState('active');
  const [area, setArea] = useState('');
  const [work, setWork] = useState('');
  const [sort, setSort] = useState('name');
  const [adding, setAdding] = useState(false);
  const [skills, setSkills] = useState(false);
  const load = useCallback(() => partnersAPI.list().then((r) => setRows(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the list')); setRows((x) => x || []); }), []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['partners', 'money'], load);
  const all = useMemo(() => rows || [], [rows]);
  const list = useMemo(() => { const q = find.trim().toLowerCase(); return all.filter((p) => (state === 'all' || (p.status || 'active') === state) && (!area || (p.service_districts || []).includes(area)) && (!work || (p.specialities || []).includes(work)) && (!q || `${p.name} ${p.company_name || ''} ${p.phone || ''} ${p.contact_person || ''}`.toLowerCase().includes(q))).sort(SORT[sort][1]); }, [all, find, state, area, work, sort]);
  if (!rows) return <Loading />;
  const areas = [...new Set(all.flatMap((p) => p.service_districts || []))].sort(), works = [...new Set(all.flatMap((p) => p.specialities || []))].sort();
  const sum = (k) => all.reduce((t, p) => t + (p[k] || 0), 0);
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="partners-page">
      <PageHeader icon={HardHat} title="Subcontractors">
        {isAdmin && <Button variant="outline" className="h-11" onClick={() => setSkills(true)} data-testid="manage-tags-btn"><Tag className="mr-1.5 h-4 w-4" />Kinds of work</Button>}
        {can('module_partners', 'create') && <Button onClick={() => setAdding(true)} className="h-11 flex-1 bg-emerald-600 px-5 text-white hover:bg-emerald-700 sm:flex-none" data-testid="add-partner-btn"><Plus className="mr-1.5 h-4 w-4" />Add</Button>}
      </PageHeader>
      {all.length > 0 && <Tiles>
        <Tile label="To pay now" value={money(Math.round(sum('running_balance')))} sub={sum('running_balance') ? 'For work given, less what is held back' : 'Nothing due'} onClick={() => setSort('owed')} testid="tile-owed" />
        <Tile label="Held back" value={money(Math.round(sum('retention_held_open')))} sub="Paid once the plants run" testid="tile-held" />
        <Tile label="Jobs going on" value={sum('active_job_count')} testid="tile-jobs" />
      </Tiles>}
      <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
        <div className="relative col-span-2 sm:min-w-[14rem] sm:flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Name, company or phone" aria-label="Find someone" className={box('pl-9')} data-testid="partner-search" /></div>
        <select value={state} onChange={(e) => setState(e.target.value)} aria-label="Working with us" className={box('pr-8 sm:w-auto')} data-testid="partner-status-filter">{Object.entries(STATE).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}<option value="all">Everyone</option></select>
        {works.length > 0 && <select value={work} onChange={(e) => setWork(e.target.value)} aria-label="Kind of work" className={box('pr-8 sm:w-auto')} data-testid="partner-work-filter"><option value="">Any work</option>{works.map((w) => <option key={w} value={w}>{w}</option>)}</select>}
        {areas.length > 0 && <select value={area} onChange={(e) => setArea(e.target.value)} aria-label="District" className={box('pr-8 sm:w-auto')} data-testid="partner-district-filter"><option value="">Any district</option>{areas.map((w) => <option key={w} value={w}>{w}</option>)}</select>}
        <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Order" className={box('pr-8 sm:w-auto')} data-testid="partner-sort">{Object.entries(SORT).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select>
      </div>
      {list.length === 0 ? <Empty icon={HardHat} title={all.length ? 'Nobody matches' : 'Nobody added yet'} text={all.length ? undefined : 'Add the people who install for you, with their rates. Each job is then priced and paid from here.'} /> : (
        <Card className="!p-0" testid="partners-list"><ul className="divide-y divide-slate-100">{list.map((p) => (
          <li key={p.id}><Link to={`/dashboard/partners/${p.id}`} className="flex items-center gap-3 px-4 py-3 hover:bg-slate-50" data-testid={`partner-card-${p.id}`}>
            <span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-900">{p.name}{(p.status || 'active') !== 'active' && <Chip tone={STATE[p.status]?.[1]}>{STATE[p.status]?.[0]}</Chip>}</span><span className="block truncate text-xs text-slate-500">{[typeLabel(p), (p.specialities || []).slice(0, 3).join(', '), (p.service_districts || []).slice(0, 3).join(', ')].filter(Boolean).join('. ')}</span><Stars value={p.rating || null} /></span>
            <span className="shrink-0 text-right"><span className="block text-sm font-semibold tabular-nums text-slate-900">{p.running_balance > 0 ? money(Math.round(p.running_balance)) : '—'}</span><span className="text-xs text-slate-500">{p.running_balance > 0 ? 'to pay' : p.active_job_count ? `${p.active_job_count} going on` : 'nothing due'}</span></span><ChevronRight className="hidden h-4 w-4 shrink-0 text-slate-300 sm:block" />
          </Link></li>))}</ul></Card>
      )}
      <PartnerForm open={adding} onClose={() => setAdding(false)} onSaved={(p) => navigate(`/dashboard/partners/${p.id}?tab=rates`)} />
      <SkillsDialog open={skills} onClose={() => setSkills(false)} onChanged={load} />
    </div>
  );
}
