/* Bring a stock list in from Excel: pick the file, see what will happen, then bring it in. An item with the same code is updated. */
import { useEffect, useState } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { inventoryAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Chip, Field, errText, inputCls } from '../kit/PageBits';
import { money } from '../accounts/bits';
import { qty } from './ItemPicker';

export const saveBlob = (blob, name) => { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = name; document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 500); };
const NAMES = { name: 'Name', sku_code: 'Code', category: 'Category', quantity: 'Quantity', unit_price: 'Cost' };
const DOES = { will_create: ['New', 'green'], will_update: ['Changed', 'blue'], will_skip: ['Skipped', 'red'] };
const csv = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;

export default function ImportDialog({ open, onClose, onDone }) {
  const [file, setFile] = useState(null);
  const [see, setSee] = useState(null);
  const [map, setMap] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setFile(null); setSee(null); setMap({}); } }, [open]);
  const look = async (f, columns) => {
    setBusy(true); setSee(null);
    try { const r = await inventoryAPI.previewImport(f, columns); setSee(r.data); if (r.data.status === 'needs_mapping') setMap({ ...(r.data.column_mapping || {}), ...(columns || {}) }); } catch (e) { toast.error(errText(e, 'Could not read this file. Save it as .xlsx or .csv and try again.')); } finally { setBusy(false); }
  };
  const go = async () => {
    setBusy(true);
    try { const r = await inventoryAPI.importItems(file, { columnMap: Object.keys(map).length ? map : undefined }); toast.success(r.data.message); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not bring the list in')); } finally { setBusy(false); }
  };
  const template = async () => { try { saveBlob((await inventoryAPI.downloadTemplate()).data, 'stock_list_template.xlsx'); } catch { toast.error('Could not download the template'); } };
  const skipped = () => saveBlob(new Blob([`row,column,problem,value\n${see.errors.map((e) => [e.row, e.column, e.error, e.value].map(csv).join(',')).join('\n')}`], { type: 'text/csv' }), 'skipped_rows.csv');
  const need = see?.status === 'needs_mapping', s = see?.summary;
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[92dvh] max-w-2xl flex-col gap-0 p-0" data-testid="import-inventory-dialog">
        <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="font-['Outfit']">Bring in a stock list</DialogTitle><DialogDescription className="text-xs">An Excel or CSV file. Items with a code we already have are updated; the others are added.</DialogDescription></DialogHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          <div className="flex flex-wrap items-center gap-3"><input type="file" accept=".xlsx,.csv" aria-label="Choose the file" onChange={(e) => { const f = e.target.files?.[0] || null; setFile(f); setMap({}); if (f) look(f); else setSee(null); }} className="min-w-0 flex-1 text-sm file:mr-3 file:h-10 file:rounded-md file:border file:border-slate-300 file:bg-white file:px-3 file:text-sm" data-testid="import-file-input" /><Button variant="outline" className="h-10" onClick={template} data-testid="download-template-btn"><Download className="mr-1.5 h-4 w-4" />Template</Button></div>
          {busy && <p className="flex items-center gap-2 text-sm text-slate-600"><Loader2 className="h-4 w-4 animate-spin" />Reading…</p>}
          {need && <div className="space-y-3"><p className="text-sm text-slate-700">Which column is which? Some weren’t recognised.</p><div className="grid grid-cols-2 gap-3">{Object.entries(NAMES).map(([k, l]) => <Field key={k} label={`${l} *`}><select value={map[k] || ''} onChange={(e) => setMap((m) => ({ ...m, [k]: e.target.value }))} className={inputCls} data-testid={`map-${k}`}><option value="">Choose…</option>{see.detected_columns.map((c) => <option key={c} value={c}>{c}</option>)}</select></Field>)}</div><Button variant="outline" className="h-10" disabled={busy || Object.keys(NAMES).some((k) => !map[k])} onClick={() => look(file, map)} data-testid="confirm-mapping-btn">Look again</Button></div>}
          {s && <>
            <p className="text-sm text-slate-800" data-testid="import-preview-summary"><b className="font-semibold">{s.will_create}</b> new, <b className="font-semibold">{s.will_update}</b> changed{s.will_skip > 0 && <>, <b className="font-semibold text-rose-700">{s.will_skip}</b> skipped</>}, from {see.total_rows} rows.</p>
            <ul className="divide-y divide-slate-100 text-sm">{see.preview_rows.map((r) => <li key={r.row ?? r.sku_code} className="flex items-center gap-3 py-2"><span className="min-w-0 flex-1"><span className="block truncate">{r.name || `Row ${r.row}`}</span><span className="text-xs text-slate-500">{r.reason || `${r.sku_code}, ${qty(r.quantity)} in stock, cost ${money(r.unit_price)}`}</span></span><Chip tone={DOES[r.status]?.[1]}>{DOES[r.status]?.[0]}</Chip></li>)}</ul>
            {see.errors.length > 0 && <Button variant="ghost" className="h-9 px-0 text-sm text-slate-600" onClick={skipped} data-testid="download-preview-errors-btn"><Download className="mr-1.5 h-4 w-4" />Download the skipped rows with the reason</Button>}
          </>}
        </div>
        <DialogFooter className="flex-row justify-end gap-2 border-t border-slate-100 px-5 py-3"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy || !s || s.will_create + s.will_update === 0} onClick={go} data-testid="confirm-import-btn">{s ? `Bring in ${s.will_create + s.will_update}` : 'Bring in'}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
