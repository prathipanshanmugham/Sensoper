/* Deliveries: goods sent to sites and customers, until they arrive. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { CheckCircle2, ChevronRight, Pencil, Plus, Search, Truck, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { actionRequestsAPI, deliveriesAPI, inventoryAPI, projectsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import Can from '../components/Can';
import HardDeleteButton from '../components/HardDeleteButton';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Chip, Empty, Loading, PageHeader, PillTabs, box, errText, fmtDate } from '../components/kit/PageBits';
import { confirmAction } from '../components/kit/confirm';
import { useLiveRefresh } from '../lib/liveSync';
import { qty } from '../components/stock/ItemPicker';
import SerialsCard from '../components/serials/SerialsCard';
import DeliveryForm from '../components/deliveries/DeliveryForm';

const D = { day: 'numeric', month: 'short', year: '2-digit' };
const STATE = { dispatched: ['On the way', 'amber'], delivered: ['Arrived', 'green'], cancelled: ['Cancelled', 'slate'] };
const TABS = [['dispatched', 'On the way'], ['delivered', 'Arrived'], ['cancelled', 'Cancelled']];

function DeliverySheet({ d, onClose, onEdit, onChanged }) {
  const { can, isAdmin, isManager } = useAuth();
  const [busy, setBusy] = useState(false);
  if (!d) return null;
  const act = async (fn) => { setBusy(true); try { const r = await fn(); toast.success(r.data.message); onChanged(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); } };
  const cancel = async () => { if (await confirmAction({ title: `Cancel ${d.number || 'this delivery'}?`, message: d.stock_taken ? 'The goods go back into stock.' : 'It never arrived. Stock doesn’t change.', confirmLabel: 'Cancel the delivery', cancelLabel: 'Keep it', tone: 'danger' })) act(() => deliveriesAPI.cancel(d.id)); };
  const [label, tone] = STATE[d.status] || [d.status, 'slate'];
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg" data-testid="delivery-sheet">
        <SheetHeader className="text-left"><SheetTitle className="flex flex-wrap items-center gap-2 pr-6 font-['Outfit']">{d.customer_name}<Chip tone={tone}>{label}</Chip></SheetTitle><SheetDescription className="text-xs">{[d.number, `sent ${fmtDate(d.dispatch_date || d.created_at, D)}`, d.status === 'delivered' && d.delivery_date && `arrived ${fmtDate(d.delivery_date, D)}`, d.customer_contact].filter(Boolean).join(', ')}</SheetDescription></SheetHeader>
        <div className="mt-4 space-y-5">
          <ul className="divide-y divide-slate-100 text-sm">{(d.items || []).map((i, n) => <li key={n} className="flex justify-between gap-3 py-2"><span className="min-w-0 text-slate-900">{i.name}{!i.inventory_item_id && <span className="block text-xs text-slate-500">Not from stock</span>}</span><span className="shrink-0 font-medium tabular-nums">{qty(i.qty)}</span></li>)}</ul>
          {d.status !== 'cancelled' && <SerialsCard place="delivery" id={d.id} bare />}
          <p className="text-sm text-slate-600">{d.stock_taken ? (d.status === 'cancelled' ? 'The goods went back into stock.' : 'Taken out of stock when it was sent.') : 'It didn’t change the stock.'}</p>
          <div className="flex flex-wrap gap-2">
            {d.status === 'dispatched' && can('module_delivery_outbound', 'edit') && <Button className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={() => act(() => deliveriesAPI.complete(d.id))} data-testid={`complete-${d.id}`}><CheckCircle2 className="mr-1.5 h-4 w-4" />It arrived</Button>}
            {(d.status === 'dispatched' ? can('module_delivery_outbound', 'edit') : d.status === 'delivered' && isAdmin) && <Button variant="outline" className="h-10" onClick={() => onEdit(d)} data-testid={`edit-delivery-${d.id}`}><Pencil className="mr-1.5 h-4 w-4" />Change</Button>}
            {d.status === 'dispatched' && <Button variant="ghost" className="h-10 text-rose-700" disabled={busy} onClick={cancel} data-testid={`cancel-delivery-${d.id}`}><XCircle className="mr-1.5 h-4 w-4" />Cancel delivery</Button>}
            {(isAdmin || isManager) && <HardDeleteButton type="delivery" id={d.id} onDeleted={() => { onChanged(); onClose(); }} testid={`hard-delete-delivery-${d.id}`} />}
          </div>
          <dl className="space-y-1 text-sm text-slate-600">
            {d.project_id && <p><Link className="text-emerald-700 hover:underline" to={`/dashboard/projects/${d.project_id}?tab=work`}>Open the project</Link></p>}
            {d.customer_address && <p>{d.customer_address}</p>}
            {(d.transporter_name || d.vehicle_number || d.driver_contact) && <p>{[d.transporter_name, d.vehicle_number, d.driver_contact && `driver ${d.driver_contact}`, d.distance_km > 0 && `${qty(d.distance_km)} km`].filter(Boolean).join(', ')}</p>}
            {d.notes && <p>{d.notes}</p>}
            <p className="text-xs text-slate-500">Sent by {d.created_by_name || 'someone'}{d.completed_by ? `, arrival noted by ${d.completed_by}` : ''}{d.cancelled_by ? `, cancelled by ${d.cancelled_by}` : ''}{d.edited_by ? `, last changed by ${d.edited_by}${d.post_delivery_edit_reason ? ` (${d.post_delivery_edit_reason})` : ''}` : ''}</p>
          </dl>
        </div>
      </SheetContent>
    </Sheet>
  );
}

export default function DeliveryOutboundPage() {
  const { user } = useAuth();
  const boss = ['admin', 'manager'].includes(user?.role);
  const [sp, setSp] = useSearchParams();
  const [rows, setRows] = useState(null);
  const [projects, setProjects] = useState([]);
  const [items, setItems] = useState([]);
  const [asked, setAsked] = useState([]);         // staff asked to cancel one
  const [tab, setTab] = useState('dispatched');
  const [find, setFind] = useState('');
  const [form, setForm] = useState(null);         // { delivery } to change one, {} for a new one
  const setParam = useCallback((k, v) => { const n = new URLSearchParams(window.location.search); if (v) n.set(k, v); else n.delete(k); setSp(n, { replace: true }); }, [setSp]);
  const load = useCallback(() => deliveriesAPI.list().then((r) => setRows(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the deliveries')); setRows((x) => x || []); }), []);
  const loadItems = useCallback(() => inventoryAPI.getItems().then((r) => setItems(r.data || [])).catch(() => {}), []);
  const loadAsked = useCallback(() => { if (boss) actionRequestsAPI.list({ status: 'pending', resource_type: 'delivery' }).then((r) => setAsked(r.data || [])).catch(() => {}); }, [boss]);
  useEffect(() => { load(); loadItems(); loadAsked(); projectsAPI.getAll().then((r) => setProjects(r.data || [])).catch(() => {}); }, [load, loadItems, loadAsked]);
  useLiveRefresh(['deliveries', 'action-requests', 'inventory'], () => { load(); loadItems(); loadAsked(); });
  const start = sp.get('project');                // "Send goods" on a project
  useEffect(() => { if (start) setForm({ project: start }); }, [start]);
  const list = useMemo(() => { const q = find.trim().toLowerCase(); return (rows || []).filter((d) => d.status === tab && (!q || `${d.customer_name} ${d.number || ''} ${d.vehicle_number || ''} ${(d.items || []).map((i) => i.name).join(' ')}`.toLowerCase().includes(q))); }, [rows, tab, find]);
  const open = (rows || []).find((d) => d.id === sp.get('delivery')) || null;
  const decide = async (r, yes) => { try { const x = await (yes ? actionRequestsAPI.approve(r.id) : actionRequestsAPI.reject(r.id)); toast.success(x.data.message); loadAsked(); load(); } catch (e) { toast.error(errText(e)); } };
  if (!rows) return <Loading />;
  const count = (k) => rows.filter((d) => d.status === k).length;
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="deliveries-page">
      <PageHeader icon={Truck} title="Deliveries"><Can module="module_delivery_outbound" action="create"><Button onClick={() => setForm({})} className="h-11 flex-1 bg-emerald-600 px-5 text-white hover:bg-emerald-700 sm:flex-none" data-testid="new-delivery-btn"><Plus className="mr-1.5 h-4 w-4" />Send goods</Button></Can></PageHeader>
      {asked.map((r) => <div key={r.id} className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-950" data-testid={`delivery-approval-req-${r.id}`}><p className="min-w-0 flex-1">{r.requested_by_name} asks to cancel the delivery {r.snapshot?.number || ''} to {r.snapshot?.customer_name}</p><Button variant="outline" className="h-9" onClick={() => decide(r, false)}>Keep it</Button><Button className="h-9" onClick={() => decide(r, true)}>Cancel the delivery</Button></div>)}
      <div className="flex flex-wrap items-center gap-3">
        <PillTabs tabs={TABS.map(([k, l]) => [k, count(k) && k !== 'cancelled' ? `${l} (${count(k)})` : l])} value={tab} onChange={setTab} label="Deliveries" testid="delivery-tab" />
        <div className="relative min-w-[12rem] flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Customer, vehicle or item" aria-label="Find a delivery" className={box('pl-9')} /></div>
      </div>
      {list.length === 0 ? <Empty icon={Truck} title={find ? 'No delivery matches' : tab === 'dispatched' ? 'Nothing is on the way' : 'None yet'} text={find || tab !== 'dispatched' ? undefined : 'Press Send goods when material leaves for a site. It comes out of stock by itself.'} /> : (
        <Card className="!p-0" testid="delivery-list"><ul className="divide-y divide-slate-100">{list.map((d) => (
          <li key={d.id}><button type="button" onClick={() => setParam('delivery', d.id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`delivery-${d.id}`}>
            <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{d.customer_name}</span><span className="block truncate text-xs text-slate-500">{(d.items || []).map((i) => `${qty(i.qty)} ${i.name}`).join(', ')}</span></span>
            <span className="shrink-0 text-right text-xs text-slate-500">{d.number && <span className="block text-sm text-slate-700">{d.number}</span>}{fmtDate(d.dispatch_date || d.created_at, D)}</span><ChevronRight className="h-4 w-4 shrink-0 text-slate-300" />
          </button></li>))}</ul></Card>
      )}
      <DeliverySheet d={open} onClose={() => setParam('delivery', null)} onEdit={(delivery) => setForm({ delivery })} onChanged={() => { load(); loadItems(); }} />
      <DeliveryForm open={!!form} delivery={form?.delivery || null} project={form?.project || ''} projects={projects} items={items} onClose={() => { setForm(null); if (start) setParam('project', null); }} onSaved={(id) => { load(); loadItems(); setParam('delivery', id); }} />
    </div>
  );
}
