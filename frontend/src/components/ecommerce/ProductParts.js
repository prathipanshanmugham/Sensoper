/* What is listed where, at which price, and what is left of a sale. */
import { useEffect, useState } from 'react';
import { Package, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { ecommerceAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '../ui/dialog';
import { Card, Chip, Empty, Field, box, errText, inputCls } from '../kit/PageBits';
import { FormSheet } from '../kit/FormDialog';
import { confirmAction } from '../kit/confirm';
import { AmountInput, money, num } from '../accounts/bits';
import ItemPicker, { qty } from '../stock/ItemPicker';

const STATUS = [['draft', 'Not live yet'], ['live', 'Live'], ['paused', 'Paused'], ['out_of_stock', 'Out of stock'], ['delisted', 'Taken off']];
const TONE = { live: 'green', paused: 'amber', out_of_stock: 'red', draft: 'slate', delisted: 'slate' };
export const statusName = (s) => (STATUS.find(([k]) => k === s) || [s, s])[1];

export function ProductForm({ open, row, platforms, items, onClose, onDone }) {
  const [item, setItem] = useState(null);
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setItem(row ? { id: row.inventory_item_id, name: row.item_name, unit_price: row.cost_price, gst_percentage: row.gst_percentage, sell_price: row.sell_price, quantity: row.stock_available } : null);
    setF(Object.fromEntries(platforms.map((p) => { const l = row?.listings?.[p.id]; return [p.id, { price: l?.listed_price != null ? String(l.listed_price) : '', fee: l?.platform_commission_pct != null ? String(l.platform_commission_pct) : '', sku: l?.platform_sku || '', status: l?.status || 'draft' }]; })));
  }, [open, row, platforms]);
  if (!open) return null;
  const set = (id, k, v) => setF((x) => ({ ...x, [id]: { ...x[id], [k]: v } }));
  const keep = (p) => { const c = f[p.id] || {}, price = num(c.price), fee = c.fee === '' ? p.commission_pct || 0 : num(c.fee); return item && item.unit_price > 0 && item.gst_percentage != null && price > 0 ? price / (1 + item.gst_percentage / 100) - (price * fee) / 100 - item.unit_price : null; };
  const save = async () => {
    if (!item) { toast.error('Choose the item'); return; }
    const used = platforms.filter((p) => f[p.id]?.price !== '');
    if (!used.length) { toast.error('Enter a price on at least one platform'); return; }
    const noFee = used.find((p) => f[p.id].status === 'live' && f[p.id].fee === ''); if (noFee) { toast.error(`${noFee.name}: enter its fee before it goes live`); return; }
    setBusy(true);
    try { for (const p of used) { const c = f[p.id]; await ecommerceAPI.products.upsertListing(item.id, p.id, { listed_price: num(c.price), platform_commission_pct: c.fee === '' ? null : num(c.fee), status: c.status, platform_sku: c.sku.trim() || null }); } toast.success('Saved'); onDone(); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const off = async () => { if (!await confirmAction({ title: `Take ${item.name} off every platform?`, message: 'Its prices are kept here. Take it down on the platforms too.', confirmLabel: 'Take it off', tone: 'danger' })) return; try { await ecommerceAPI.products.delist(item.id); toast.success('Taken off'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not take it off')); } };
  return (
    <FormSheet open onClose={onClose} title={row ? row.item_name : 'List an item'} busy={busy} onSave={save} testid="product">
      {!row && (item ? <div className="flex items-center justify-between gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm"><span className="min-w-0 truncate font-medium text-slate-900">{item.name}</span><button type="button" className="min-h-[44px] font-medium text-emerald-700 underline" onClick={() => setItem(null)}>Change</button></div> : <ItemPicker items={items} onPick={setItem} placeholder="Which item? Name or code" testid="product-item-picker" />)}
      {item && <p className="text-sm text-slate-600">{qty(item.quantity)} in stock. Costs {item.unit_price > 0 ? money(item.unit_price) : 'not entered'}; in the shop {item.sell_price > 0 ? `${money(Math.round(item.sell_price * (1 + (item.gst_percentage || 0) / 100) * 100) / 100)} with GST` : 'no price yet'}.</p>}
      {platforms.map((p) => { const c = f[p.id] || {}, left = keep(p); return <fieldset key={p.id} className="space-y-3 rounded-lg border border-slate-200 p-3" data-testid={`product-platform-${p.id}`}><legend className="px-1 text-sm font-semibold text-slate-900">{p.name}</legend>
        <div className="grid grid-cols-2 gap-3"><Field label="Price there, with GST"><AmountInput value={c.price} onChange={(v) => set(p.id, 'price', v)} testid={`listing-price-${p.id}`} /></Field><Field label="Their fee, %"><input type="number" min="0" max="100" step="any" value={c.fee} onChange={(e) => set(p.id, 'fee', e.target.value)} placeholder={p.commission_pct ? `usually ${p.commission_pct}` : ''} className={inputCls} data-testid={`listing-fee-${p.id}`} /></Field><Field label="Code there"><input value={c.sku} onChange={(e) => set(p.id, 'sku', e.target.value)} placeholder="Same as ours" className={inputCls} /></Field><Field label="Now"><select value={c.status} onChange={(e) => set(p.id, 'status', e.target.value)} className={inputCls} data-testid={`listing-status-${p.id}`}>{STATUS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field></div>
        {left != null && <p className={`text-sm ${left < 0 ? 'text-rose-700' : 'text-slate-700'}`}>{left < 0 ? `You lose ${money(Math.round(-left))} on each.` : `You keep ${money(Math.round(left))} on each`}{left < 0 ? '' : ', after GST, their fee and the cost.'}</p>}</fieldset>; })}
      {row && <button type="button" className="min-h-[44px] text-sm font-medium text-rose-700 underline" onClick={off} data-testid="product-delist">Take it off every platform</button>}
    </FormSheet>
  );
}

export function ProductList({ rows, platforms, onOpen, add }) {
  if (!rows.length) return <Empty icon={Package} title="Nothing listed yet" text={platforms.length ? 'List an item with its price on each platform, and you see what is left after the fee.' : 'Add a platform first: Amazon, Flipkart, Meesho or your own shop.'}>{add}</Empty>;
  return <Card className="!p-0"><ul className="divide-y divide-slate-100" data-testid="products-table">{rows.map((r) => <li key={r.inventory_item_id}><button type="button" onClick={() => onOpen(r)} className="w-full px-4 py-3 text-left hover:bg-slate-50" data-testid={`product-row-${r.inventory_item_id}`}>
    <span className="flex items-start justify-between gap-3"><span className="min-w-0 text-sm font-medium text-slate-900">{r.item_name}<span className="block text-xs font-normal text-slate-500">{qty(r.stock_available)} in stock</span></span>{r.stock_available <= 0 && Object.values(r.listings).some((l) => l.status === 'live') && <Chip tone="red">Live but no stock</Chip>}</span>
    <span className="mt-2 flex flex-wrap gap-x-5 gap-y-1.5">{platforms.filter((p) => r.listings[p.id]).map((p) => { const l = r.listings[p.id]; return <span key={p.id} className="text-xs text-slate-600">{p.name} <b className="font-semibold tabular-nums text-slate-900">{money(l.listed_price)}</b> <Chip tone={TONE[l.status]}>{statusName(l.status)}</Chip>{l.keep != null && l.keep < 0 && <span className="ml-1 text-rose-700">at a loss</span>}</span>; })}</span></button></li>)}</ul></Card>;
}

const NEW = { name: '', commission_pct: '', seller_id: '', store_url: '' };
export function Platforms({ open, platforms, canDelete, onClose, onChanged }) {
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setF(platforms.length ? null : NEW); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k) => (e) => { const v = e.target.value; setF((x) => ({ ...x, [k]: v })); };
  const save = async () => { if (!f.name.trim()) { toast.error('Enter its name'); return; } setBusy(true); try { const body = { name: f.name.trim(), commission_pct: num(f.commission_pct) || 0, seller_id: f.seller_id.trim(), store_url: f.store_url.trim() }; await (f.id ? ecommerceAPI.platforms.update(f.id, body) : ecommerceAPI.platforms.create(body)); toast.success('Saved'); setF(null); onChanged(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  const remove = async () => { if (!await confirmAction({ title: `Remove ${f.name}?`, message: 'Its orders stay in the reports.', confirmLabel: 'Remove', tone: 'danger' })) return; try { await ecommerceAPI.platforms.remove(f.id); setF(null); onChanged(); } catch (e) { toast.error(errText(e, 'Could not remove it')); } };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}><DialogContent className="flex max-h-[90dvh] max-w-md flex-col gap-0 p-0" data-testid="platforms-dialog">
      <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="font-['Outfit']">{f ? (f.id ? `Change ${f.name}` : 'New platform') : 'Platforms'}</DialogTitle><DialogDescription className="text-xs">Where you sell online, and what they charge.</DialogDescription></DialogHeader>
      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{f ? <div className="space-y-4">
        <div className="grid grid-cols-2 gap-3"><Field label="Name *"><input value={f.name} onChange={set('name')} placeholder="Amazon" className={inputCls} data-testid="platform-name" /></Field><Field label="Their usual fee, %"><input type="number" min="0" max="100" step="any" value={f.commission_pct} onChange={set('commission_pct')} className={inputCls} data-testid="platform-fee" /></Field></div>
        <Field label="Our seller number"><input value={f.seller_id || ''} onChange={set('seller_id')} className={inputCls} /></Field><Field label="Link to our shop there"><input type="url" value={f.store_url || ''} onChange={set('store_url')} className={box()} /></Field>
        <div className="flex justify-end gap-2">{f.id && canDelete && <Button variant="ghost" className="mr-auto h-11 text-rose-700" onClick={remove}>Remove</Button>}<Button variant="outline" className="h-11" onClick={() => (platforms.length ? setF(null) : onClose())}>Cancel</Button><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={save} data-testid="platform-save">Save</Button></div></div>
        : <><ul className="divide-y divide-slate-100">{platforms.map((p) => <li key={p.id}><button type="button" onClick={() => setF({ ...NEW, ...p, commission_pct: String(p.commission_pct ?? '') })} className="flex min-h-[52px] w-full items-center justify-between gap-3 text-left text-sm"><span className="font-medium text-slate-900">{p.name}</span><span className="text-slate-500">{p.commission_pct || 0}% fee</span></button></li>)}</ul><Button variant="outline" className="mt-3 h-11 w-full" onClick={() => setF(NEW)} data-testid="platform-add"><Plus className="mr-1.5 h-4 w-4" />Add a platform</Button></>}</div>
    </DialogContent></Dialog>
  );
}
