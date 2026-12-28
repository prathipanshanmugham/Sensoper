/* Changing many prices at once, the latest changes, and the PDF for a customer. */
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { pricelistAPI } from '../../utils/api';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '../ui/dialog';
import { Field, Loading, addDaysISO, box, errText, inputCls, todayISO } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { Choice, Group, num } from '../accounts/bits';
import { Change } from './PriceDialog';

const WHAT = [['set_margin', 'Set the margin'], ['adjust_margin_pts', 'Margin up or down'], ['adjust_price_pct', 'Cost up or down'], ['set_gst', 'Set the GST']];
const HINT = { set_margin: 'All of them get this margin.', adjust_margin_pts: '5 turns a margin of 15% into 20%, -5 into 10%.', adjust_price_pct: 'For a new supplier price: 3 makes the cost 3% higher, -3 lower. The margins stay.', set_gst: 'All of them get this GST rate.' };

export function BulkDialog({ open, ids, onClose, onDone }) {
  const [what, setWhat] = useState('set_margin');
  const [v, setV] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setWhat('set_margin'); setV(''); } }, [open]);
  const save = async () => {
    if (v === '' || Number.isNaN(Number(v))) { toast.error('Enter the %'); return; }
    setBusy(true);
    try { const r = (await pricelistAPI.bulk({ item_ids: ids, action: what, value: Number(v) })).data; toast.success(`${r.updated} changed${r.skipped ? `. ${r.skipped} have no margin yet, so they stay as they are` : ''}`); onDone(); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not change them')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={open} onClose={onClose} title={`Change ${ids.length} ${ids.length === 1 ? 'item' : 'items'}`} save="Change them" busy={busy} onSave={save} testid="bulk">
      <Group label="What changes?"><Choice options={WHAT} value={what} onChange={setWhat} testid="bulk-action" label="What changes?" /></Group>
      <Field label="%" hint={HINT[what]}><input type="number" step="any" value={v} onChange={(e) => setV(e.target.value)} className={inputCls} data-testid="bulk-value-input" /></Field>
    </FormDialog>
  );
}

export function HistoryDialog({ open, onClose }) {
  const [rows, setRows] = useState(null);
  useEffect(() => { if (open) { setRows(null); pricelistAPI.recentHistory(80).then((r) => setRows(r.data || [])).catch(() => setRows([])); } }, [open]);
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}><DialogContent className="flex max-h-[88dvh] max-w-md flex-col gap-0 p-0" data-testid="price-history-dialog">
      <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="font-['Outfit']">Latest price changes</DialogTitle><DialogDescription className="sr-only">Who changed which price</DialogDescription></DialogHeader>
      <div className="min-h-0 flex-1 overflow-y-auto px-5">{!rows ? <Loading /> : rows.length === 0 ? <p className="py-6 text-sm text-slate-500">No price was changed yet.</p> : <ul className="divide-y divide-slate-100">{rows.map((h) => <li key={h.id} className="py-3"><p className="text-sm font-medium text-slate-900">{h.item_name || 'Item'}</p><Change h={h} /></li>)}</ul>}</div>
    </DialogContent></Dialog>
  );
}

export function PdfDialog({ open, categories, short, onClose, onMake }) {
  const [o, setO] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setO({ preparedFor: '', validUntil: addDaysISO(todayISO(), 30), showGst: true, showCost: false, categories: categories.map((c) => c.slug), notes: 'Prices may change with the supplier’s price. Transport and installation are extra unless stated.' }); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!open || !o) return null;
  const set = (k) => (e) => { const v = e.target.type === 'checkbox' ? e.target.checked : e.target.value; setO((x) => ({ ...x, [k]: v })); };
  const save = async () => { if (!o.categories.length) { toast.error('Choose a category'); return; } if (o.validUntil && !(num(o.validUntil.slice(0, 4)) > 2000)) { toast.error('Check the date'); return; } setBusy(true); try { if (await onMake(o)) onClose(); } finally { setBusy(false); } };
  return (
    <FormDialog open onClose={onClose} title="Price list as a PDF" save="Download" busy={busy} onSave={save} testid="pdf-options">
      <div className="grid grid-cols-2 gap-3"><Field label="For whom?"><input value={o.preparedFor} onChange={set('preparedFor')} placeholder="Customer or dealer" className={inputCls} data-testid="pdf-prepared-for" /></Field><Field label="Valid until"><input type="date" min={todayISO()} value={o.validUntil} onChange={set('validUntil')} className={inputCls} data-testid="pdf-valid-until" /></Field></div>
      <Group label="Categories"><div className="flex flex-wrap gap-2">{categories.map((c) => { const on = o.categories.includes(c.slug); return <button key={c.slug} type="button" aria-pressed={on} onClick={() => setO((x) => ({ ...x, categories: on ? x.categories.filter((s) => s !== c.slug) : [...x.categories, c.slug] }))} className={`min-h-[40px] rounded-lg border px-3 text-sm ${on ? 'border-emerald-600 bg-emerald-50 font-medium text-emerald-900' : 'border-slate-300 bg-white text-slate-700'}`} data-testid={`pdf-cat-${c.slug}`}>{c.slug === 'uncategorised' ? 'No category' : c.name}</button>; })}</div></Group>
      <label className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={o.showGst} onChange={set('showGst')} data-testid="pdf-show-gst" />Show the GST and the price with GST</label>
      <label className="flex min-h-[44px] items-start gap-3 text-sm text-slate-900"><input type="checkbox" className="mt-0.5 h-5 w-5 accent-emerald-600" checked={o.showCost} onChange={set('showCost')} data-testid="pdf-show-cost" /><span>Show our cost and margin<span className="block text-xs text-slate-500">Only for the office. Don’t send that one to a customer.</span></span></label>
      {short > 0 && !o.showCost && <p className="text-sm text-amber-900">{short} {short === 1 ? 'item without a full price is' : 'items without a full price are'} left out.</p>}
      <Field label="Line at the bottom"><textarea rows={2} value={o.notes} onChange={set('notes')} className={box('h-auto py-2')} /></Field>
    </FormDialog>
  );
}
