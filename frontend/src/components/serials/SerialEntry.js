/* Entering serial numbers: typed, pasted from Excel, scanned with a reader or the phone's camera, filled in as a run, or picked from
 * the ones in the store. What can't be right stays in the box with the reason; the rest is saved. */
import { useEffect, useMemo, useState } from 'react';
import { ScanLine } from 'lucide-react';
import { toast } from 'sonner';
import { inventoryAPI, serialsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Field, box, errText, inputCls } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { Choice, Group, num } from '../accounts/bits';
import ItemPicker, { qty } from '../stock/ItemPicker';
import Scanner, { canScan } from './Scanner';
import { KINDS, readNumbers, runFrom } from './bits';

/** `line` = the item they are for ({item_id, name, kind, qty, have}); left out, the item is chosen here. */
export default function SerialEntry({ open, place, refId, line = null, store = [], onClose, onSaved }) {
  const [text, setText] = useState('');
  const [items, setItems] = useState([]);
  const [item, setItem] = useState(null);
  const [name, setName] = useState('');
  const [kind, setKind] = useState('panel');
  const [dcr, setDcr] = useState('');
  const [scan, setScan] = useState(false);
  const [run, setRun] = useState(null);          // { first, count }
  const [find, setFind] = useState('');
  const [bad, setBad] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setText(''); setItem(null); setName(''); setKind('panel'); setDcr(''); setScan(false); setRun(null); setFind(''); setBad([]); if (!line) inventoryAPI.getItems().then((r) => setItems((r.data || []).filter((i) => !i.is_service))).catch(() => {}); } }, [open, line]);
  const list = useMemo(() => readNumbers(text), [text]);
  const picked = useMemo(() => new Set(list), [list]);
  const left = line && line.qty ? Math.max(line.qty - line.have, 0) : null;
  const free = useMemo(() => store.filter((s) => !find.trim() || s.toLowerCase().includes(find.trim().toLowerCase())), [store, find]);
  if (!open) return null;
  const what = line || (item ? { item_id: item.id, name: item.name, kind: null } : name.trim() ? { name: name.trim(), kind } : null);
  const panel = line ? line.kind === 'panel' : item ? /panel|module/i.test(item.category || '') : kind === 'panel';
  const says = line?.dcr ?? (item?.specs?.is_dcr ?? null);
  const add = (codes) => setText((t) => [t.trim(), ...codes].filter(Boolean).join('\n'));
  const flip = (s) => setText(picked.has(s) ? list.filter((x) => x !== s).join('\n') : [...list, s].join('\n'));
  const scanned = (code) => { const s = readNumbers(code)[0]; if (!s || picked.has(s)) return false; add([s]); return true; };
  const save = async () => {
    if (!what) { toast.error('Pick which item they are for'); return; }
    if (!list.length) { toast.error('Type, paste or scan the numbers'); return; }
    setBusy(true);
    try {
      const r = (await serialsAPI.enter({ serials: list, place, ref: refId, item_id: what.item_id || undefined, name: what.name, kind: what.kind || undefined, dcr: panel && dcr !== '' ? dcr === 'yes' : undefined })).data;
      if (r.saved + r.moved > 0 || r.same) onSaved();
      r.warnings.forEach((x) => toast.warning(x, { duration: 12000 }));
      if (r.problems.length) { setBad(r.problems); setText(r.problems.map((p) => p.serial).join('\n')); toast.error(`${r.message}. ${r.problems.length} need a look.`); } else { toast.success(r.message); onClose(); }
    } catch (e) { toast.error(errText(e, 'Could not save the numbers')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open onClose={onClose} title="Serial numbers" text={line ? `${line.name}${left != null ? `, ${qty(left)} still without one` : ''}` : 'Of panels, inverters or batteries'} save={list.length ? `Save ${list.length}` : 'Save'} busy={busy} onSave={save} testid="serial-entry">
      {!line && (item || name ? <p className="flex items-center justify-between gap-3 rounded-lg bg-slate-50 px-3 py-2.5 text-sm"><b className="min-w-0 font-medium">{item?.name || name}</b><button type="button" className="shrink-0 text-emerald-700" onClick={() => { setItem(null); setName(''); }}>Change</button></p>
        : <ItemPicker items={items} onPick={setItem} onType={setName} price={null} placeholder="Which item? Name or code" testid="serial-item" />)}
      {!line && !item && name && <Group label="What is it?"><Choice options={KINDS} value={kind} onChange={setKind} testid="serial-kind" label="What is it" /></Group>}
      {store.length > 0 && <div>
        <div className="flex items-end justify-between gap-2"><p className="text-xs font-medium text-slate-700">In the store ({store.length})</p>{left > 0 && <button type="button" className="text-xs text-emerald-700 hover:underline" onClick={() => setText(store.slice(0, left).join('\n'))} data-testid="serial-oldest">Take the {Math.min(left, store.length)} oldest</button>}</div>
        {store.length > 12 && <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Part of the number" className={box('mt-1 h-9')} aria-label="Find a number" />}
        <ul className={`mt-1 grid max-h-44 gap-x-2 overflow-y-auto rounded-lg border border-slate-200 p-1 text-sm ${store.some((s) => s.length > 11) ? 'grid-cols-1' : 'grid-cols-2'}`} data-testid="serial-store">{free.slice(0, 300).map((s) => <li key={s}><label className={`flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 ${picked.has(s) ? 'bg-emerald-50' : 'hover:bg-slate-50'}`}><input type="checkbox" checked={picked.has(s)} onChange={() => flip(s)} className="h-4 w-4 accent-emerald-600" /><span className="truncate tabular-nums">{s}</span></label></li>)}</ul>
      </div>}
      {scan && <Scanner onCode={scanned} onClose={() => setScan(false)} />}
      <Field label={store.length ? 'Or type, paste or scan them' : 'Numbers'} hint={list.length ? `${list.length} number${list.length === 1 ? '' : 's'}${left != null && list.length > left ? `, but only ${qty(left)} ${left === 1 ? 'is' : 'are'} without one` : ''}` : 'One below the other, or a column pasted from Excel. A barcode reader works too.'}>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} autoCapitalize="characters" spellCheck={false} className={box('h-auto min-h-[7rem] py-2 uppercase tabular-nums')} data-testid="serial-text" />
      </Field>
      {bad.length > 0 && <ul className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950" data-testid="serial-problems">{bad.map((p) => <li key={p.serial}><b className="font-medium">{p.serial}</b> {p.why}</li>)}</ul>}
      <div className="flex flex-wrap gap-x-4 gap-y-2">
        {canScan() && !scan && <Button type="button" variant="outline" className="h-10" onClick={() => setScan(true)} data-testid="serial-scan"><ScanLine className="mr-1.5 h-4 w-4" />Scan with the camera</Button>}
        {!run && <button type="button" className="text-sm text-slate-600 underline" onClick={() => setRun({ first: '', count: left ? String(left) : '' })} data-testid="serial-run">They run in order</button>}
      </div>
      {run && <div className="flex items-end gap-2"><Field label="First number" className="flex-1"><input value={run.first} onChange={(e) => setRun((x) => ({ ...x, first: e.target.value.toUpperCase() }))} className={inputCls} data-testid="serial-first" /></Field><Field label="How many"><input type="number" min="1" value={run.count} onChange={(e) => setRun((x) => ({ ...x, count: e.target.value }))} className={box('w-24')} data-testid="serial-count" /></Field>
        <Button type="button" variant="outline" className="h-11" onClick={() => { const r = runFrom(run.first, num(run.count)); if (!r.length) { toast.error('Enter the first number, ending in digits, and how many'); return; } add(r); setRun(null); }} data-testid="serial-fill">Fill in</Button></div>}
      {panel && says == null && <Group label="Which panels are they?" hint="A subsidy is paid only for DCR panels (Indian-made cells). Say it on the stock item once, and it isn’t asked again."><Choice options={[['yes', 'DCR'], ['no', 'NDCR']]} value={dcr} onChange={(v) => setDcr((x) => (x === v ? '' : v))} testid="serial-dcr" label="Which panels are they" /></Group>}
    </FormDialog>
  );
}
