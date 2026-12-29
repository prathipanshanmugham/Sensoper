/* Direct sales: what was sold over the counter, to businesses and online; the bills, what is still due, and the items that sell. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ChevronRight, Plus, Search, ShoppingCart } from 'lucide-react';
import { toast } from 'sonner';
import { actionRequestsAPI, companyAPI, inventoryAPI, locationsAPI, quotesAPI, salesAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import Can from '../components/Can';
import { Button } from '../components/ui/button';
import { Card, Chip, Empty, Loading, PageHeader, PillTabs, Tile, Tiles, errText, fmtDate, box } from '../components/kit/PageBits';
import { useLiveRefresh } from '../lib/liveSync';
import { money, usePeriod } from '../components/accounts/bits';
import { qty } from '../components/stock/ItemPicker';
import SaleForm from '../components/sales/SaleForm';
import SaleSheet, { saleState } from '../components/sales/SaleSheet';

const D = { day: 'numeric', month: 'short', year: '2-digit' };
const SHOW = [['all', 'All'], ['due', 'Not fully paid'], ['back', 'Returned or cancelled']];

export default function DirectSalesPage() {
  const { user, can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [params, picker] = usePeriod('fy', 'sales-period');
  const [sales, setSales] = useState(null);
  const [sum, setSum] = useState(null);
  const [items, setItems] = useState([]);
  const [locations, setLocations] = useState([]);
  const [gstin, setGstin] = useState('');
  const [waiting, setWaiting] = useState(0);
  const [tab, setTab] = useState('sales');
  const [show, setShow] = useState('all');
  const [find, setFind] = useState('');
  const [form, setForm] = useState(null);          // { sale } to change one, { quote } to sell a quotation, {} for a new one
  const boss = ['admin', 'manager'].includes(user?.role);
  const open = sp.get('sale');

  const load = useCallback(async () => {
    try {
      const p = { start: params.date_from, end: params.date_to };
      const [l, s] = await Promise.all([salesAPI.list({ ...p, limit: 500 }), salesAPI.summary(p)]);
      setSales(l.data); setSum(s.data);
    } catch (e) { toast.error(errText(e, 'Could not load the sales')); setSales((x) => x || []); }
  }, [params]);
  const loadItems = useCallback(() => inventoryAPI.getItems().then((r) => setItems(r.data || [])).catch(() => {}), []);
  const loadWaiting = useCallback(() => { if (boss) actionRequestsAPI.list({ status: 'pending', resource_type: 'sale' }).then((r) => setWaiting((r.data || []).length)).catch(() => {}); }, [boss]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { loadItems(); loadWaiting(); locationsAPI.list().then((r) => setLocations(r.data || [])).catch(() => {}); companyAPI.getActive().then((r) => setGstin(r.data?.gst_number || '')).catch(() => {}); }, [loadItems, loadWaiting]);
  useLiveRefresh(['sales', 'money', 'inventory', 'action-requests'], () => { load(); loadItems(); loadWaiting(); });

  const setParam = useCallback((k, v) => { const n = new URLSearchParams(window.location.search); if (v) n.set(k, v); else n.delete(k); setSp(n, { replace: true }); }, [setSp]);
  const asked = sp.get('quote');
  useEffect(() => {        // "Make the sale" on a material quotation: its customer, items and discount come along
    if (!asked) return;
    quotesAPI.get(asked).then(({ data: q }) => {
      if (q.status === 'converted') { toast.error(`Quotation ${q.display_number} is already sold, bill ${q.invoice_number}`); setParam('quote', null); } else setForm({ quote: q });
    }).catch((e) => { toast.error(errText(e, 'Couldn’t open that quotation')); setParam('quote', null); });
  }, [asked, setParam]);
  const closeSheet = useCallback(() => setParam('sale', null), [setParam]);
  const closeForm = () => { setForm(null); if (asked) setParam('quote', null); };

  const rows = useMemo(() => {
    const q = find.trim().toLowerCase();
    return (sales || []).filter((s) => (show === 'all' || (show === 'back' ? ['returned', 'cancelled'].includes(s.status) || s.part_returned : s.source === 'odoo' ? s.odoo_bill?.left >= 1 : (s.balance_due || 0) >= 1 && !['returned', 'cancelled'].includes(s.status)))
      && (!q || `${s.customer?.name} ${s.customer?.phone || ''} ${s.invoice_number} ${(s.lines || []).map((l) => l.name).join(' ')}`.toLowerCase().includes(q)));
  }, [sales, find, show]);
  const due = (sales || []).filter((s) => s.source !== 'odoo' && !['returned', 'cancelled'].includes(s.status)).reduce((t, s) => t + ((s.balance_due || 0) >= 1 ? s.balance_due : 0), 0);
  const inOdoo = (sales || []).reduce((t, s) => t + (s.source === 'odoo' && s.odoo_bill?.left >= 1 ? s.odoo_bill.left : 0), 0);
  const known = sum ? Math.max(sum.total_net - sum.unknown_cost_value, 0) : 0;
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="sales-page">
      <PageHeader icon={ShoppingCart} title="Direct sales">
        {picker}
        <Can module="module_direct_sales" action="create"><Button onClick={() => setForm({})} className="h-11 flex-1 bg-emerald-600 px-5 text-white hover:bg-emerald-700 sm:flex-none" data-testid="new-sale"><Plus className="mr-1.5 h-4 w-4" />New sale</Button></Can>
      </PageHeader>
      {waiting > 0 && <Link to="/dashboard/approvals" className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-950">{waiting} {waiting === 1 ? 'request' : 'requests'} to cancel a sale {waiting === 1 ? 'is' : 'are'} waiting for you<ChevronRight className="ml-auto h-4 w-4" /></Link>}
      {!sales || !sum ? <Loading /> : <>
        <Tiles>
          <Tile label="Sold, with GST" value={money(Math.round(sum.total_revenue))} sub={`${sum.sale_count} ${sum.sale_count === 1 ? 'bill' : 'bills'}, ${money(Math.round(sum.total_net))} before GST`} testid="tile-sold" />
          <Tile label="Still to collect" value={money(Math.round(due))} sub={inOdoo >= 1 ? `and ${money(Math.round(inOdoo))} on Odoo’s invoices` : due ? 'See who under “Not fully paid”' : 'Every bill is paid'} onClick={() => { setTab('sales'); setShow('due'); }} testid="tile-due" />
          {can('module_pricelist') && <Tile label="Profit" value={sum.margin_pct == null ? '—' : money(Math.round(sum.total_margin))} sub={sum.margin_pct == null ? 'No item has a cost yet' : `${sum.margin_pct}% of ${money(Math.round(known))}${sum.unknown_cost_value > 1 ? `. No cost for ${money(Math.round(sum.unknown_cost_value))}` : ''}`} testid="tile-profit" />}
          <Tile label="Average bill" value={money(Math.round(sum.avg_ticket))} sub={`${qty(sum.total_units)} units sold`} testid="tile-average" />
        </Tiles>
        <div className="flex flex-wrap items-center gap-3">
          <PillTabs tabs={[['sales', 'Bills'], ['items', 'Items sold']]} value={tab} onChange={setTab} label="Direct sales" testid="sales-tab" />
          {tab === 'sales' && <><select value={show} onChange={(e) => setShow(e.target.value)} aria-label="Which bills" className={box('w-auto pr-8')} data-testid="sales-show">{SHOW.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
            <div className="relative min-w-[12rem] flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Customer, bill number or item" className={box('pl-9')} data-testid="sales-search" /></div></>}
        </div>
        {tab === 'items' ? (
          !sum.top_items.length ? <Empty title="Nothing sold in this period" /> : <Card className="!p-0"><ul className="divide-y divide-slate-100">{sum.top_items.map((i) => (
            <li key={i.name} className="flex items-center gap-3 px-4 py-2.5"><div className="min-w-0 flex-1"><p className="truncate text-sm font-medium text-slate-900">{i.name}</p><p className="text-xs text-slate-500">{qty(i.units)} sold</p></div><div className="shrink-0 text-right"><p className="text-sm font-semibold tabular-nums">{money(Math.round(i.revenue))}</p>{can('module_pricelist') && <p className="text-xs text-slate-500">{i.cost_known ? `${money(Math.round(i.margin))} profit` : 'cost not known'}</p>}</div></li>
          ))}</ul></Card>
        ) : rows.length === 0 ? <Empty icon={ShoppingCart} title={find || show !== 'all' ? 'No bill matches' : 'No sale in this period'} text={find || show !== 'all' ? undefined : 'Press New sale, or choose another period.'} /> : (
          <Card className="!p-0"><ul className="divide-y divide-slate-100">{rows.map((s) => { const [label, tone] = saleState(s); return (
            <li key={s.id}><button type="button" onClick={() => setParam('sale', s.id)} className={`flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50 ${['returned', 'cancelled'].includes(s.status) ? 'opacity-60' : ''}`} data-testid={`sale-row-${s.id}`}>
              <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{s.customer?.name}</span><span className="block truncate text-xs text-slate-500">{s.invoice_number}, {fmtDate(s.sale_date, D)}<span className="hidden sm:inline">, {(s.lines || []).map((l) => l.name).join(', ')}</span></span></span>
              <span className="shrink-0 text-right"><span className="block text-sm font-semibold tabular-nums text-slate-900">{money(s.grand_total)}</span><Chip tone={tone}>{label}</Chip></span>
            </button></li>); })}</ul></Card>
        )}
      </>}
      <SaleSheet id={open} onClose={closeSheet} onEdit={(sale) => setForm({ sale })} onChanged={load} />
      <SaleForm open={!!form} sale={form?.sale} quote={form?.quote} items={items} locations={locations} companyGstin={gstin} onClose={closeForm} onSaved={({ id }) => { load(); loadItems(); if (id) setParam('sale', id); }} />
    </div>
  );
}
