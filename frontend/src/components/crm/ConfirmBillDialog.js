/* Confirm a store-sale quotation: what the customer paid now (or nothing — it goes on credit), and it becomes a Direct sale
 * straight away (GST invoice, stock out). "Just mark confirmed" confirms without billing. */
import { useState } from 'react';
import { Loader2, Receipt } from 'lucide-react';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from '../ui/dialog';
import { Button } from '../ui/button';
import { inputCls, inr, errText } from '../kit/PageBits';

const MODES = [['cash', 'Cash'], ['upi', 'UPI'], ['card', 'Card'], ['bank', 'Bank'], ['cheque', 'Cheque']];

export default function ConfirmBillDialog({ quote, total, onClose, onConfirm }) {
  const [paid, setPaid] = useState(String(Math.round(total || 0)));
  const [mode, setMode] = useState('cash');
  const [delivery, setDelivery] = useState('carried');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const amount = Number(paid) || 0;
  const credit = Math.max(0, Math.round((total - amount) * 100) / 100);

  const go = async (bill) => {
    setBusy(bill ? 'bill' : 'mark'); setError('');
    try {
      await onConfirm(bill ? { bill: true, payments: amount > 0 ? [{ mode, amount }] : [], delivery_mode: delivery } : { bill: false });
      onClose();
    } catch (e) { setError(errText(e, 'Couldn’t confirm it')); } finally { setBusy(''); }
  };

  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-lg" data-testid="confirm-bill-dialog">
        <DialogHeader>
          <DialogTitle>Confirm and bill {quote.display_number}</DialogTitle>
          <DialogDescription>This is a store sale, so confirming it makes the GST invoice in Direct sales and takes the items out of stock.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="flex items-baseline justify-between rounded-lg bg-slate-50 px-3 py-2.5">
            <span className="text-sm text-slate-600">{quote.customer?.name}</span>
            <span className="font-['Outfit'] text-xl font-semibold tabular-nums text-slate-900">{inr(total)}</span>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700" htmlFor="cb-paid">Paid now</label>
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-40 shrink-0">
                <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-slate-500">₹</span>
                <input id="cb-paid" type="number" inputMode="decimal" min="0" className={`${inputCls} pl-7`} value={paid} onChange={(e) => setPaid(e.target.value)} data-testid="cb-paid" />
              </div>
              <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Paid by">
                {MODES.map(([v, l]) => (
                  <button key={v} type="button" role="radio" aria-checked={mode === v} onClick={() => setMode(v)} data-testid={`cb-mode-${v}`}
                    className={`h-9 rounded-md border px-2.5 text-sm ${mode === v ? 'border-emerald-500 bg-emerald-50 font-medium text-emerald-900' : 'border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{l}</button>
                ))}
              </div>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              {amount <= 0 ? 'Nothing paid yet — the full amount goes on credit.' : credit > 0 ? `${inr(credit)} goes on credit; collect it from Accounts → Credits.` : 'Fully paid.'}
              {amount > 0 && mode === 'cash' ? ' Cash in hand goes up by this amount.' : ''}
            </p>
          </div>
          <div>
            <p className="mb-1 text-xs font-medium text-slate-700">How it leaves the store</p>
            <div className="flex gap-1" role="radiogroup" aria-label="Delivery">
              {[['carried', 'Customer takes it'], ['delivered', 'We deliver']].map(([v, l]) => (
                <button key={v} type="button" role="radio" aria-checked={delivery === v} onClick={() => setDelivery(v)}
                  className={`h-9 rounded-md border px-3 text-sm ${delivery === v ? 'border-emerald-500 bg-emerald-50 font-medium text-emerald-900' : 'border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{l}</button>
              ))}
            </div>
          </div>
          {error && <p className="rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-800" data-testid="cb-error">{error}</p>}
        </div>
        <DialogFooter className="gap-2 sm:justify-between">
          <Button variant="ghost" onClick={() => go(false)} disabled={!!busy} data-testid="cb-just-confirm">{busy === 'mark' && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Just mark confirmed</Button>
          <Button onClick={() => go(true)} disabled={!!busy || amount < 0 || amount > total + 1} className="gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700" data-testid="cb-bill">
            {busy === 'bill' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Receipt className="h-4 w-4" />}Confirm &amp; bill
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
