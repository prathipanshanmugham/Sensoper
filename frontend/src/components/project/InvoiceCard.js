/* The project's GST tax invoice: made once (it takes the next number), printed any time, cancelled with a reason when it is wrong. */
import { useCallback, useEffect, useState } from 'react';
import { FileDown, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { invoicingAPI } from '../../utils/api';
import { generateGstInvoicePDF } from '../../utils/gstInvoicePDF';
import { Button } from '../ui/button';
import { Card, errText, fmtDate } from '../kit/PageBits';
import { askReason, confirmAction } from '../kit/confirm';
import { money } from '../accounts/bits';

const PREF = 'sensoper_invoice_format_pref';

export default function InvoiceCard({ project, companyProfile, terms, onChanged }) {
  const [inv, setInv] = useState(undefined);        // undefined = loading, null = none yet
  const [busy, setBusy] = useState(false);
  const [format, setFormat] = useState(() => { try { return localStorage.getItem(PREF) || 'list'; } catch { return 'list'; } });
  const { id, invoice_number: made } = project;
  const load = useCallback(() => (made ? invoicingAPI.getInvoice(id).then((r) => setInv(r.data)).catch(() => setInv(null)) : setInv(null)), [id, made]);
  useEffect(() => { load(); }, [load]);
  const run = async (fn) => { setBusy(true); try { await fn(); } catch (e) { toast.error(errText(e, 'That didn’t work')); } finally { setBusy(false); } };
  const make = async () => {
    if (!(await confirmAction({ title: `Make the GST invoice for ${money(project.price)}?`, message: 'It takes the next invoice number, and the price can’t change while the invoice stands.', confirmLabel: 'Make the invoice' }))) return;
    run(async () => { const r = await invoicingAPI.generateInvoice(project.id); setInv(r.data); toast.success(`Invoice ${r.data.invoice_number} made`); onChanged(); });
  };
  const cancel = async () => {
    const reason = await askReason({ title: `Cancel invoice ${inv.invoice_number}?`, message: 'It stays on record as cancelled and its number is never used again. You can then make a corrected one.', confirmLabel: 'Cancel the invoice', cancelLabel: 'Keep it' });
    if (reason) run(async () => { toast.success((await invoicingAPI.cancelInvoice(project.id, reason)).data.message); setInv(null); onChanged(); });
  };
  const print = () => run(() => generateGstInvoicePDF(inv, companyProfile, format, terms));
  const pick = (f) => { setFormat(f); try { localStorage.setItem(PREF, f); } catch { /* optional */ } };
  if (inv === undefined) return null;
  const old = inv?.cancelled_invoices || [];
  return (
    <Card title="GST invoice" testid="invoice-card">
      {!inv ? <>
        <p className="text-sm text-slate-600">Not made yet. {(project.price_problems || []).length ? 'Complete the price and the GST rates first.' : 'Make it when you bill the customer.'}</p>
        <Button className="mt-3 h-10" disabled={busy || (project.price_problems || []).length > 0} onClick={make} data-testid="generate-invoice-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Make the GST invoice</Button>
      </> : <>
        <p className="text-sm text-slate-700"><span className="font-semibold text-slate-900">{inv.invoice_number}</span>, {fmtDate(inv.invoice_date)}, <span data-testid="invoice-grand-total">{money(inv.grand_total)}</span>{inv.customer?.gstin ? `, GSTIN ${inv.customer.gstin}` : ''}</p>
        {inv.subsidy_note && <p className="mt-1 text-xs text-slate-500">{inv.subsidy_note}</p>}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="outline" className="h-10" disabled={busy} onClick={print} data-testid="download-invoice-pdf-btn">{busy ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <FileDown className="mr-1.5 h-4 w-4" />}Download PDF</Button>
          <select value={format} onChange={(e) => pick(e.target.value)} aria-label="How the lines are printed" className="h-10 rounded-md border border-slate-300 bg-white px-2 text-sm" data-testid="invoice-format"><option value="list">Every item</option><option value="combined">Grouped by GST rate</option></select>
          <Button variant="ghost" className="h-10 text-rose-700" disabled={busy} onClick={cancel} data-testid="cancel-invoice-btn">Cancel invoice</Button>
        </div>
      </>}
      {old.length > 0 && <ul className="mt-3 border-t border-slate-100 pt-2 text-xs text-slate-500">{old.map((o) => <li key={o.id}>{o.invoice_number} for {money(o.grand_total)} cancelled on {fmtDate(o.cancelled_at)}: {o.cancel_reason}</li>)}</ul>}
    </Card>
  );
}
