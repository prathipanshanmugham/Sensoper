/* Serial numbers of panels, inverters and batteries: find any of them, see where it is, and enter the ones that are missing. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Barcode, ChevronRight, Plus, ScanLine, Search } from 'lucide-react';
import { toast } from 'sonner';
import { serialsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Card, Chip, Empty, Loading, PageHeader, PillTabs, Tile, Tiles, box, errText, fmtDate } from '../components/kit/PageBits';
import { qty } from '../components/stock/ItemPicker';
import SerialEntry from '../components/serials/SerialEntry';
import SerialSheet from '../components/serials/SerialSheet';
import Scanner, { canScan } from '../components/serials/Scanner';
import { DcrChip, TONE, warrantyText } from '../components/serials/bits';

const D = { day: 'numeric', month: 'short', year: '2-digit' };
const SHOW = [['', 'Everywhere'], ['store', 'In the store'], ['project', 'At sites'], ['sale', 'Sold'], ['claim', 'Warranty claims'], ['soon', 'Warranty ends in 60 days'], ['ndcr', 'NDCR panels'], ['brand', 'Back with the brand'], ['replaced', 'Replaced'], ['gone', 'Lost or scrapped']];
const query = (show) => (show === 'claim' ? { claim: true } : show === 'soon' ? { ends_soon: true } : show === 'ndcr' ? { dcr: false } : show ? { at: show } : {});
const PLACE = { po: 'Purchase', delivery: 'Delivery', sale: 'Sale' };

export default function SerialsPage() {
  const { can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [d, setD] = useState(null);
  const [todo, setTodo] = useState(null);
  const [tab, setTab] = useState('all');
  const [show, setShow] = useState(sp.get('show') || '');
  const [find, setFind] = useState(sp.get('q') || '');
  const [asked, setAsked] = useState(sp.get('q') || '');
  const [kind, setKind] = useState('');
  const [adding, setAdding] = useState(false);
  const [scan, setScan] = useState(false);
  const open = sp.get('serial');
  const setParam = useCallback((k, v) => { const n = new URLSearchParams(window.location.search); if (v) n.set(k, v); else n.delete(k); setSp(n, { replace: true }); }, [setSp]);
  useEffect(() => { const t = setTimeout(() => setAsked(find.trim()), 300); return () => clearTimeout(t); }, [find]);
  const load = useCallback(() => serialsAPI.list({ q: asked || undefined, kind: kind || undefined, ...query(show) }).then((r) => setD(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the serial numbers')); setD((x) => x || { rows: [], total: 0, counts: { store_items: [] } }); }), [asked, kind, show]);
  const loadTodo = useCallback(() => serialsAPI.missing().then((r) => setTodo(r.data.rows)).catch(() => setTodo([])), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { loadTodo(); }, [loadTodo]);
  useLiveRefresh(['serials', 'deliveries', 'purchases', 'sales'], () => { load(); loadTodo(); });
  const store = useMemo(() => d?.counts.store_items || [], [d]);
  if (!d) return <Loading />;
  const c = d.counts, any = c.store + c.project + c.sale + c.brand + c.replaced + c.gone > 0;
  const skip = async (r) => { try { await serialsAPI.skip(r.place, r.ref); toast.success('Not listed any more'); loadTodo(); } catch (e) { toast.error(errText(e)); } };
  const found = (code) => { setScan(false); setTab('all'); setShow(''); setFind(code); return true; };
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="serials-page">
      <PageHeader icon={Barcode} title="Serial numbers">
        {canScan() && <Button variant="outline" className="h-11" onClick={() => setScan((x) => !x)}><ScanLine className="mr-1.5 h-4 w-4" />Scan to find</Button>}
        {can('module_inventory', 'create') && <Button onClick={() => setAdding(true)} className="h-11 flex-1 bg-emerald-600 px-5 text-white hover:bg-emerald-700 sm:flex-none" data-testid="add-serials"><Plus className="mr-1.5 h-4 w-4" />Add to the store</Button>}
      </PageHeader>
      {scan && <Scanner onCode={found} onClose={() => setScan(false)} />}
      <Tiles>
        <Tile label="In the store" value={qty(c.store)} sub={store.length ? `${store.length} ${store.length === 1 ? 'item' : 'items'}` : 'None yet'} onClick={() => { setTab('all'); setShow('store'); }} testid="serials-store" />
        <Tile label="At sites" value={qty(c.project)} onClick={() => { setTab('all'); setShow('project'); }} testid="serials-sites" />
        <Tile label="Sold" value={qty(c.sale)} onClick={() => { setTab('all'); setShow('sale'); }} testid="serials-sold" />
        <Tile label="Warranty claims" value={qty(c.claims)} sub={c.claims ? 'Waiting for the brand' : 'None open'} tone={c.claims ? 'warn' : undefined} onClick={() => { setTab('all'); setShow('claim'); }} testid="serials-claims" />
      </Tiles>
      <PillTabs tabs={[['all', 'All numbers'], ['todo', 'To enter', todo?.length || 0], ['store', 'In the store']]} value={tab} onChange={setTab} label="Serial numbers" testid="serials-tab" />
      {tab === 'todo' ? (!todo ? <Loading /> : todo.length === 0 ? <Empty icon={Barcode} title="Nothing is missing" text="Purchases, deliveries and sales of the last three months whose panels, inverters or batteries have no number yet are listed here." /> : (
        <Card className="!p-0" testid="serials-todo"><ul className="divide-y divide-slate-100">{todo.map((r) => <li key={`${r.place}-${r.ref}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3"><Link to={r.link} className="min-w-[12rem] flex-1 hover:underline"><span className="block text-sm font-medium text-slate-900">{r.who}</span><span className="block text-xs text-slate-500">{[PLACE[r.place], r.number, fmtDate(r.day, D)].filter(Boolean).join(', ')}. {r.what}</span></Link><Chip tone="amber">{r.need - r.have} without a number</Chip><Button variant="ghost" size="sm" className="h-9 text-slate-600" onClick={() => skip(r)}>Not needed</Button></li>)}</ul></Card>
      )) : tab === 'store' ? (store.length === 0 ? <Empty icon={Barcode} title="No number is in the store" text="Enter them when a purchase comes in, or press Add to the store." /> : (
        <Card className="!p-0"><ul className="divide-y divide-slate-100">{store.map((i) => <li key={i.item_id || i.name} className="flex items-center gap-3 px-4 py-3 text-sm"><span className="min-w-0 flex-1"><span className="block font-medium text-slate-900">{i.name} <DcrChip dcr={i.dcr} /></span><span className="block text-xs text-slate-500">{i.item_id ? `${qty(i.in_stock)} in stock by the count` : 'Not in the stock list'}</span></span>
          <span className="shrink-0 text-right"><span className="block font-semibold tabular-nums">{qty(i.numbers)}</span>{i.item_id && i.numbers > i.in_stock ? <Chip tone="amber">{qty(i.numbers - i.in_stock)} went out unnamed</Chip> : i.item_id && i.numbers < i.in_stock ? <span className="text-xs text-slate-500">{qty(i.in_stock - i.numbers)} without a number</span> : null}</span></li>)}</ul></Card>
      )) : <>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[14rem] flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Number, item, customer or bill" aria-label="Find a serial number" className={box('pl-9')} data-testid="serials-search" /></div>
          <select value={show} onChange={(e) => setShow(e.target.value)} aria-label="Which ones" className={box('w-auto pr-8')} data-testid="serials-show">{SHOW.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="What" className={box('w-auto pr-8')}><option value="">All kinds</option><option value="panel">Panels</option><option value="inverter">Inverters</option><option value="battery">Batteries</option></select>
        </div>
        {d.rows.length === 0 ? <Empty icon={Barcode} title={any ? 'None matches' : 'No serial number yet'} text={any ? undefined : 'Enter them on a purchase when it comes in, then pick them on the delivery or the sale. Warranty and DCR follow from there.'} /> : (
          <Card className="!p-0" testid="serials-list"><ul className="divide-y divide-slate-100">{d.rows.map((s) => <li key={s.id}><button type="button" onClick={() => setParam('serial', s.id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`serial-row-${s.serial}`}>
            <span className="min-w-0 flex-1"><span className="block break-all text-sm font-medium tabular-nums text-slate-900">{s.serial}</span><span className="block truncate text-xs text-slate-500">{[s.item_name, s.where, warrantyText(s.warranty)].filter(Boolean).join(', ')}</span></span>
            <span className="flex shrink-0 flex-col items-end gap-1"><Chip tone={TONE[s.at]}>{s.state}</Chip>{s.claim ? <Chip tone="amber">Claim</Chip> : s.needs_dcr ? <Chip tone="red">NDCR, subsidy</Chip> : <DcrChip dcr={s.dcr} />}</span><ChevronRight className="hidden h-4 w-4 text-slate-300 sm:block" /></button></li>)}</ul>
            {d.total > d.rows.length && <p className="border-t border-slate-100 px-4 py-3 text-xs text-slate-500">Showing {d.rows.length} of {qty(d.total)}. Search to find the others.</p>}</Card>)}
      </>}
      <SerialEntry open={adding} place="store" onClose={() => setAdding(false)} onSaved={load} />
      <SerialSheet id={open} onClose={() => setParam('serial', null)} onChanged={load} />
    </div>
  );
}
