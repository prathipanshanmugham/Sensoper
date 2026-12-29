/* Online orders: what sold on Amazon, Flipkart and the like, what they still owe us, and what is listed where. */
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Plus, ShoppingBag, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { ecommerceAPI, inventoryAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Card, Chip, Empty, Loading, PageHeader, PillTabs, Tile, Tiles, box, errText, fmtDate, todayISO } from '../components/kit/PageBits';
import { money } from '../components/accounts/bits';
import { DEAD, ImportOrders, OrderForm, OrderSheet, STATE } from '../components/ecommerce/OrderParts';
import { Platforms, ProductForm, ProductList } from '../components/ecommerce/ProductParts';

const SHOW = { all: ['Every order', () => true], open: ['To send', (o) => o.order_status === 'placed'], owed: ['Not paid to us yet', (o) => !DEAD.includes(o.order_status) && o.payment_status !== 'settled'], odd: ['Paid a different amount', (o, odd) => odd.has(o.id)], back: ['Returned or cancelled', (o) => DEAD.includes(o.order_status)] };

export default function EcommercePage() {
  const { can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const tab = sp.get('tab') === 'products' ? 'products' : 'orders', show = SHOW[sp.get('show')] ? sp.get('show') : 'all', platform = sp.get('platform') || '', openId = sp.get('order') || '';
  const [d, setD] = useState(null);
  const [items, setItems] = useState([]);
  const [dlg, setDlg] = useState('');          // order | import | product | platforms
  const [row, setRow] = useState(null);
  const [find, setFind] = useState('');
  const go = (patch) => setSp((p) => { const n = new URLSearchParams(p); Object.entries(patch).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); return n; }, { replace: true });
  const load = useCallback(() => Promise.all([ecommerceAPI.orders.list(), ecommerceAPI.products.list(), ecommerceAPI.reconciliation()]).then(([o, p, r]) => setD({ orders: o.data || [], products: p.data.rows || [], platforms: p.data.platforms || [], money: r.data })).catch((e) => { toast.error(errText(e, 'Could not load the online orders')); setD((x) => x || { orders: [], products: [], platforms: [], money: { rows: [] } }); }), []);
  useEffect(() => { load(); inventoryAPI.getItems().then((r) => setItems(r.data || [])).catch(() => {}); }, [load]);
  useLiveRefresh(['ecommerce', 'inventory'], load);
  if (!d) return <Loading />;
  const canAdd = can('module_ecommerce', 'create'), canEdit = can('module_ecommerce', 'edit'), canDelete = can('module_ecommerce', 'delete'), odd = new Set(d.money.rows.filter((r) => r.mismatch).map((r) => r.id)), q = find.trim().toLowerCase();
  const orders = d.orders.filter((o) => SHOW[show][1](o, odd) && (!platform || o.platform_id === platform) && (!q || `${o.platform_order_id} ${o.customer_name_masked || ''} ${(o.lines || []).map((l) => l.name).join(' ')}`.toLowerCase().includes(q)));
  const month = todayISO().slice(0, 7), sold = d.orders.filter((o) => String(o.order_date).startsWith(month) && !DEAD.includes(o.order_status)), count = (k) => d.orders.filter((o) => SHOW[k][1](o, odd)).length;
  const first = canAdd && !d.platforms.length && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setDlg('platforms')} data-testid="platforms-btn"><Plus className="mr-1.5 h-4 w-4" />Add a platform</Button>;
  return (
    <div className="mx-auto max-w-4xl space-y-4 px-4 py-5" data-testid="ecommerce-page">
      <PageHeader icon={ShoppingBag} title="Online orders">{d.platforms.length > 0 && canAdd && (tab === 'orders' ? <><Button className="h-11 flex-1 bg-emerald-600 text-white hover:bg-emerald-700 sm:flex-none" onClick={() => setDlg('order')} data-testid="record-order-btn"><Plus className="mr-1.5 h-4 w-4" />New order</Button><Button variant="outline" className="h-11" onClick={() => setDlg('import')} data-testid="import-orders-btn"><Upload className="mr-1.5 h-4 w-4" />From a file</Button></> : <Button className="h-11 flex-1 bg-emerald-600 text-white hover:bg-emerald-700 sm:flex-none" onClick={() => { setRow(null); setDlg('product'); }} data-testid="add-product-btn"><Plus className="mr-1.5 h-4 w-4" />List an item</Button>)}{d.platforms.length > 0 && canEdit && tab === 'products' && <Button variant="outline" className="h-11" onClick={() => setDlg('platforms')} data-testid="platforms-btn">Platforms</Button>}</PageHeader>
      <PillTabs tabs={[['orders', 'Orders'], ['products', 'Listed items']]} value={tab} onChange={(k) => setSp(k === 'orders' ? {} : { tab: k }, { replace: true })} label="Online" testid="ecommerce-tab" />
      {tab === 'products' ? <ProductList rows={d.products} platforms={d.platforms} add={first} onOpen={(r) => { if (canEdit) { setRow(r); setDlg('product'); } }} /> : <>
        {d.orders.length > 0 && <Tiles>
          <Tile label="Sold this month" value={money(Math.round(sold.reduce((t, o) => t + (o.order_total || 0), 0)))} sub={`${sold.length} ${sold.length === 1 ? 'order' : 'orders'}`} onClick={() => go({ show: '' })} />
          <Tile label="To send" value={count('open')} tone={count('open') ? 'warn' : undefined} onClick={() => go({ show: 'open' })} testid="ecom-to-send" />
          <Tile label="They still owe us" value={money(Math.round(d.money.to_come || 0))} onClick={() => go({ show: 'owed' })} testid="ecom-owed" />
          <Tile label="Paid a different amount" value={count('odd')} tone={count('odd') ? 'bad' : undefined} onClick={() => go({ show: 'odd' })} testid="ecom-odd" />
        </Tiles>}
        {d.orders.length > 0 && <div className="grid grid-cols-2 gap-2 sm:flex"><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Order number, item or customer" aria-label="Find an order" className={box('col-span-2 sm:flex-1')} data-testid="orders-search" /><select value={show} onChange={(e) => go({ show: e.target.value === 'all' ? '' : e.target.value })} aria-label="Show" className={box(`sm:w-auto pr-8 ${d.platforms.length > 1 ? '' : 'col-span-2'}`)} data-testid="orders-show">{Object.entries(SHOW).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select>{d.platforms.length > 1 && <select value={platform} onChange={(e) => go({ platform: e.target.value })} aria-label="Platform" className={box('sm:w-auto pr-8')}><option value="">Every platform</option>{d.platforms.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}</div>}
        {orders.length === 0 ? <Empty icon={ShoppingBag} title={d.orders.length ? 'Nothing here' : 'No online orders yet'} text={d.orders.length ? undefined : 'For what you sell on Amazon, Flipkart or your own shop. Each order takes its stock out, and you see what the platform still owes you.'}>{first}</Empty> : <Card className="!p-0"><ul className="divide-y divide-slate-100" data-testid="orders-table">{orders.slice(0, 300).map((o) => { const [l, t] = STATE[o.order_status] || [o.order_status, 'slate']; return <li key={o.id}><button type="button" onClick={() => go({ order: o.id })} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`order-row-${o.id}`}><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{(o.lines || []).map((x) => x.name).filter(Boolean).join(', ') || o.platform_order_id}</span><span className="block truncate text-xs text-slate-500">{[o.platform_name, o.platform_order_id, fmtDate(o.order_date, { day: 'numeric', month: 'short' })].join(', ')}</span></span><span className="shrink-0 text-right"><span className="block text-sm font-semibold tabular-nums text-slate-900">{money(o.order_total)}</span><Chip tone={odd.has(o.id) ? 'red' : t}>{odd.has(o.id) ? 'Paid differently' : l}</Chip></span></button></li>; })}</ul></Card>}
      </>}
      <OrderForm open={dlg === 'order'} platforms={d.platforms} products={d.products} items={items} onClose={() => setDlg('')} onDone={load} />
      <ImportOrders open={dlg === 'import'} platforms={d.platforms} onClose={() => setDlg('')} onDone={load} />
      <ProductForm open={dlg === 'product'} row={row} platforms={d.platforms} items={items} onClose={() => setDlg('')} onDone={load} />
      <Platforms open={dlg === 'platforms'} platforms={d.platforms} canDelete={canDelete} onClose={() => setDlg('')} onChanged={load} />
      <OrderSheet order={d.orders.find((o) => o.id === openId)} canEdit={canEdit} canDelete={canDelete} onClose={() => go({ order: '' })} onChanged={load} />
    </div>
  );
}
