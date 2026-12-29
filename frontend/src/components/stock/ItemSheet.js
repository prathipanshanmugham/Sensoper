/* One stock item: how many, what it costs and sells for, where it is, and everything that changed its count. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Package, Pencil, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { inventoryAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Loading, errText, fmtDate } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import { itemImage } from '../PhotoStrip';
import { money } from '../accounts/bits';
import { qty } from './ItemPicker';
import { gapText, place } from '../../lib/stockItem';

const LINKS = { sale: (id) => `/dashboard/sales?sale=${id}`, purchase_order: (id) => `/dashboard/purchase-inbound?tab=orders&po=${id}`, delivery: (id) => `/dashboard/delivery-outbound?delivery=${id}`, project: (id) => `/dashboard/projects/${id}?tab=work` };

export default function ItemSheet({ id, label, branch, onClose, onEdit, onChanged }) {
  const { can } = useAuth();
  const [i, setI] = useState(null);
  const load = useCallback(() => (id ? inventoryAPI.getItem(id).then((r) => setI(r.data)).catch((e) => { toast.error(errText(e, 'That item was not found')); onClose(); }) : setI(null)), [id, onClose]);
  useEffect(() => { setI(null); load(); }, [load]);
  if (!id) return null;
  const remove = async () => {
    if (!(await confirmAction({ title: `Delete ${i.name}?`, message: 'Only for an item added by mistake. One that was sold or bought is kept; mark it as “not sold any more” instead.', confirmLabel: 'Delete', tone: 'danger' }))) return;
    try { await inventoryAPI.deleteItem(i.id); toast.success('Deleted'); onChanged(); onClose(); } catch (e) { toast.error(errText(e, 'Could not delete it')); }
  };
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg" data-testid="item-sheet">
        {!i ? <><SheetHeader><SheetTitle className="sr-only">Item</SheetTitle><SheetDescription className="sr-only">Loading</SheetDescription></SheetHeader><Loading /></> : <>
          <SheetHeader className="text-left"><div className="flex items-start gap-3 pr-6">{itemImage(i) ? <img src={itemImage(i)} alt="" className="h-14 w-14 shrink-0 rounded-lg border border-slate-200 object-cover" /> : <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-400"><Package className="h-6 w-6" /></span>}<div className="min-w-0"><SheetTitle className="font-['Outfit'] leading-snug">{i.name}</SheetTitle><SheetDescription className="text-xs">{[i.sku_code, label, branch].filter(Boolean).join(', ')}</SheetDescription></div></div></SheetHeader>
          <div className="mt-4 space-y-5">
            {!i.is_service && <p className="flex flex-wrap items-baseline gap-2"><span className={`font-['Outfit'] text-3xl font-semibold tabular-nums ${i.quantity < 0 ? 'text-rose-700' : 'text-slate-900'}`} data-testid="item-count">{qty(i.quantity)}</span><span className="text-sm text-slate-600">in stock{place(i) ? `, ${place(i)}` : ''}</span>{i.low_stock_alert && <Chip tone="red">Low, warn at {qty(i.reorder_level)}</Chip>}{!i.active && <Chip>Not sold any more</Chip>}</p>}
            {i.is_service && <Chip>Service, not kept in stock</Chip>}
            <dl className="grid grid-cols-3 gap-3 text-sm">
              <div><dt className="text-xs text-slate-500">Cost</dt><dd className="font-semibold tabular-nums">{i.unit_price > 0 ? money(i.unit_price) : '—'}</dd></div>
              <div><dt className="text-xs text-slate-500">Sells for</dt><dd className="font-semibold tabular-nums">{i.sell_price > 0 ? money(i.sell_price) : '—'}</dd></div>
              <div><dt className="text-xs text-slate-500">GST</dt><dd className="font-semibold tabular-nums">{i.gst_percentage == null ? '—' : `${i.gst_percentage}%`}</dd></div>
            </dl>
            {(i.specs?.is_dcr != null || i.specs?.warranty_years > 0) && <p className="text-sm text-slate-600">{[i.specs.is_dcr != null && i.specs.is_dcr !== '' && ([true, 'true', 'yes', 1].includes(i.specs.is_dcr) ? 'DCR panel' : 'NDCR panel'), i.specs.warranty_years > 0 && `${i.specs.warranty_years} years warranty`, i.specs.power_warranty_years > 0 && `${i.specs.power_warranty_years} years on its output`].filter(Boolean).join(', ')}. <Link to={`/dashboard/serials?q=${encodeURIComponent(i.name)}`} className="text-emerald-700 hover:underline">Serial numbers</Link></p>}
            {gapText(i) && <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">{gapText(i)}. Quotations can’t price it properly until that is put right.</p>}
            {i.last_purchase_price > 0 && <p className="text-xs text-slate-500">Last bought at {money(i.last_purchase_price)}{i.last_purchase_at ? ` on ${fmtDate(i.last_purchase_at)}` : ''}{i.hsn_code ? `. HSN ${i.hsn_code}` : ''}.</p>}
            <div className="flex flex-wrap gap-2">
              {can('module_inventory', 'edit') && <Button className="h-10" onClick={() => onEdit(i)} data-testid={`edit-item-${i.id}`}><Pencil className="mr-1.5 h-4 w-4" />Change or correct the count</Button>}
              {can('module_inventory', 'delete') && <Button variant="ghost" className="h-10 text-rose-700" onClick={remove} data-testid={`delete-item-${i.id}`}><Trash2 className="mr-1.5 h-4 w-4" />Delete</Button>}
            </div>
            <div><p className="mb-1 text-sm font-semibold">What changed the count</p>
              {!i.transactions.length ? <p className="text-sm text-slate-500">Nothing yet.</p> : <ul className="divide-y divide-slate-100 text-sm" data-testid="item-history">{i.transactions.map((t) => { const to = LINKS[t.ref_type]?.(t.ref_id); return (
                <li key={t.id} className="flex items-start gap-3 py-2"><div className="min-w-0 flex-1"><p className="text-slate-900">{to && t.ref_id ? <Link to={to} className="hover:underline">{t.label}</Link> : t.label}</p><p className="text-xs text-slate-500">{[fmtDate(t.at, { day: 'numeric', month: 'short', year: '2-digit' }), t.user_name, t.notes].filter(Boolean).join(', ')}</p></div><span className="shrink-0 text-right tabular-nums"><span className={`block font-medium ${t.quantity < 0 ? 'text-slate-700' : 'text-emerald-700'}`}>{t.quantity > 0 ? '+' : t.quantity < 0 ? '−' : ''}{qty(Math.abs(t.quantity))}</span><span className="text-xs text-slate-500">{qty(t.left)} left</span></span></li>); })}</ul>}
            </div>
          </div>
        </>}
      </SheetContent>
    </Sheet>
  );
}
