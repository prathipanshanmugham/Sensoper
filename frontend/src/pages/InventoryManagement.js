/* Inventory: what is in the store, what is running low, and what each item costs and sells for. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ChevronRight, MoreVertical, Package, Plus, Search } from 'lucide-react';
import { toast } from 'sonner';
import { brandsAPI, inventoryAPI, locationsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import Can from '../components/Can';
import { itemImage } from '../components/PhotoStrip';
import { Button } from '../components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../components/ui/dropdown-menu';
import { Card, Chip, Empty, Loading, PageHeader, Tile, Tiles, box, errText } from '../components/kit/PageBits';
import { useLiveRefresh } from '../lib/liveSync';
import { localDate } from '../lib/format';
import { gapText, place } from '../lib/stockItem';
import { money } from '../components/accounts/bits';
import { qty } from '../components/stock/ItemPicker';
import ItemForm from '../components/stock/ItemForm';
import ItemSheet from '../components/stock/ItemSheet';
import ImportDialog, { saveBlob } from '../components/stock/ImportDialog';
import CategoriesDialog from '../components/stock/CategoriesDialog';

const SHOW = { use: ['In use', (i) => i.active !== false], stock: ['In stock now', (i) => i.active !== false && !i.is_service && i.quantity > 0], low: ['Running low', (i) => i.low_stock_alert], out: ['Finished', (i) => i.active !== false && !i.is_service && i.quantity <= 0], gaps: ['Price needs a look', (i) => i.active !== false && !!gapText(i)], service: ['Services', (i) => i.active !== false && i.is_service], off: ['Not sold any more', (i) => i.active === false] };
const SORT = { name: ['By name', (a, b) => a.name.localeCompare(b.name)], few: ['Fewest first', (a, b) => a.quantity - b.quantity], value: ['Most money in it', (a, b) => b.quantity * b.unit_price - a.quantity * a.unit_price], place: ['By place', (a, b) => (place(a) || '~').localeCompare(place(b) || '~')] };

export default function InventoryManagement() {
  const { can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [items, setItems] = useState(null);
  const [categories, setCategories] = useState([]);
  const [locations, setLocations] = useState([]);
  const [brands, setBrands] = useState([]);
  const [find, setFind] = useState(() => sp.get('q') || '');       // Ctrl+K opens an item here, already searched
  const [cat, setCat] = useState('');
  const [where, setWhere] = useState('');
  const [sort, setSort] = useState('name');
  const [form, setForm] = useState(null);       // { item } or {} for a new one
  const [dialog, setDialog] = useState('');
  const setParam = useCallback((k, v) => { const n = new URLSearchParams(window.location.search); if (v) n.set(k, v); else n.delete(k); setSp(n, { replace: true }); }, [setSp]);
  const show = SHOW[sp.get('show')] ? sp.get('show') : 'use';
  const load = useCallback(() => Promise.all([inventoryAPI.getItems(), inventoryAPI.getCategories()]).then(([a, b]) => { setItems(a.data || []); setCategories(b.data || []); }).catch((e) => { toast.error(errText(e, 'Could not load the stock')); setItems((x) => x || []); }), []);
  useEffect(() => { load(); locationsAPI.list().then((r) => setLocations(r.data || [])).catch(() => {}); brandsAPI.list().then((r) => setBrands(r.data || [])).catch(() => {}); }, [load]);
  useLiveRefresh(['inventory', 'purchases', 'deliveries', 'sales'], load);
  const label = (slug) => categories.find((c) => c.slug === slug)?.name || String(slug || '').replace(/_/g, ' ');
  const branch = (i) => locations.find((l) => l.id === i.location_id)?.name || '';
  const rows = useMemo(() => {
    const words = find.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return (items || []).filter((i) => SHOW[show][1](i) && (!cat || i.category === cat) && (!where || (where === 'all' ? !i.location_id : i.location_id === where)) && words.every((w) => `${i.name} ${i.sku_code} ${i.supplier || ''} ${place(i)}`.toLowerCase().includes(w))).sort(SORT[sort][1]);
  }, [items, find, cat, where, show, sort]);
  if (!items) return <Loading />;
  const live = items.filter(SHOW.use[1]), kept = live.filter((i) => !i.is_service);
  const worth = kept.reduce((t, i) => t + Math.max(i.quantity, 0) * (i.unit_price || 0), 0), low = items.filter(SHOW.low[1]).length, gaps = live.filter(SHOW.gaps[1]).length;
  const download = async (kind) => { try { saveBlob((await inventoryAPI.exportItems(kind)).data, `stock_${localDate()}.${kind}`); } catch (e) { toast.error(errText(e, 'Could not download the list')); } };
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="inventory-page">
      <PageHeader icon={Package} title="Inventory">
        <Can module="module_inventory" action="create"><Button onClick={() => setForm({})} className="h-11 flex-1 bg-emerald-600 px-5 text-white hover:bg-emerald-700 sm:flex-none" data-testid="add-item-btn"><Plus className="mr-1.5 h-4 w-4" />Add item</Button></Can>
        <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" size="icon" className="h-11 w-11" aria-label="More" data-testid="inventory-more"><MoreVertical className="h-4 w-4" /></Button></DropdownMenuTrigger><DropdownMenuContent align="end">
          {can('module_kits') && <DropdownMenuItem asChild><Link to="/dashboard/inventory/kits" data-testid="material-kits-btn">Solution kits</Link></DropdownMenuItem>}
          {can('module_inventory', 'create') && <DropdownMenuItem onSelect={() => setDialog('import')} data-testid="import-inventory-btn">Bring in an Excel list</DropdownMenuItem>}
          {can('module_inventory', 'export') && <><DropdownMenuItem onSelect={() => download('xlsx')} data-testid="export-xlsx-btn">Download as Excel</DropdownMenuItem><DropdownMenuItem onSelect={() => download('pdf')} data-testid="export-pdf-btn">Download as PDF</DropdownMenuItem></>}
          {can('module_inventory', 'edit') && <DropdownMenuItem onSelect={() => setDialog('categories')} data-testid="manage-categories-btn">Categories</DropdownMenuItem>}
        </DropdownMenuContent></DropdownMenu>
      </PageHeader>
      <Tiles>
        <Tile label="Stock is worth" value={money(Math.round(worth))} sub={`${kept.filter((i) => i.quantity > 0).length} items, at cost before GST`} testid="tile-worth" />
        <Tile label="Running low" value={low} sub={low ? 'At or below their warning level' : 'Nothing to reorder'} onClick={() => setParam('show', 'low')} testid="tile-low" />
        <Tile label="Price needs a look" value={gaps} sub={gaps ? 'No cost, GST or margin, or sold below cost' : 'Every item can be quoted'} onClick={() => setParam('show', 'gaps')} testid="tile-gaps" />
      </Tiles>
      <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
        <div className="relative col-span-2 sm:min-w-[14rem] sm:flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Name, code, supplier or place" aria-label="Find an item" className={box('pl-9')} data-testid="search-items" /></div>
        <select value={show} onChange={(e) => setParam('show', e.target.value === 'use' ? '' : e.target.value)} aria-label="Which items" className={box('pr-8 sm:w-auto')} data-testid="filter-show">{Object.entries(SHOW).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select>
        <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category" className={box('pr-8 sm:w-auto sm:max-w-[12rem]')} data-testid="filter-category"><option value="">Every category</option>{categories.map((c) => <option key={c.id} value={c.slug}>{c.name}</option>)}</select>
        {locations.length > 1 && <select value={where} onChange={(e) => setWhere(e.target.value)} aria-label="Branch" className={box('pr-8 sm:w-auto')} data-testid="filter-location"><option value="">Every branch</option><option value="all">Shared by all branches</option>{locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</select>}
        <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Order" className={box('pr-8 sm:w-auto')} data-testid="sort-items">{Object.entries(SORT).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select>
      </div>
      {rows.length === 0 ? <Empty icon={Package} title={find || cat || where || show !== 'use' ? 'No item matches' : 'No items yet'} text={items.length ? undefined : 'Add the first one, or bring in an Excel list.'} /> : (
        <Card className="!p-0" testid="inventory-list"><ul className="divide-y divide-slate-100">{rows.map((i) => { const gap = gapText(i); return (
          <li key={i.id}><button type="button" onClick={() => setParam('item', i.id)} className={`flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-slate-50 ${i.active === false ? 'opacity-60' : ''}`} data-testid={`item-row-${i.id}`}>
            {itemImage(i) ? <img src={itemImage(i)} alt="" loading="lazy" className="h-10 w-10 shrink-0 rounded-md border border-slate-200 object-cover" /> : <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-slate-100 text-slate-400"><Package className="h-5 w-5" /></span>}
            <span className="min-w-0 flex-1"><span className="line-clamp-2 text-sm font-medium text-slate-900">{i.name}</span><span className="block truncate text-xs text-slate-500">{[i.sku_code, label(i.category), place(i), branch(i)].filter(Boolean).join(', ')}</span>{gap && <span className="block text-xs text-amber-800">{gap}</span>}</span>
            <span className="hidden w-28 shrink-0 text-right text-sm tabular-nums text-slate-600 sm:block">{i.sell_price > 0 ? money(i.sell_price) : '—'}<span className="block text-xs text-slate-500">{i.gst_percentage == null ? '' : `+ ${i.gst_percentage}% GST`}</span></span>
            <span className="w-20 shrink-0 text-right">{i.is_service ? <Chip>Service</Chip> : <><span className={`block text-sm font-semibold tabular-nums ${i.quantity < 0 || i.low_stock_alert ? 'text-rose-700' : 'text-slate-900'}`}>{qty(i.quantity)}</span><span className="text-xs text-slate-500">{i.low_stock_alert ? 'low' : 'in stock'}</span></>}</span><ChevronRight className="hidden h-4 w-4 shrink-0 text-slate-300 sm:block" />
          </button></li>); })}</ul></Card>
      )}
      <ItemSheet id={sp.get('item')} label={label((items.find((i) => i.id === sp.get('item')) || {}).category)} branch={branch(items.find((i) => i.id === sp.get('item')) || {})} key={`${sp.get('item')}-${form ? 'form' : ''}`} onClose={() => setParam('item', '')} onEdit={(item) => setForm({ item })} onChanged={load} />
      <ItemForm open={!!form} item={form?.item || null} categories={categories} locations={locations} brands={brands} onClose={() => setForm(null)} onSaved={(id) => { load(); setParam('item', id); }} />
      <ImportDialog open={dialog === 'import'} onClose={() => setDialog('')} onDone={load} />
      <CategoriesDialog open={dialog === 'categories'} categories={categories} items={items} onClose={() => setDialog('')} onChanged={load} />
    </div>
  );
}
