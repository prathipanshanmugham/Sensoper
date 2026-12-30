/* Our branches and warehouses, where they are, and who works at which. */
import { useCallback, useEffect, useState } from 'react';
import { Loader2, LocateFixed, MapPin, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { locationsAPI, usersAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../components/ui/dialog';
import { Card, Empty, Field, Loading, PageHeader, errText, inputCls } from '../components/kit/PageBits';
import { confirmAction } from '../components/kit/confirm';

const TYPES = [['branch', 'Branch'], ['head_office', 'Head office'], ['warehouse', 'Warehouse'], ['business_unit', 'Business unit']];
const BLANK = { name: '', code: '', type: 'branch', address: '', district: '', state: 'Tamil Nadu', at: '' };
/** "11.3410, 77.7172", or what Google Maps copies, as two numbers. */
const position = (text) => { const m = String(text || '').match(/(-?\d{1,2}(?:\.\d+)?)[,\s]+(-?\d{1,3}(?:\.\d+)?)/); return m ? [Number(m[1]), Number(m[2])] : null; };

function BranchDialog({ branch, mayRemove, onClose, onDone }) {
  const [f, setF] = useState(BLANK);
  const [busy, setBusy] = useState('');
  const isNew = branch && !branch.id;
  useEffect(() => { if (branch) setF({ ...BLANK, ...(branch.id ? Object.fromEntries(Object.keys(BLANK).map((k) => [k, branch[k] || ''])) : {}), at: branch.latitude != null && branch.longitude != null ? `${branch.latitude}, ${branch.longitude}` : '' }); }, [branch]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const here = () => {
    if (!navigator.geolocation) { toast.error('This device can’t tell where it is'); return; }
    setBusy('at');
    navigator.geolocation.getCurrentPosition((p) => { setF((x) => ({ ...x, at: `${p.coords.latitude.toFixed(5)}, ${p.coords.longitude.toFixed(5)}` })); setBusy(''); }, () => { toast.error('Allow this page to see your location, or paste the position from Google Maps'); setBusy(''); }, { enableHighAccuracy: true, timeout: 15000 });
  };
  const save = async () => {
    const at = position(f.at);
    if (!f.name.trim()) { toast.error('Enter the branch’s name'); return; }
    if (f.at.trim() && !at) { toast.error('The position should look like 11.3410, 77.7172'); return; }
    const { at: _, ...body } = f;
    setBusy('save');
    try { const x = { ...body, latitude: at ? at[0] : null, longitude: at ? at[1] : null }; if (isNew) await locationsAPI.create(x); else await locationsAPI.update(branch.id, x); toast.success(isNew ? `${f.name.trim()} added` : 'Saved'); onDone(); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not save the branch')); } finally { setBusy(''); }
  };
  const remove = async () => {
    if (!await confirmAction({ title: `Remove ${branch.name}?`, message: 'Its past projects and sales stay, and show under “All branches”.', confirmLabel: 'Remove', tone: 'danger' })) return;
    try { toast.success((await locationsAPI.remove(branch.id)).data.message || 'Branch removed'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not remove it')); }
  };
  return (
    <Dialog open={!!branch} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[92dvh] max-w-lg flex-col gap-0 p-0" data-testid="branch-dialog">
        <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="font-['Outfit']">{isNew ? 'New branch' : branch?.name}</DialogTitle><DialogDescription className="sr-only">Branch details</DialogDescription></DialogHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          <Field label="Name *"><input value={f.name} onChange={set('name')} placeholder="Coimbatore" className={inputCls} data-testid="location-name-input" /></Field>
          <div className="grid grid-cols-2 gap-3"><Field label="What is it?"><select value={f.type} onChange={set('type')} className={inputCls} data-testid="location-type">{TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field><Field label="Short code" hint="Used in order numbers"><input value={f.code} onChange={set('code')} placeholder="CBE" className={inputCls} /></Field><Field label="District"><input value={f.district} onChange={set('district')} className={inputCls} data-testid="location-district" /></Field><Field label="State"><input value={f.state} onChange={set('state')} className={inputCls} /></Field></div>
          <Field label="Address"><input value={f.address} onChange={set('address')} className={inputCls} /></Field>
          <div><Field label="Position on the map" hint="For distances to sites. In Google Maps, press and hold on the branch and copy the two numbers."><input value={f.at} onChange={set('at')} placeholder="11.3410, 77.7172" className={inputCls} data-testid="location-position" /></Field><Button type="button" variant="outline" className="mt-2 h-10" disabled={busy === 'at'} onClick={here}>{busy === 'at' ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <LocateFixed className="mr-1.5 h-4 w-4" />}I am there now</Button></div>
          {!isNew && branch && mayRemove && <button type="button" onClick={remove} className="text-sm text-slate-500 underline hover:text-rose-700" data-testid="location-remove">Remove this branch</button>}
        </div>
        <DialogFooter className="flex-row justify-end gap-2 border-t border-slate-100 px-5 py-3"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" disabled={busy === 'save'} onClick={save} data-testid="save-location-btn">Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function PersonDialog({ person, branches, onClose, onDone }) {
  const [ids, setIds] = useState([]);
  const [first, setFirst] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (person) { setIds((person.location_ids || []).filter((x) => branches.some((b) => b.id === x))); setFirst(person.default_location_id || ''); } }, [person, branches]);
  const save = async () => { setBusy(true); try { await locationsAPI.assignUser(person.id, { location_ids: ids, default_location_id: ids.includes(first) ? first : null }); toast.success('Saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  return (
    <Dialog open={!!person} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="assign-location-dialog">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">Where does {person?.name} work?</DialogTitle><DialogDescription>They see the projects, stock and sales of these branches only. With none ticked they see every branch.</DialogDescription></DialogHeader>
        <ul className="divide-y divide-slate-100">{branches.map((b) => <li key={b.id}><label className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={ids.includes(b.id)} onChange={() => setIds((x) => (x.includes(b.id) ? x.filter((y) => y !== b.id) : [...x, b.id]))} data-testid={`assign-checkbox-${b.id}`} />{b.name}</label></li>)}</ul>
        {ids.length > 1 && <Field label="Their usual branch" hint="New projects and sales start with this one."><select value={first} onChange={(e) => setFirst(e.target.value)} className={inputCls} data-testid="default-location-select"><option value="">None</option>{branches.filter((b) => ids.includes(b.id)).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>}
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" disabled={busy} onClick={save} data-testid="save-assign-btn">Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function LocationsPage() {
  const { isAdmin, can } = useAuth();          // who works where is the admin's to set; branches also whoever Permissions lets
  const mayEdit = can('module_locations', 'edit');
  const [branches, setBranches] = useState(null);
  const [people, setPeople] = useState([]);
  const [edit, setEdit] = useState(null);
  const [who, setWho] = useState(null);
  const load = useCallback(async () => {
    try { const [l, u] = await Promise.all([locationsAPI.list(), isAdmin ? usersAPI.getAll() : Promise.resolve({ data: [] })]); setBranches(l.data || []); setPeople((u.data || []).filter((x) => x.active !== false)); }
    catch (e) { toast.error(errText(e, 'Could not load the branches')); setBranches((x) => x || []); }
  }, [isAdmin]);
  useEffect(() => { load(); }, [load]);
  if (!branches) return <Loading />;
  const name = (id) => branches.find((b) => b.id === id)?.name;
  return (
    <div className="mx-auto max-w-4xl space-y-4 px-4 py-5" data-testid="locations-page">
      <PageHeader icon={MapPin} title="Branches">{can('module_locations', 'create') && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setEdit({})} data-testid="add-location-btn"><Plus className="mr-1.5 h-4 w-4" />New branch</Button>}</PageHeader>
      {branches.length === 0 ? <Empty icon={MapPin} title="No branches yet" text="Add the head office first. With one place only, nothing has to be chosen anywhere." /> : <Card className="!p-0"><ul className="divide-y divide-slate-100">{branches.map((b) => <li key={b.id}><button type="button" disabled={!mayEdit} onClick={() => setEdit(b)} className="flex w-full items-center gap-3 px-4 py-3 text-left enabled:hover:bg-slate-50" data-testid={`location-row-${b.id}`}><span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">{b.name}{b.code ? <span className="font-normal text-slate-500"> {b.code}</span> : null}</span><span className="block text-xs text-slate-500">{[(TYPES.find(([k]) => k === b.type) || [])[1], b.district, b.state].filter(Boolean).join(', ')}</span></span>{b.latitude == null && <span className="shrink-0 text-xs text-amber-800">No position yet</span>}</button></li>)}</ul></Card>}
      {isAdmin && branches.length > 0 && <Card title="Who works where" className="!px-0 !pb-0 [&>div:first-child]:px-4"><ul className="divide-y divide-slate-100">{people.map((u) => <li key={u.id}><button type="button" disabled={u.role === 'admin'} onClick={() => setWho(u)} className="flex w-full items-center gap-3 px-4 py-3 text-left enabled:hover:bg-slate-50" data-testid={`assign-locations-${u.id}`}><span className="min-w-0 flex-1 text-sm text-slate-900">{u.name}</span><span className="text-right text-xs text-slate-600">{u.role === 'admin' ? 'Admin, sees every branch' : (u.location_ids || []).map(name).filter(Boolean).join(', ') || 'Sees every branch'}</span></button></li>)}</ul></Card>}
      <BranchDialog branch={edit} mayRemove={can('module_locations', 'delete')} onClose={() => setEdit(null)} onDone={load} />
      <PersonDialog person={who} branches={branches} onClose={() => setWho(null)} onDone={load} />
    </div>
  );
}
