/* Find a stock item by name or code, with what is in stock and its price. Used wherever an item is added: sales, deliveries,
 * purchases and returns. `price` says which price to show: 'sell' (default), 'cost' or null. */
import { useMemo, useRef, useState } from 'react';
import { Plus, Search } from 'lucide-react';
import { box } from '../kit/PageBits';
import { money } from '../accounts/bits';

export const qty = (v) => (Number(v) || 0).toLocaleString('en-IN', { maximumFractionDigits: 3 });

export default function ItemPicker({ items, onPick, onType, price = 'sell', placeholder = 'Add an item: name or code', testid = 'item-picker', hideEmpty = false, exclude = [] }) {
  const [q, setQ] = useState('');
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(0);
  const root = useRef(null);
  const found = useMemo(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return (items || []).filter((i) => i.active !== false && !exclude.includes(i.id) && (!hideEmpty || i.quantity > 0 || i.is_service)
      && words.every((w) => `${i.name} ${i.sku_code || ''} ${String(i.category || '').replace(/_/g, ' ')}`.toLowerCase().includes(w)))
      .sort((a, b) => (b.quantity > 0) - (a.quantity > 0) || String(a.name).localeCompare(b.name)).slice(0, 30);
  }, [items, q, hideEmpty, exclude]);
  const typed = q.trim();
  const free = onType && typed.length > 1;
  const pick = (i) => { onPick(i); setQ(''); setAt(0); setOpen(false); };
  const type = () => { onType(typed); setQ(''); setAt(0); setOpen(false); };
  const key = (e) => {
    const last = found.length - 1 + (free ? 1 : 0);
    if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setAt((n) => Math.min(n + 1, last)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setAt((n) => Math.max(n - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (found[at]) pick(found[at]); else if (free) type(); }
    else if (e.key === 'Escape' && open) { e.stopPropagation(); setOpen(false); }
  };
  return (
    <div ref={root} className="relative" onBlur={(e) => { if (!root.current?.contains(e.relatedTarget)) setOpen(false); }}>
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
      <input value={q} onChange={(e) => { setQ(e.target.value); setAt(0); setOpen(true); }} onFocus={() => setOpen(true)} onKeyDown={key} placeholder={placeholder} role="combobox" aria-expanded={open} aria-label={placeholder}
        className={box('pl-9')} data-testid={testid} autoComplete="off" />
      {open && (
        <ul role="listbox" className="absolute z-30 mt-1 max-h-72 w-full overflow-y-auto rounded-lg border border-slate-200 bg-white py-1 shadow-lg">
          {found.map((i, n) => (
            <li key={i.id} role="option" aria-selected={n === at}>
              <button type="button" tabIndex={-1} onMouseDown={(e) => e.preventDefault()} onClick={() => pick(i)} onMouseEnter={() => setAt(n)} className={`flex w-full items-center gap-3 px-3 py-2 text-left ${n === at ? 'bg-emerald-50' : ''}`} data-testid={`${testid}-${i.id}`}>
                <span className="min-w-0 flex-1"><span className="line-clamp-2 text-sm text-slate-900">{i.name}</span><span className="text-xs text-slate-500">{i.is_service ? 'Service' : `${qty(i.quantity)} in stock`}{i.sku_code ? `, ${i.sku_code}` : ''}</span></span>
                {price && <span className="shrink-0 text-sm tabular-nums text-slate-700">{(price === 'cost' ? i.unit_price : i.sell_price) > 0 ? money(price === 'cost' ? i.unit_price : i.sell_price) : 'No price'}</span>}
              </button>
            </li>
          ))}
          {free && <li><button type="button" tabIndex={-1} onMouseDown={(e) => e.preventDefault()} onClick={type} className={`flex w-full items-center gap-2 px-3 py-2 text-left text-sm text-emerald-800 ${at === found.length ? 'bg-emerald-50' : ''}`} data-testid={`${testid}-free`}><Plus className="h-4 w-4 shrink-0" />Add “{typed}” (not in stock)</button></li>}
          {!found.length && !free && <li className="px-3 py-3 text-sm text-slate-500">{typed ? 'Nothing found' : 'No items in stock yet'}</li>}
        </ul>
      )}
    </div>
  );
}
