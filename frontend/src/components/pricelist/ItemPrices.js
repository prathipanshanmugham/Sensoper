/* What every item costs and sells for. Items without a margin or GST come first when asked: quotations can't price those. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Tags } from 'lucide-react';
import { toast } from 'sonner';
import { companyAPI, pricelistAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import { Card, Chip, Empty, Loading, box, errText } from '../kit/PageBits';
import { money } from '../accounts/bits';
import PriceDialog from './PriceDialog';
import { BulkDialog, HistoryDialog, PdfDialog } from './PriceDialogs';

const OTHER = 'uncategorised';
/** What is still missing before a quotation can use this price. */
export const gaps = (r) => r.gaps || [];
const SHOW = { now: ['Sold now', (r) => r.active], gaps: ['Price not complete', (r) => r.active && gaps(r).length > 0], loss: ['Sold below cost', (r) => r.active && !r.margin_missing && r.margin_pct < 0], gone: ['Not sold any more', (r) => !r.active] };

export default function ItemPrices({ dialog, onDialog }) {
  const { isAdmin, can } = useAuth();
  const canEdit = can('module_pricelist', 'edit');
  const [sp, setSp] = useSearchParams();
  const show = SHOW[sp.get('show')] ? sp.get('show') : 'now', cat = sp.get('cat') || '', openId = sp.get('item') || '';
  const [data, setData] = useState(null);
  const [plan, setPlan] = useState([]);
  const [find, setFind] = useState('');
  const [picked, setPicked] = useState([]);
  const [busy, setBusy] = useState(false);
  const go = useCallback((patch) => setSp((p) => { const n = new URLSearchParams(p); Object.entries(patch).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); return n; }, { replace: true }), [setSp]);
  const load = useCallback(() => {
    if (isAdmin) pricelistAPI.normalisePreview().then((r) => setPlan((r.data.plan || []).filter((p) => p.to))).catch(() => {});
    return pricelistAPI.list({ status: 'all' }).then((r) => setData(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the prices')); setData((d) => d || { items: [], categories: [] }); });
  }, [isAdmin]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['inventory', 'pricelist'], load);
  const rows = useMemo(() => { const q = find.trim().toLowerCase(); return (data?.items || []).filter((r) => SHOW[show][1](r) && (!cat || r.category === cat) && (!q || `${r.name} ${r.sku_code || ''} ${r.supplier || ''} ${r.hsn_code || ''}`.toLowerCase().includes(q))); }, [data, find, show, cat]);
  if (!data) return <Loading />;
  const open = data.items.find((r) => r.id === openId), now = data.items.filter((r) => r.active), short = now.filter(SHOW.gaps[1]), movable = plan.reduce((n, p) => n + p.count, 0);
  const sort = async () => { setBusy(true); try { const r = await pricelistAPI.normaliseApply(); toast.success(`${r.data.moved} items sorted`); load(); } catch (e) { toast.error(errText(e, 'Could not sort them')); } finally { setBusy(false); } };
  const changed = (row) => setData((d) => ({ ...d, items: d.items.map((x) => (x.id === row.id ? row : x)) }));
  const next = (id) => { const at = rows.findIndex((r) => r.id === id), to = rows[at + 1]; go({ item: to?.id || '' }); if (!to) toast.message('That was the last one'); };
  const all = rows.length > 0 && rows.every((r) => picked.includes(r.id));
  const pdf = async (o) => {
    const groups = data.categories.filter((c) => o.categories.includes(c.slug)).map((c) => ({ slug: c.slug, label: c.name === 'Uncategorised' ? 'Other items' : c.name, items: now.filter((r) => r.category === c.slug && (o.showCost || (!gaps(r).length && r.selling_price > 0))) })).filter((g) => g.items.length);
    if (!groups.length) { toast.error('No item in these categories has a full price yet'); return false; }
    try { const { generatePriceListPDF } = await import('../../utils/priceListPDF'); await generatePriceListPDF({ groups, company: (await companyAPI.getActive()).data, options: o }); return true; }
    catch { toast.error('Could not make the PDF'); return false; }
  };
  return (
    <div className="space-y-4" data-testid="pricelist-page">
      {short.length > 0 && show !== 'gaps' && <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950" data-testid="pricelist-missing-banner"><span>{short.length} {short.length === 1 ? 'item has' : 'items have'} no cost, margin or GST yet. Quotations can’t price {short.length === 1 ? 'it' : 'them'} properly.</span><button type="button" className="min-h-[44px] font-medium underline" onClick={() => go({ show: 'gaps', cat: '' })}>Show {short.length === 1 ? 'it' : 'them'}</button></div>}
      {isAdmin && movable > 0 && <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700" data-testid="normalise-banner"><span>{movable} {movable === 1 ? 'item has' : 'items have'} an old category name.</span><button type="button" disabled={busy} className="min-h-[44px] font-medium text-emerald-700 underline" onClick={sort} data-testid="normalise-apply-btn">Put them in the right category</button></div>}
      <div className="grid grid-cols-2 gap-2 sm:flex">
        <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find by name, code or supplier" aria-label="Find an item" className={box('col-span-2 sm:flex-1')} data-testid="pricelist-search" />
        <select value={cat} onChange={(e) => go({ cat: e.target.value })} aria-label="Category" className={box('sm:w-auto pr-8')} data-testid="pricelist-category"><option value="">Every category</option>{data.categories.map((c) => <option key={c.slug} value={c.slug}>{c.slug === OTHER ? 'No category' : c.name} ({now.filter((r) => r.category === c.slug).length})</option>)}</select>
        <select value={show} onChange={(e) => go({ show: e.target.value === 'now' ? '' : e.target.value })} aria-label="Show" className={box('sm:w-auto pr-8')} data-testid="pricelist-status-filter">{Object.entries(SHOW).map(([k, [l, f]]) => <option key={k} value={k}>{l} ({data.items.filter(f).length})</option>)}</select>
      </div>
      {rows.length === 0 ? <Empty icon={Tags} title={find ? `Nothing matches “${find}”` : 'Nothing here'} text={data.items.length ? undefined : 'Items are added under Stock.'} /> : <Card className="!p-0">
        {canEdit && <label className="flex min-h-[44px] items-center gap-3 border-b border-slate-100 px-4 text-xs text-slate-600"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={all} onChange={() => setPicked(all ? [] : rows.map((r) => r.id))} data-testid="pricelist-select-all" />{picked.length ? `${picked.length} chosen` : `Choose all ${rows.length} to change them together`}</label>}
        <ul className="divide-y divide-slate-100" data-testid="pricelist-table">{rows.map((r) => { const missing = gaps(r); return (
          <li key={r.id} className="flex items-center" data-testid={`pricelist-row-${r.id}`}>
            {canEdit && <label className="flex min-h-[56px] shrink-0 items-center pl-4 pr-3"><input type="checkbox" aria-label={`Choose ${r.name}`} className="h-5 w-5 accent-emerald-600" checked={picked.includes(r.id)} onChange={() => setPicked((p) => (p.includes(r.id) ? p.filter((x) => x !== r.id) : [...p, r.id]))} /></label>}
            <button type="button" onClick={() => go({ item: r.id })} className={`flex min-w-0 flex-1 items-center gap-3 py-3 pr-4 text-left hover:bg-slate-50 ${canEdit ? '' : 'pl-4'}`}>
              <span className="min-w-0 flex-1"><span className="line-clamp-2 text-sm font-medium text-slate-900">{r.name}</span><span className="block truncate text-xs text-slate-500">{[r.sku_code, r.category === OTHER ? 'no category' : r.category_label].filter(Boolean).join(', ')}</span></span>
              <span className="hidden w-24 shrink-0 text-right text-sm tabular-nums text-slate-600 sm:block">{r.unit_price > 0 ? money(r.unit_price) : ''}<span className="block text-xs text-slate-400">cost</span></span>
              <span className="hidden w-16 shrink-0 text-right text-sm tabular-nums text-slate-600 sm:block">{r.margin_missing ? '' : `${Math.round(r.margin_pct * 100) / 100}%`}<span className="block text-xs text-slate-400">margin</span></span>
              <span className="shrink-0 text-right sm:w-36">{missing.length ? <Chip tone="amber">No {missing.join(', ')}</Chip> : <><span className="text-sm font-semibold tabular-nums text-slate-900">{money(r.price_incl_gst)}</span><span className={`block text-xs ${r.margin_pct < 0 ? 'text-rose-700' : 'text-slate-500'}`}>{r.margin_pct < 0 ? 'below cost' : `with ${r.gst_pct}% GST`}</span></>}</span>
            </button>
          </li>); })}</ul></Card>}
      {picked.length > 0 && <div className="sticky bottom-20 z-20 flex items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-lg md:bottom-4"><span className="text-sm text-slate-700">{picked.length} chosen</span><span className="flex gap-2"><Button variant="outline" className="h-11" onClick={() => setPicked([])}>Clear</Button><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => onDialog('bulk')} data-testid="pricelist-bulk-btn">Change their price</Button></span></div>}
      <PriceDialog item={open} categories={data.categories.filter((c) => c.slug !== OTHER)} canEdit={canEdit} onClose={() => go({ item: '' })} onSaved={changed} onNext={rows.some((r) => r.id === openId) ? () => next(openId) : null} />
      <BulkDialog open={dialog === 'bulk'} ids={picked} onClose={() => onDialog('')} onDone={() => { setPicked([]); load(); }} />
      <HistoryDialog open={dialog === 'history'} onClose={() => onDialog('')} />
      <PdfDialog open={dialog === 'pdf'} categories={data.categories.filter((c) => now.some((r) => r.category === c.slug))} short={short.length} onClose={() => onDialog('')} onMake={pdf} />
    </div>
  );
}
