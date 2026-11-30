/* Cash in hand, worked out by itself: last cash count − cash paid out + cash received since.
 * Shown on Accounts and Expenses; "Count cash" records a fresh count, which restarts the sum. */
import { useCallback, useEffect, useState } from 'react';
import { Wallet, ChevronDown, ChevronUp, ArrowDownLeft, ArrowUpRight, Loader2 } from 'lucide-react';
import { accountsAPI } from '../utils/api';

export const inr = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const day = (d) => (d ? new Date(`${d}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) : '');

export default function CashInHandCard({ refreshKey = 0, onCount, compact = false }) {
  const [book, setBook] = useState(null);
  const [open, setOpen] = useState(false);
  const load = useCallback(async () => {
    try { const r = await accountsAPI.cashBook(); setBook(r.data); } catch { setBook((b) => b || { amount: 0, lines: [] }); }
  }, []);
  useEffect(() => { load(); }, [load, refreshKey]);

  if (!book) return <div className="flex h-[120px] items-center justify-center rounded-xl border border-emerald-200 bg-emerald-50/40"><Loader2 className="h-5 w-5 animate-spin text-emerald-600" /></div>;
  const lines = [...(book.lines || [])].reverse();
  const negative = book.amount < 0;
  return (
    <section className="rounded-xl border border-emerald-200 bg-emerald-50/40 p-4" data-testid="cash-in-hand">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-1.5 text-xs font-medium text-emerald-800"><Wallet className="h-4 w-4" />Cash in hand</p>
          <p className={`mt-1 font-['Outfit'] text-3xl font-semibold tabular-nums ${negative ? 'text-rose-700' : 'text-slate-900'}`} data-testid="cash-in-hand-amount">{inr(book.amount)}</p>
          <p className="mt-1 text-xs text-slate-600">
            {book.counted == null
              ? 'No cash count yet — count the cash once so this starts from the right amount.'
              : <>Counted {inr(book.counted)} on {day(book.counted_on)}{book.counted_by ? ` by ${book.counted_by}` : ''}</>}
            {(book.cash_out > 0 || book.cash_in > 0) && <> · <span className="text-rose-700">− {inr(book.cash_out)} paid out</span> · <span className="text-emerald-700">+ {inr(book.cash_in)} received</span></>}
          </p>
          {negative && <p className="mt-1 text-xs text-rose-700">More cash went out than was counted and received — count the cash again to correct it.</p>}
        </div>
        {onCount && (
          <button type="button" onClick={() => onCount(book.amount)} className="h-9 rounded-md border border-emerald-300 bg-white px-3 text-sm font-medium text-emerald-800 hover:bg-emerald-50" data-testid="cash-count-btn">
            Count cash
          </button>
        )}
      </div>
      {!compact && lines.length > 0 && (
        <>
          <button type="button" onClick={() => setOpen((o) => !o)} className="mt-3 flex items-center gap-1 text-xs font-medium text-emerald-800 hover:underline" data-testid="cash-book-toggle">
            {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}{open ? 'Hide' : 'Show'} the {lines.length} cash movement{lines.length === 1 ? '' : 's'} since the count
          </button>
          {open && (
            <ul className="mt-2 max-h-72 divide-y divide-emerald-100 overflow-y-auto rounded-lg border border-emerald-100 bg-white text-sm" data-testid="cash-book">
              {lines.map((l, i) => (
                <li key={`${l.ref}-${i}`} className="flex items-center gap-3 px-3 py-2">
                  {l.dir === 'in' ? <ArrowDownLeft className="h-4 w-4 shrink-0 text-emerald-600" /> : <ArrowUpRight className="h-4 w-4 shrink-0 text-rose-600" />}
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-slate-800">{l.what}</p>
                    <p className="text-[11px] text-slate-500">{day(l.date)} · {l.kind}{l.by ? ` · ${l.by}` : ''}</p>
                  </div>
                  <div className="text-right tabular-nums">
                    <p className={l.dir === 'in' ? 'font-medium text-emerald-700' : 'font-medium text-rose-700'}>{l.dir === 'in' ? '+' : '−'} {inr(l.amount)}</p>
                    <p className="text-[11px] text-slate-500">{inr(l.balance)}</p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
