/* Brand returns: goods sent back to the maker or vendor, and what they did about it. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Loader2, Plus, Trash2, Undo2 } from 'lucide-react';
import { toast } from 'sonner';
import { inventoryAPI, projectsAPI, returnsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import Can from '../components/Can';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../components/ui/dialog';
import { Card, Chip, Empty, Field, Loading, PageHeader, PillTabs, errText, fmtDate, inputCls } from '../components/kit/PageBits';
import { askReason } from '../components/kit/confirm';
import { useLiveRefresh } from '../lib/liveSync';
import { AmountInput, Choice, Group, PayMode, money, num } from '../components/accounts/bits';
import ItemPicker, { qty } from '../components/stock/ItemPicker';
import VendorPicker, { useVendorChoices } from '../components/procurement/VendorPicker';

const REASONS = [['damage', 'Damaged'], ['defect', 'Doesn’t work'], ['warranty', 'Warranty claim'], ['wrong_item', 'Wrong item'], ['excess', 'Too many']];
const reasonLabel = (r) => (REASONS.find(([k]) => k === r) || [r, r])[1];
const DONE = [['replaced', 'Replaced'], ['repaired', 'Repaired'], ['refunded', 'Money back'], ['credit_note', 'Credit note'], ['refused', 'They refused']];

function NewReturn({ open, items, projects, onClose, onDone }) {
  const [vendors, , setVendors] = useVendorChoices(open);
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setF({ item: null, name: '', quantity: '', reason: 'damage', vendor_id: '', supplier_name: '', project_id: '', from: 'stock', notes: '' }); }, [open]);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));
  const chosen = f.item?.name || f.name;
  const save = async () => {
    if (!chosen) { toast.error('Choose what is going back'); return; }
    if (!(num(f.quantity) > 0)) { toast.error('Enter how many'); return; }
    if (f.item && f.from === 'stock' && num(f.quantity) > f.item.quantity) { toast.error(`Only ${qty(f.item.quantity)} in stock. If they came from a site, choose “From a site”.`); return; }
    setBusy(true);
    try {
      await returnsAPI.create({ item_name: chosen, inventory_item_id: f.item?.id || null, quantity: num(f.quantity), reason: f.reason, supplier_name: f.supplier_name || '', project_id: f.from === 'site' ? f.project_id : '', from_stock: !!f.item && f.from === 'stock', notes: f.notes });
      toast.success(f.item && f.from === 'stock' ? 'Saved, and taken out of stock' : 'Saved'); onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save the return')); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[92dvh] max-w-lg flex-col gap-0 p-0" data-testid="return-form" onOpenAutoFocus={(e) => e.preventDefault()}>
        <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="font-['Outfit']">Send something back</DialogTitle><DialogDescription className="sr-only">What goes back, why, and to whom</DialogDescription></DialogHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {chosen ? <p className="flex items-center justify-between gap-3 rounded-lg bg-slate-50 px-3 py-2.5 text-sm"><span className="min-w-0"><b className="font-medium">{chosen}</b><span className="block text-xs text-slate-500">{f.item ? `${qty(f.item.quantity)} in stock` : 'Not in the stock list'}</span></span><button type="button" className="shrink-0 text-emerald-700" onClick={() => setF((x) => ({ ...x, item: null, name: '' }))}>Change</button></p>
            : <ItemPicker items={items} onPick={set('item')} onType={set('name')} price={null} placeholder="What goes back? Name or code" testid="ret-item" />}
          <Field label="How many? *"><input type="number" min="0" step="any" inputMode="decimal" value={f.quantity || ''} onChange={set('quantity')} className={inputCls} data-testid="ret-qty" /></Field>
          <Group label="Why?"><Choice options={REASONS} value={f.reason} onChange={set('reason')} testid="ret-reason" label="Why is it going back" /></Group>
          {f.item && <Group label="Where is it now?"><Choice options={[['stock', 'In our stock'], ['site', 'From a site']]} value={f.from} onChange={set('from')} testid="ret-from" label="Where is it now" /></Group>}
          {(!f.item || f.from === 'site') && <Field label="Which project?"><select value={f.project_id || ''} onChange={(e) => setF((x) => ({ ...x, project_id: e.target.value, from: 'site' }))} className={inputCls} data-testid="ret-project"><option value="">None</option>{(projects || []).filter((p) => ['approved', 'completed'].includes(p.status)).map((p) => <option key={p.id} value={p.id}>{p.customer?.name || 'No name'}, {p.reference_number}</option>)}</select></Field>}
          <div className="space-y-1"><p className="text-xs font-medium text-slate-700">Sent back to</p><VendorPicker value={f.vendor_id} vendors={vendors} testid="ret-vendor" onAdded={(v) => setVendors((l) => [...(l || []), v])} onChange={(id, v) => setF((x) => ({ ...x, vendor_id: id, supplier_name: v.name }))} /></div>
          <Field label="Note"><input value={f.notes || ''} onChange={set('notes')} placeholder="Serial number, claim number" className={inputCls} data-testid="ret-notes" /></Field>
        </div>
        <DialogFooter className="flex-row justify-end gap-2 border-t border-slate-100 px-5 py-3"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={save} data-testid="save-return-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Answer({ ret, onClose, onDone }) {
  const [f, setF] = useState({ outcome: '', amount: '', mode: 'bank', notes: '', serial: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => { setF({ outcome: '', amount: '', mode: 'bank', notes: '', serial: '' }); }, [ret]);
  if (!ret) return null;
  const cash = ['refunded', 'credit_note'].includes(f.outcome);
  const back = ret.stock_taken && ['replaced', 'repaired', 'refused'].includes(f.outcome);
  const save = async () => {
    if (!f.outcome) { toast.error('Say what they did'); return; }
    if (f.outcome === 'refunded' && !(num(f.amount) > 0)) { toast.error('Enter how much came back'); return; }
    setBusy(true);
    try { toast.success((await returnsAPI.complete(ret.id, { outcome: f.outcome, amount: cash && f.amount !== '' ? num(f.amount) : null, mode: f.mode, notes: f.notes, new_serial: f.outcome === 'replaced' && ret.serial_id ? f.serial.trim() || undefined : undefined })).data.message); onDone(); onClose(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="return-answer">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">What did {ret.supplier_name || 'they'} do?</DialogTitle><DialogDescription className="text-xs">{qty(ret.quantity)} {ret.item_name}</DialogDescription></DialogHeader>
        <Choice options={DONE} value={f.outcome} onChange={(outcome) => setF((x) => ({ ...x, outcome }))} testid="ret-outcome" label="What did they do" />
        {cash && <Field label={f.outcome === 'refunded' ? 'How much came back? *' : 'Credit note amount'}><AmountInput value={f.amount} onChange={(amount) => setF((x) => ({ ...x, amount }))} testid="ret-amount" /></Field>}
        {f.outcome === 'refunded' && <Group label="Received by"><PayMode value={f.mode} onChange={(mode) => setF((x) => ({ ...x, mode }))} testid="ret-mode" label="Received by" /></Group>}
        {f.outcome === 'replaced' && ret.serial_id && <Field label="Serial number of the new one" hint={`It takes the place of ${ret.serial}, with the rest of its warranty.`}><input value={f.serial} onChange={(e) => setF((x) => ({ ...x, serial: e.target.value.toUpperCase() }))} className={inputCls} data-testid="ret-new-serial" /></Field>}
        {back && <p className="text-sm text-slate-600">{qty(ret.quantity)} go back into stock.</p>}
        {f.outcome === 'refunded' && <p className="text-sm text-slate-600">It is added to money in, under Accounts.</p>}
        <Field label="Note"><input value={f.notes} onChange={(e) => setF((x) => ({ ...x, notes: e.target.value }))} className={inputCls} /></Field>
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Go back</Button><Button className="h-11" disabled={busy} onClick={save} data-testid="ret-answer-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function BrandReturnsPage() {
  const { isAdmin, can } = useAuth();
  const [rows, setRows] = useState(null);
  const [items, setItems] = useState([]);
  const [projects, setProjects] = useState([]);
  const [tab, setTab] = useState('pending');
  const [adding, setAdding] = useState(false);
  const [answer, setAnswer] = useState(null);
  const load = useCallback(() => returnsAPI.list().then((r) => setRows(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the returns')); setRows((x) => x || []); }), []);
  const loadItems = useCallback(() => inventoryAPI.getItems().then((r) => setItems(r.data || [])).catch(() => {}), []);
  useEffect(() => { load(); loadItems(); projectsAPI.getAll().then((r) => setProjects(r.data || [])).catch(() => {}); }, [load, loadItems]);
  useLiveRefresh(['returns', 'inventory', 'action-requests'], () => { load(); loadItems(); });
  const list = useMemo(() => (rows || []).filter((r) => (r.status === 'pending') === (tab === 'pending')), [rows, tab]);
  if (!rows) return <Loading />;
  const waiting = rows.filter((r) => r.status === 'pending').length;
  const remove = async (r) => {
    const reason = await askReason({ title: isAdmin ? 'Delete this return?' : 'Ask to delete this return?', message: r.stock_taken && r.status === 'pending' ? `${qty(r.quantity)} ${r.item_name} go back into stock.` : 'A copy stays in the activity log.', confirmLabel: isAdmin ? 'Delete' : 'Ask' });
    if (!reason) return;
    try { toast.success((await returnsAPI.remove(r.id, reason)).data.message); load(); loadItems(); } catch (e) { toast.error(errText(e, 'Could not delete it')); }
  };
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="returns-page">
      <PageHeader icon={Undo2} title="Brand returns"><Can module="module_returns" action="create"><Button onClick={() => setAdding(true)} className="h-11 flex-1 bg-emerald-600 px-5 text-white hover:bg-emerald-700 sm:flex-none" data-testid="new-return-btn"><Plus className="mr-1.5 h-4 w-4" />Send something back</Button></Can></PageHeader>
      <PillTabs tabs={[['pending', waiting ? `Waiting for them (${waiting})` : 'Waiting for them'], ['done', 'Settled']]} value={tab} onChange={setTab} label="Returns" testid="returns-tab" />
      {list.length === 0 ? <Empty icon={Undo2} title={tab === 'pending' ? 'Nothing is waiting' : 'None settled yet'} text={tab === 'pending' ? 'Damaged, faulty or extra goods sent back to a vendor are listed here until they replace them or pay.' : undefined} /> : (
        <Card className="!p-0" testid="returns-list"><ul className="divide-y divide-slate-100">{list.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3" data-testid={`return-${r.id}`}>
            <div className="min-w-[12rem] flex-1"><p className="text-sm font-medium text-slate-900">{qty(r.quantity)} {r.item_name}</p><p className="text-xs text-slate-500">{[reasonLabel(r.reason), r.serial && `no. ${r.serial}`, r.claim_no && `claim ${r.claim_no}`, r.supplier_name && `to ${r.supplier_name}`, fmtDate(r.created_at, { day: 'numeric', month: 'short', year: '2-digit' }), r.notes].filter(Boolean).join(', ')}</p></div>
            {r.delete_pending ? <Chip tone="amber" testid={`return-delete-pending-${r.id}`}>Deletion asked</Chip> : r.status !== 'pending' && <Chip tone={r.outcome === 'refused' ? 'red' : 'green'}>{r.outcome_label || 'Settled'}{r.outcome_amount ? `, ${money(r.outcome_amount)}` : ''}</Chip>}
            {r.status === 'pending' && can('module_returns', 'edit') && <Button variant="outline" className="h-10" onClick={() => setAnswer(r)} data-testid={`complete-return-${r.id}`}>They answered</Button>}
            {!r.delete_pending && <Button variant="ghost" size="icon" className="h-10 w-10 text-slate-400 hover:text-rose-700" aria-label={`Delete the return of ${r.item_name}`} onClick={() => remove(r)} data-testid={`delete-return-${r.id}`}><Trash2 className="h-4 w-4" /></Button>}
          </li>))}</ul></Card>
      )}
      <NewReturn open={adding} items={items} projects={projects} onClose={() => setAdding(false)} onDone={() => { load(); loadItems(); }} />
      <Answer ret={answer} onClose={() => setAnswer(null)} onDone={() => { load(); loadItems(); }} />
    </div>
  );
}
