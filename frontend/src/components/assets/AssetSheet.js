/* One asset: where it is, what it is worth, its papers and its story. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Download, Loader2, MoreHorizontal, Paperclip, Trash2 } from 'lucide-react';
import QRCode from 'qrcode';
import { toast } from 'sonner';
import { assetsAPI, usersAPI } from '../../utils/api';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '../ui/dialog';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../ui/dropdown-menu';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Field, Loading, addDaysISO, box, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { FormDialog } from '../kit/FormDialog';
import { askReason, confirmAction } from '../kit/confirm';
import { AmountInput, Choice, Group, MODES, money, num } from '../accounts/bits';
import { Facts } from '../project/bits';
import AssetForm from './AssetForm';
import { CONDITIONS, STATE, kindLabel, paperText } from './bits';

const API_URL = process.env.REACT_APP_BACKEND_URL;
const DOCS = [['invoice', 'Bill'], ['insurance', 'Insurance'], ['certificate', 'Certificate'], ['warranty', 'Warranty'], ['service_report', 'Service report'], ['calibration_report', 'Calibration report'], ['other', 'Other paper']];
const DID = { issue: 'Given to', return: 'Taken back from', available: 'Back in store', under_repair: 'Sent for repair', lost: 'Lost', scrapped: 'Scrapped', sold: 'Sold' };

function HandOut({ asset, onClose, onDone }) {
  const [f, setF] = useState({ who: '', name: '', back: '', condition: 'good', notes: '' });
  const [people, setPeople] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (asset) { setF({ who: '', name: '', back: '', condition: asset.condition || 'good', notes: '' }); usersAPI.directory().then((r) => setPeople(r.data || [])).catch(() => setPeople([])); } }, [asset]);
  const set = (k) => (e) => { const v = e.target.value; setF((x) => ({ ...x, [k]: v })); };
  const save = async () => {
    if (!f.who || (f.who === 'other' && !f.name.trim())) { toast.error('Say who takes it'); return; }
    setBusy(true);
    try { const r = await assetsAPI.issue(asset.id, { assigned_to: f.who === 'other' ? null : f.who, assigned_to_name: f.who === 'other' ? f.name.trim() : null, expected_return_date: f.back || null, condition_out: f.condition, notes: f.notes || null }); toast.success(r.data.message); onDone(); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not hand it out')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={!!asset} onClose={onClose} title="Hand it out" text={asset?.name} save="Hand out" busy={busy} onSave={save} testid="asset-issue">
      <Field label="Who takes it? *"><select value={f.who} onChange={set('who')} className={inputCls} data-testid="issue-to-input"><option value="">Choose</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}<option value="other">Someone from outside</option></select></Field>
      {f.who === 'other' && <Field label="Their name *"><input value={f.name} onChange={set('name')} className={inputCls} data-testid="issue-to-name" /></Field>}
      <div className="grid grid-cols-2 gap-3"><Field label="Back by" hint="Empty = they keep it"><input type="date" min={todayISO()} value={f.back} onChange={set('back')} className={inputCls} /></Field><Field label="Condition"><select value={f.condition} onChange={set('condition')} className={inputCls}>{CONDITIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field></div>
      <Field label="Note"><input value={f.notes} onChange={set('notes')} placeholder="With 2 batteries and the charger" className={inputCls} /></Field>
    </FormDialog>
  );
}

function TakeBack({ asset, onClose, onDone }) {
  const [f, setF] = useState({ condition: 'good', repair: false, notes: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (asset) setF({ condition: asset.condition || 'good', repair: false, notes: '' }); }, [asset]);
  const save = async () => { setBusy(true); try { const r = await assetsAPI.returnAsset(asset.id, { condition_in: f.condition, needs_repair: f.repair, notes: f.notes || null }); toast.success(r.data.message); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not take it back')); } finally { setBusy(false); } };
  return (
    <FormDialog open={!!asset} onClose={onClose} title={`Back from ${asset?.assigned_to_name || ''}`} text={asset?.name} save="Take back" busy={busy} onSave={save} testid="asset-return">
      <Group label="How is it?"><Choice options={CONDITIONS} value={f.condition} onChange={(v) => setF((x) => ({ ...x, condition: v, repair: v === 'damaged' ? true : x.repair }))} testid="return-condition" label="Condition" /></Group>
      <label className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={f.repair} onChange={(e) => setF((x) => ({ ...x, repair: e.target.checked }))} data-testid="return-repair" />It needs a repair first</label>
      <Field label="Note"><input value={f.notes} onChange={(e) => setF((x) => ({ ...x, notes: e.target.value }))} placeholder="What is missing or broken" className={inputCls} /></Field>
    </FormDialog>
  );
}

function Service({ asset, onClose, onDone }) {
  const blank = { type: 'scheduled', date: todayISO(), description: '', vendor: '', cost: '', paid_by: '', next_due: '' };
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (asset) setF(blank); }, [asset]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k) => (e) => { const v = e?.target ? e.target.value : e; setF((x) => ({ ...x, [k]: v })); };
  const cost = num(f.cost) || 0;
  const save = async () => { setBusy(true); try { const r = await assetsAPI.logMaintenance(asset.id, { ...f, cost, paid_by: cost > 0 ? f.paid_by || null : null, next_due: f.next_due || null }); toast.success(r.data.message); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save it')); } finally { setBusy(false); } };
  return (
    <FormDialog open={!!asset} onClose={onClose} title="Service or repair done" text={asset?.name} busy={busy} onSave={save} testid="asset-service">
      <Group label="What was it?"><Choice options={[['scheduled', 'Service'], ['breakdown', 'Repair'], ['calibration', 'Calibration']]} value={f.type} onChange={set('type')} testid="service-type" label="What was it?" /></Group>
      <div className="grid grid-cols-2 gap-3"><Field label="Done on"><input type="date" max={todayISO()} value={f.date} onChange={set('date')} className={inputCls} data-testid="service-date" /></Field><Field label="Next one on"><input type="date" min={addDaysISO(f.date || todayISO(), 1)} value={f.next_due} onChange={set('next_due')} className={inputCls} /></Field></div>
      <Field label="What was done?"><input value={f.description} onChange={set('description')} placeholder="Oil changed, brake pads" className={inputCls} data-testid="service-what" /></Field>
      <Field label="Who did it?"><input value={f.vendor} onChange={set('vendor')} placeholder="Workshop or person" className={inputCls} /></Field>
      <Field label="Cost"><AmountInput value={f.cost} onChange={set('cost')} testid="service-cost" /></Field>
      {cost > 0 && <Group label="How was it paid?" hint={f.paid_by ? 'It is entered under Money paid out too, so don’t type it there again.' : 'Choose one to enter it under Money paid out as well.'}><Choice options={[...MODES, ['', 'Already entered']]} value={f.paid_by} onChange={set('paid_by')} testid="service-paid" label="How was it paid?" /></Group>}
    </FormDialog>
  );
}

function Papers({ asset, canEdit, onChanged }) {
  const [kind, setKind] = useState('invoice');
  const [busy, setBusy] = useState(false);
  const file = useRef(null), docs = asset.documents || [];
  const add = async (e) => { const picked = e.target.files?.[0]; e.target.value = ''; if (!picked) return; setBusy(true); try { await assetsAPI.uploadDocument(asset.id, picked, kind); toast.success('Paper attached'); onChanged(); } catch (err) { toast.error(errText(err, 'Could not attach it')); } finally { setBusy(false); } };
  const remove = async (d) => { if (!await confirmAction({ title: `Remove ${d.filename}?`, confirmLabel: 'Remove', tone: 'danger' })) return; try { await assetsAPI.deleteDocument(asset.id, d.doc_id); onChanged(); } catch (e) { toast.error(errText(e, 'Could not remove it')); } };
  if (!docs.length && !canEdit) return null;
  return (
    <section data-testid="asset-documents"><p className="text-sm font-semibold text-slate-900">Papers</p>
      {docs.length > 0 && <ul className="mt-1 divide-y divide-slate-100">{docs.map((d) => <li key={d.doc_id} className="flex items-center gap-2 py-2 text-sm"><a href={`${API_URL}/api/files/${d.storage_path}`} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate text-emerald-700 underline">{d.filename}<span className="ml-1 text-xs text-slate-500 no-underline">{(DOCS.find(([k]) => k === d.doc_type) || [])[1]}</span></a>{canEdit && <button type="button" onClick={() => remove(d)} aria-label={`Remove ${d.filename}`} className="flex h-10 w-10 items-center justify-center text-slate-400 hover:text-rose-600"><Trash2 className="h-4 w-4" /></button>}</li>)}</ul>}
      {canEdit && <div className="mt-2 flex gap-2"><select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind of paper" className={box('flex-1')} data-testid="asset-doc-type-select">{DOCS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select><input ref={file} type="file" className="hidden" accept=".pdf,.png,.jpg,.jpeg,.webp,.csv,.xlsx,.xls,.doc,.docx,.txt" onChange={add} data-testid="asset-doc-file-input" /><Button variant="outline" className="h-11" disabled={busy} onClick={() => file.current?.click()}>{busy ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Paperclip className="mr-1.5 h-4 w-4" />}Attach</Button></div>}
    </section>
  );
}

export default function AssetSheet({ id, canHand, canEdit, canDelete, onClose, onChanged }) {
  const [a, setA] = useState(null);
  const [dlg, setDlg] = useState('');          // issue | return | service | edit | qr
  const [qr, setQr] = useState('');
  const load = useCallback(() => { if (id) assetsAPI.get(id).then((r) => setA(r.data)).catch((e) => { toast.error(errText(e, 'Could not open it')); onClose(); }); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setA(null); setDlg(''); load(); }, [load]);
  useLiveRefresh(['assets'], load);
  const changed = () => { load(); onChanged(); };
  const run = async (call, ok) => { try { const r = await call(); toast.success(r.data.message || ok); changed(); return true; } catch (e) { toast.error(errText(e, 'Could not save')); return false; } };
  const mark = async (status) => {
    if (status === 'available' || status === 'under_repair') { run(() => assetsAPI.setStatus(a.id, { status }), 'Saved'); return; }
    const why = await askReason({ title: { lost: 'Lost it?', scrapped: 'Scrap it?', sold: 'Sold it?' }[status], message: status === 'sold' ? 'Enter the money under Accounts, Money received, Scrap or old items sold.' : 'It stays in the reports, with no value.', label: 'What happened?', confirmLabel: { lost: 'Mark as lost', scrapped: 'Scrap it', sold: 'Mark as sold' }[status] });
    if (why !== null) run(() => assetsAPI.setStatus(a.id, { status, notes: why }), 'Saved');
  };
  const remove = async () => { if (!await confirmAction({ title: `Take ${a.name} off the list?`, message: 'For something entered by mistake. If it is lost, scrapped or sold, mark it so instead.', confirmLabel: 'Take it off', tone: 'danger' })) return; if (await run(() => assetsAPI.remove(a.id), 'Taken off the list')) onClose(); };
  const showQr = async () => { setDlg('qr'); try { setQr(await QRCode.toDataURL(`${window.location.origin}/dashboard/assets?asset=${a.id}`, { width: 480, margin: 1 })); } catch { setQr(''); } };
  const [label, tone] = STATE[a?.status] || [a?.status_label, 'slate'], next = a?.next || [];
  const story = a ? [...a.movements.map((m) => ({ at: m.date, what: `${DID[m.action] || m.action}${m.action === 'issue' ? ` ${m.to_user}` : m.action === 'return' ? ` ${m.from_user || ''}` : ''}`, more: [m.notes, m.condition_in && m.condition_in !== 'good' ? `came back ${m.condition_in}` : null].filter(Boolean).join('. '), by: m.recorded_by })), ...a.maintenance.map((m) => ({ at: m.date, what: `${{ scheduled: 'Service', breakdown: 'Repair', calibration: 'Calibration' }[m.type] || 'Service'}${m.cost > 0 ? `, ${money(m.cost)}` : ''}`, more: [m.description, m.vendor].filter(Boolean).join(', '), by: m.recorded_by }))].sort((x, y) => String(y.at).localeCompare(String(x.at))) : [];
  return (
    <>
      <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
        <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="asset-detail-dialog">
          <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="flex flex-wrap items-center gap-2 pr-6 font-['Outfit']">{a?.name || 'Asset'}{a && <Chip tone={tone}>{a.status === 'issued' ? `With ${a.assigned_to_name}` : label}</Chip>}</SheetTitle><SheetDescription className="text-xs">{a ? [a.asset_code, kindLabel(a.category)].join(', ') : 'Opening'}</SheetDescription></SheetHeader>
          {!a ? <Loading /> : <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4">
            {a.late_back_days > 0 && <p className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">It should have come back {a.late_back_days} {a.late_back_days === 1 ? 'day' : 'days'} ago.</p>}
            {a.papers?.length > 0 && <ul className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">{a.papers.map((p) => <li key={p.field}>{p.what} {paperText(p)}, {fmtDate(p.expiry_date)}</li>)}</ul>}
            <Facts rows={[['Given on', a.status === 'issued' ? fmtDate(a.assigned_date) : null], ['Back by', a.status === 'issued' && a.expected_return_date ? fmtDate(a.expected_return_date) : null], ['Kept at', a.storage_location], ['Make', [a.make, a.model].filter(Boolean).join(' ')], ['Serial number', a.serial_number], ['Vehicle number', a.registration_number], ['Condition', (CONDITIONS.find(([k]) => k === a.condition) || [])[1]], ['Bought', [a.purchase_date && fmtDate(a.purchase_date), a.purchase_cost > 0 && money(a.purchase_cost)].filter(Boolean).join(' for ')], ['Worth now', a.purchase_cost > 0 ? money(a.current_book_value) : null], ['Spent on service', a.spent_on_it > 0 ? money(a.spent_on_it) : null], ['What happened', a.gone_why], ['Insurance until', a.insurance_expiry && `${fmtDate(a.insurance_expiry)}${a.insurance_policy_number ? `, ${a.insurance_policy_number}` : ''}`], ['Next service', a.next_maintenance_date && fmtDate(a.next_maintenance_date)], ['Next calibration', a.next_calibration_date && fmtDate(a.next_calibration_date)], ['Notes', a.notes]]} />
            <Papers asset={a} canEdit={canEdit} onChanged={load} />
            {story.length > 0 && <section><p className="text-sm font-semibold text-slate-900">What happened</p><ol className="mt-2 space-y-3 border-l border-slate-200 pl-4">{story.map((x, i) => <li key={i} className="text-sm"><p className="text-slate-900">{x.what}{x.more ? `: ${x.more}` : ''}</p><p className="text-xs text-slate-500">{[fmtDate(x.at), x.by].filter(Boolean).join(', ')}</p></li>)}</ol></section>}
          </div>}
          {a && <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
            <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" className="h-11 px-3" aria-label="More" data-testid="asset-more"><MoreHorizontal className="h-4 w-4" /></Button></DropdownMenuTrigger><DropdownMenuContent align="end">
              {canEdit && <DropdownMenuItem onSelect={() => setDlg('edit')} data-testid="asset-edit">Edit</DropdownMenuItem>}<DropdownMenuItem onSelect={showQr} data-testid="asset-qr">QR code</DropdownMenuItem>
              {canEdit && next.includes('under_repair') && <DropdownMenuItem onSelect={() => mark('under_repair')}>Send for repair</DropdownMenuItem>}{canEdit && ['lost', 'scrapped', 'sold'].filter((s) => next.includes(s)).map((s) => <DropdownMenuItem key={s} onSelect={() => mark(s)} data-testid={`asset-${s}`}>{{ lost: 'It is lost', scrapped: 'Scrap it', sold: 'It was sold' }[s]}</DropdownMenuItem>)}
              {(canDelete || canEdit) && a.status !== 'issued' && <DropdownMenuItem onSelect={remove} className="text-rose-700" data-testid="asset-remove">Entered by mistake</DropdownMenuItem>}</DropdownMenuContent></DropdownMenu>
            {canHand && <Button variant="outline" className="h-11" onClick={() => setDlg('service')} data-testid="asset-service-btn">Service done</Button>}
            {canHand && a.status === 'available' && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setDlg('issue')} data-testid="asset-issue-btn">Hand out</Button>}
            {canHand && a.status === 'issued' && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setDlg('return')} data-testid="asset-return-btn">Take back</Button>}
            {canEdit && next.includes('available') && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => mark('available')} data-testid="asset-available-btn">{a.status === 'lost' ? 'Found it' : 'Back in store'}</Button>}
          </div>}
        </SheetContent>
      </Sheet>
      <HandOut asset={dlg === 'issue' ? a : null} onClose={() => setDlg('')} onDone={changed} />
      <TakeBack asset={dlg === 'return' ? a : null} onClose={() => setDlg('')} onDone={changed} />
      <Service asset={dlg === 'service' ? a : null} onClose={() => setDlg('')} onDone={changed} />
      <AssetForm open={dlg === 'edit'} asset={a} onClose={() => setDlg('')} onDone={changed} />
      <Dialog open={dlg === 'qr'} onOpenChange={(o) => !o && setDlg('')}><DialogContent className="max-w-xs text-center" data-testid="qr-dialog"><DialogHeader><DialogTitle className="font-['Outfit']">{a?.asset_code}</DialogTitle><DialogDescription>Stick it on {a?.name}. A phone camera opens this page.</DialogDescription></DialogHeader>{qr && <><img src={qr} alt={`QR code of ${a?.asset_code}`} className="mx-auto w-52" /><a href={qr} download={`${a?.asset_code}.png`} className="mx-auto inline-flex h-11 items-center rounded-md border border-slate-300 px-4 text-sm font-medium"><Download className="mr-1.5 h-4 w-4" />Save the picture</a></>}</DialogContent></Dialog>
    </>
  );
}
