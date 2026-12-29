/* One panel, inverter or battery: where it is, its warranty, everything that happened to it, and what can be done with it. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ExternalLink, Pencil, ShieldAlert, Trash2, Undo2 } from 'lucide-react';
import { toast } from 'sonner';
import { serialsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Field, Loading, errText, fmtDate, inputCls } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { askReason, confirmAction } from '../kit/confirm';
import { Choice, Group, num } from '../accounts/bits';
import { Facts } from '../project/bits';
import { DcrChip, TONE } from './bits';

const D = { day: 'numeric', month: 'short', year: 'numeric' };

export default function SerialSheet({ id, onClose, onChanged }) {
  const { can, isAdmin, isManager } = useAuth();
  const [s, setS] = useState(null);
  const [form, setForm] = useState(null);          // 'edit' or 'claim'
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => (id ? serialsAPI.get(id).then((r) => setS(r.data)).catch((e) => { toast.error(errText(e, 'That number was not found')); onClose(); }) : setS(null)), [id, onClose]);
  useEffect(() => { setS(null); setForm(null); load(); }, [load]);
  if (!id) return null;
  const edit = can('module_inventory', 'edit') || (s?.at === 'project' && can('module_projects', 'edit')) || (s?.at === 'sale' && can('module_direct_sales', 'edit'));
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));
  const act = async (fn) => { setBusy(true); try { const r = await fn(); toast.success(r.data.message); if (r.data.out_of_warranty) toast.warning('Its warranty has ended, so the brand may refuse.'); setForm(null); await load(); onChanged?.(); } catch (e) { toast.error(errText(e, 'That didn’t work')); } finally { setBusy(false); } };
  const w = s?.warranty || {};
  const remove = async () => { if (!(await confirmAction({ title: `Remove ${s.serial}?`, message: 'Only for a number entered by mistake.', confirmLabel: 'Remove', tone: 'danger' }))) return; try { toast.success((await serialsAPI.remove(id)).data.message); onChanged?.(); onClose(); } catch (e) { toast.error(errText(e)); } };
  const gone = async () => { const note = await askReason({ title: 'What happened to it?', message: 'It stays on record as lost or scrapped. The count in stock is corrected on the item itself.', label: 'What happened', placeholder: 'Cracked while unloading', confirmLabel: 'Save' }); if (note) act(() => serialsAPI.change(id, { to: 'gone', note })); };
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-md" data-testid="serial-sheet">
        {!s ? <><SheetHeader><SheetTitle className="sr-only">Serial number</SheetTitle><SheetDescription className="sr-only">Loading</SheetDescription></SheetHeader><Loading /></> : <>
          <SheetHeader className="text-left"><SheetTitle className="break-all pr-6 font-['Outfit'] tabular-nums">{s.serial}</SheetTitle><SheetDescription className="text-xs">{s.item_name}</SheetDescription></SheetHeader>
          <div className="mt-3 space-y-5">
            <p className="flex flex-wrap gap-1.5"><Chip tone={TONE[s.at]}>{s.state}</Chip><DcrChip dcr={s.dcr} />{s.claim && <Chip tone="amber">Warranty claim open</Chip>}</p>
            {s.needs_dcr && <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">This is an NDCR panel on a project with a subsidy. The subsidy is paid only for DCR panels.</p>}
            {s.claim && <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">{s.claim.problem}. Claimed {fmtDate(s.claim.on, D)}{s.claim.supplier ? ` from ${s.claim.supplier}` : ''}{s.claim.claim_no ? `, no. ${s.claim.claim_no}` : ''}. <Link to="/dashboard/returns" className="font-medium underline">Enter their answer</Link></p>}
            <Facts rows={[['With', s.where && (s.link ? <Link to={s.link} className="text-emerald-700 hover:underline">{s.where}<ExternalLink className="ml-1 inline h-3 w-3" /></Link> : s.where)], ['Installed on', s.installed_on && fmtDate(s.installed_on, D)], ['Left the store on', !s.installed_on && s.out_on && fmtDate(s.out_on, D)], ['Bought from', s.supplier], ['Purchase', [s.po_number, s.bill_number && `bill ${s.bill_number}`].filter(Boolean).join(', ')],
              ['Warranty', w.years ? `${w.years} years${w.until ? `, ${w.left_days < 0 ? 'ended' : 'until'} ${fmtDate(w.until, D)}` : ', starts when it is installed or sold'}` : null], ['Output warranty', w.power_years ? `${w.power_years} years` : null], ['Took the place of', s.replaces], ['Replaced by', s.replaced_by]]} />
            {edit && <div className="flex flex-wrap gap-2">
              {['store', 'project', 'sale'].includes(s.at) && !s.claim && <Button variant="outline" className="h-10" onClick={() => { setF({ problem: '', supplier_name: s.supplier || '', claim_no: '' }); setForm('claim'); }} data-testid="serial-claim"><ShieldAlert className="mr-1.5 h-4 w-4" />Doesn’t work</Button>}
              {['project', 'sale', 'gone'].includes(s.at) && !s.claim && <Button variant="outline" className="h-10" disabled={busy} onClick={() => act(() => serialsAPI.change(id, { to: 'store' }))} data-testid="serial-back"><Undo2 className="mr-1.5 h-4 w-4" />Came back to the store</Button>}
              <Button variant="outline" className="h-10" onClick={() => { setF({ serial: s.serial, dcr: s.dcr == null ? '' : s.dcr ? 'yes' : 'no', warranty_years: w.years ? String(w.years) : '', note: '' }); setForm('edit'); }} data-testid="serial-edit"><Pencil className="mr-1.5 h-4 w-4" />Change</Button>
              {s.at !== 'gone' && s.at !== 'replaced' && <Button variant="ghost" className="h-10 text-slate-600" onClick={gone}>Lost or scrapped</Button>}
              {(isAdmin || isManager) && !s.claim && !(s.claims || []).length && <Button variant="ghost" className="h-10 text-rose-700" onClick={remove} data-testid="serial-remove"><Trash2 className="mr-1.5 h-4 w-4" />Remove</Button>}
            </div>}
            <div><p className="mb-1 text-sm font-semibold">What happened</p><ul className="divide-y divide-slate-100 text-sm">{[...(s.history || [])].reverse().map((h, i) => <li key={i} className="py-2"><p className="text-slate-900">{h.what}</p><p className="text-xs text-slate-500">{fmtDate(h.at, D)}{h.by ? `, ${h.by}` : ''}</p></li>)}</ul></div>
          </div>
          <FormDialog open={form === 'edit'} onClose={() => setForm(null)} title="Change" busy={busy} onSave={() => act(() => serialsAPI.change(id, { serial: f.serial, ...(s.kind === 'panel' ? { dcr: f.dcr === '' ? null : f.dcr === 'yes' } : {}), warranty_years: num(f.warranty_years) || 0, note: f.note }))} testid="serial-form">
            <Field label="Serial number"><input value={f.serial || ''} onChange={set('serial')} className={inputCls} data-testid="serial-form-number" /></Field>
            {s.kind === 'panel' && <Group label="Which panel is it?"><Choice options={[['yes', 'DCR'], ['no', 'NDCR'], ['', 'Not known']]} value={f.dcr} onChange={set('dcr')} testid="serial-form-dcr" label="Which panel is it" /></Group>}
            <Field label="Warranty, in years"><input type="number" min="0" max="40" step="any" value={f.warranty_years || ''} onChange={set('warranty_years')} className={inputCls} /></Field>
            <Field label="Note"><input value={f.note || ''} onChange={set('note')} className={inputCls} /></Field>
          </FormDialog>
          <FormDialog open={form === 'claim'} onClose={() => setForm(null)} title="Warranty claim" text="It is listed under Brand returns until the brand answers." save="Open the claim" busy={busy} onSave={() => { if (!f.problem.trim()) { toast.error('Say what is wrong with it'); return; } act(() => serialsAPI.claim(id, f)); }} testid="claim-form">
            {w.until && w.left_days < 0 && <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">Its warranty ended on {fmtDate(w.until, D)}.</p>}
            <Field label="What is wrong? *"><input value={f.problem || ''} onChange={set('problem')} placeholder="No display since the storm" className={inputCls} data-testid="claim-problem" /></Field>
            <Field label="Claimed from"><input value={f.supplier_name || ''} onChange={set('supplier_name')} placeholder="Brand or supplier" className={inputCls} data-testid="claim-supplier" /></Field>
            <Field label="Their claim or ticket number" hint="You can add it later"><input value={f.claim_no || ''} onChange={set('claim_no')} className={inputCls} /></Field>
          </FormDialog>
        </>}
      </SheetContent>
    </Sheet>
  );
}
