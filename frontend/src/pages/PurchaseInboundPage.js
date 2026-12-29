/* Purchases: compare vendors' quotes (requests), and the orders from "waiting for approval" to "in stock". */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ChevronRight, Link2, PackageOpen, Plus, Search } from 'lucide-react';
import { toast } from 'sonner';
import { inboundApprovalsAPI, inventoryAPI, locationsAPI, procurementAPI, purchaseOrdersAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import Can from '../components/Can';
import { Button } from '../components/ui/button';
import { Card, Chip, Empty, Loading, PageHeader, PillTabs, Tile, Tiles, box, errText, fmtDate, todayISO } from '../components/kit/PageBits';
import { useLiveRefresh } from '../lib/liveSync';
import { money } from '../components/accounts/bits';
import PurchaseRequests from '../components/procurement/PurchaseRequests';
import OrderForm from '../components/purchases/OrderForm';
import OrderSheet from '../components/purchases/OrderSheet';
import ReceiveForm from '../components/purchases/ReceiveForm';
import { StepChip, TO_RECEIVE } from '../components/purchases/bits';

const SHOW = [['all', 'All orders'], ['pending', 'Waiting for approval'], ['open', 'Goods to come'], ['completed', 'Received'], ['no_gst', 'GST not entered'], ['both', 'Also in Odoo'], ['off', 'Cancelled or not approved']];
const dead = (o) => ['rejected', 'cancelled'].includes(o.status);
const noGst = (o) => o.source !== 'odoo' && !o.same_as && !dead(o) && (o.items || []).some((l) => l.gst_pct == null && Number(l.unit_price) > 0);
const counts = (o) => !(o.source === 'odoo' && o.same_as);          // a purchase in both systems counts once
const SHOWS = { all: () => true, pending: (o) => o.status === 'pending' && o.source !== 'odoo', open: (o) => TO_RECEIVE.includes(o.status) && counts(o), completed: (o) => o.status === 'completed', no_gst: noGst, both: (o) => !!o.same_as, off: dead };

export default function PurchaseInboundPage() {
  const { user, isAdmin } = useAuth();
  const boss = ['admin', 'manager'].includes(user?.role);
  const [sp, setSp] = useSearchParams();
  const [orders, setOrders] = useState(null);
  const [items, setItems] = useState([]);
  const [locations, setLocations] = useState([]);
  const [undo, setUndo] = useState([]);           // staff asked to take a receipt back
  const [rules, setRules] = useState(null);
  const [show, setShow] = useState('all');
  const [find, setFind] = useState('');
  const [form, setForm] = useState(null);         // { po } to correct one, {} for a new one
  const [receive, setReceive] = useState(null);
  const setParam = useCallback((values) => { const n = new URLSearchParams(window.location.search); Object.entries(values).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); setSp(n, { replace: true }); }, [setSp]);
  const tab = sp.get('tab') || (sp.get('pr') ? 'requests' : sp.get('po') || !rules?.require_quotes ? 'orders' : 'requests');

  const load = useCallback(() => purchaseOrdersAPI.list().then((r) => setOrders(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the orders')); setOrders((x) => x || []); }), []);
  const loadItems = useCallback(() => inventoryAPI.getItems().then((r) => setItems(r.data || [])).catch(() => {}), []);
  const loadUndo = useCallback(() => { if (boss) inboundApprovalsAPI.list('pending').then((r) => setUndo(r.data || [])).catch(() => {}); }, [boss]);
  useEffect(() => { load(); loadItems(); loadUndo(); locationsAPI.list().then((r) => setLocations(r.data || [])).catch(() => {}); procurementAPI.settings().then((r) => setRules(r.data)).catch(() => setRules({ require_quotes: false })); }, [load, loadItems, loadUndo]);
  useLiveRefresh(['purchases', 'action-requests', 'inventory'], () => { load(); loadItems(); loadUndo(); });

  const rows = useMemo(() => { const q = find.trim().toLowerCase(); return (orders || []).filter((o) => SHOWS[show](o) && (!q || `${o.supplier_name} ${o.po_number} ${o.bill_number || ''} ${(o.items || []).map((l) => l.name).join(' ')}`.toLowerCase().includes(q))); }, [orders, show, find]);
  const open = (orders || []).find((o) => o.id === sp.get('po')) || null;
  const sum = (k) => { const l = (orders || []).filter(SHOWS[k]); return { n: l.length, total: l.reduce((t, o) => t + (o.total || 0), 0) }; };
  const wait = sum('pending'), come = sum('open'), blank = sum('no_gst');
  const late = (orders || []).filter((o) => SHOWS.open(o) && o.expected_delivery && o.expected_delivery < todayISO()).length;
  const decide = async (r, yes) => { try { const x = await (yes ? inboundApprovalsAPI.approve(r.id) : inboundApprovalsAPI.reject(r.id)); toast.success(x.data.message); loadUndo(); load(); } catch (e) { toast.error(errText(e)); } };
  if (!rules || !orders) return <Loading />;
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="purchases-page">
      <PageHeader icon={PackageOpen} title="Purchases">
        {tab === 'orders' && (!rules.require_quotes || isAdmin) && <Can module="module_purchase_inbound" action="create"><Button onClick={() => setForm({})} className="h-11 flex-1 bg-emerald-600 px-5 text-white hover:bg-emerald-700 sm:flex-none" data-testid="create-po-btn"><Plus className="mr-1.5 h-4 w-4" />New order</Button></Can>}
      </PageHeader>
      <PillTabs value={tab} onChange={(t) => setParam({ tab: t, po: null, pr: null })} testid="purchases-tab" label="Purchases" tabs={[['requests', 'Compare quotes'], ['orders', 'Orders']]} />
      {tab === 'requests' ? <PurchaseRequests openId={sp.get('pr')} onOpen={(id) => setParam({ pr: id, tab: 'requests' })} /> : <>
        <Tiles>
          <Tile label="Waiting for approval" value={wait.n} sub={wait.n ? money(Math.round(wait.total)) : 'Nothing waiting'} onClick={() => setShow('pending')} testid="tile-wait" />
          <Tile label="Goods to come" value={money(Math.round(come.total))} sub={come.n ? `${come.n} ${come.n === 1 ? 'order' : 'orders'}${late ? `, ${late} late` : ''}` : 'Everything is in'} onClick={() => setShow('open')} testid="tile-come" />
          <Tile label="GST not entered" value={blank.n} sub={blank.n ? `${money(Math.round(blank.total))} of bills` : 'All bills have it'} onClick={() => setShow('no_gst')} testid="tile-gst" />
        </Tiles>
        {undo.map((r) => <div key={r.id} className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-950" data-testid={`approval-req-${r.id}`}><p className="min-w-0 flex-1">{r.requested_by_name} asks to take the receipt of {r.po_number} ({r.supplier_name}) back: {(r.received_items_snapshot || []).map((x) => `${x.qty_received} ${x.name}`).join(', ')}</p><Button variant="outline" className="h-9" onClick={() => decide(r, false)}>No</Button><Button className="h-9" onClick={() => decide(r, true)}>Take it back</Button></div>)}
        <div className="flex flex-wrap items-center gap-3">
          <select value={show} onChange={(e) => setShow(e.target.value)} aria-label="Which orders" className={box('w-auto pr-8')} data-testid="po-show">{SHOW.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          <div className="relative min-w-[12rem] flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Vendor, order number or item" aria-label="Find an order" className={box('pl-9')} data-testid="po-find" /></div>
        </div>
        {rows.length === 0 ? <Empty icon={PackageOpen} title={find || show !== 'all' ? 'No order matches' : 'No purchase orders yet'} /> : (
          <Card className="!p-0" testid="po-list"><ul className="divide-y divide-slate-100">{rows.map((o) => (
            <li key={o.id}><button type="button" onClick={() => setParam({ po: o.id, tab: 'orders' })} className={`flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50 ${dead(o) ? 'opacity-60' : ''}`} data-testid={`po-${o.id}`}>
              <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{o.supplier_name}</span><span className="block truncate text-xs text-slate-500">{o.po_number}, {fmtDate(o.day, { day: 'numeric', month: 'short', year: '2-digit' })}{(o.items || []).length ? `, ${o.items[0].name}${o.items.length > 1 ? ` and ${o.items.length - 1} more` : ''}` : ''}</span>{o.same_as && <span className="mt-0.5 flex items-center gap-1 text-xs text-slate-500"><Link2 className="h-3 w-3" />{o.source === 'odoo' ? `Same as ${o.same_as.po_number}, not counted again` : `Same as ${o.same_as.po_number} in Odoo`}</span>}</span>
              <span className="shrink-0 text-right"><span className="block text-sm font-semibold tabular-nums text-slate-900">{money(o.total)}</span><span className="flex items-center justify-end gap-1">{o.source === 'odoo' && <Chip tone="violet">Odoo</Chip>}<StepChip po={o} /></span></span><ChevronRight className="hidden h-4 w-4 shrink-0 text-slate-300 sm:block" />
            </button></li>))}</ul></Card>
        )}
      </>}
      <OrderSheet po={open} orders={orders} onClose={() => setParam({ po: null })} onCorrect={(po) => setForm({ po })} onReceive={setReceive} onChanged={() => { loadItems(); return load(); }} onRequest={(id) => setParam({ tab: 'requests', pr: id, po: null })} />
      <OrderForm open={!!form} po={form?.po || null} items={items} locations={locations} rules={rules} reloadItems={loadItems} onClose={() => setForm(null)} onSaved={(id) => { load(); setParam({ po: id, tab: 'orders' }); }} />
      <ReceiveForm open={!!receive} po={receive} items={items} onClose={() => setReceive(null)} onDone={() => { load(); loadItems(); }} />
    </div>
  );
}
