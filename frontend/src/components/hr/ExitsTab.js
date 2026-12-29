/* Notice, the last day, and the handover list. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { Check, LogOut } from 'lucide-react';
import { hrAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../ui/select';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Card, Chip, Empty, Field, Loading, addDaysISO, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import { EXIT_TYPES, label, Pick } from './hrBits';

function ExitDialog({ open, people, settings, onOpenChange, onSaved }) {
  const [f, setF] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (open) setF({ user_id: '', type: 'resignation', reason: '', notice_start: todayISO(), notice_days: settings?.notice_days?.resignation ?? 30, waived_days: 0, last_working_day: '', notes: '' }); }, [open, settings]);
  if (!f) return null;
  const lwd = f.last_working_day || addDaysISO(f.notice_start, Math.max(Number(f.notice_days || 0) - Number(f.waived_days || 0) - 1, 0));
  const save = async () => {
    setSaving(true);
    try { await hrAPI.addExit({ ...f, notice_days: Number(f.notice_days), waived_days: Number(f.waived_days) || 0, last_working_day: f.last_working_day || null }); toast.success('Exit recorded'); onSaved(); onOpenChange(false); }
    catch (e) { toast.error(errText(e)); } finally { setSaving(false); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] max-w-md overflow-y-auto" data-testid="hr-exit-dialog">
        <DialogHeader><DialogTitle>Record an exit</DialogTitle><DialogDescription>Their login keeps working until the last working day, then closes.</DialogDescription></DialogHeader>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Person *" className="col-span-2"><Pick value={f.user_id} onChange={(v) => setF({ ...f, user_id: v })} options={people.filter((p) => p.status === 'active').map((p) => [p.id, `${p.name}${p.designation ? `, ${p.designation}` : ''}`])} placeholder="Choose" testid="hr-exit-person" /></Field>
          <Field label="Type"><Select value={f.type} onValueChange={(v) => setF({ ...f, type: v, notice_days: settings?.notice_days?.[v] ?? f.notice_days })}><SelectTrigger className="h-11" data-testid="hr-exit-type"><SelectValue /></SelectTrigger><SelectContent>{EXIT_TYPES.map(([k, l]) => <SelectItem key={k} value={k}>{l}</SelectItem>)}</SelectContent></Select></Field>
          <Field label="Notice given on"><input type="date" value={f.notice_start} onChange={(e) => setF({ ...f, notice_start: e.target.value })} className={inputCls} data-testid="hr-exit-start" /></Field>
          <Field label="Notice period (days)"><Input type="number" inputMode="numeric" value={f.notice_days} onChange={(e) => setF({ ...f, notice_days: e.target.value })} className="h-11" data-testid="hr-exit-days" /></Field>
          <Field label="Days waived / bought out"><Input type="number" inputMode="numeric" value={f.waived_days} onChange={(e) => setF({ ...f, waived_days: e.target.value })} className="h-11" /></Field>
          <Field label="Last working day" className="col-span-2" hint={f.last_working_day ? 'Set by hand' : 'Worked out from the notice'}><input type="date" value={f.last_working_day || lwd} onChange={(e) => setF({ ...f, last_working_day: e.target.value })} className={inputCls} data-testid="hr-exit-lwd" /></Field>
          <Field label={f.type === 'termination' ? 'Reason *' : 'Reason'} className="col-span-2"><textarea rows={2} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} className="w-full rounded-md border border-slate-200 p-2 text-sm outline-none focus:border-emerald-400" data-testid="hr-exit-reason" /></Field>
        </div>
        <DialogFooter><Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={saving || !f.user_id || (f.type === 'termination' && f.reason.trim().length < 5)} className="bg-rose-600 text-white hover:bg-rose-700" data-testid="hr-exit-save">Record exit</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function Exits({ people, settings, reloadPeople }) {
  const [rows, setRows] = useState(null);
  const [dlg, setDlg] = useState(false);
  const [sel, setSel] = useState(null);
  const load = useCallback(() => hrAPI.exits().then((r) => { setRows(r.data); setSel((s) => (s ? r.data.find((x) => x.id === s.id) || null : null)); }).catch(() => setRows([])), []);
  useEffect(() => { load(); }, [load]);
  const update = async (e, body) => { try { await hrAPI.updateExit(e.id, body); load(); } catch (err) { toast.error(errText(err)); } };
  const act = async (fn, msg) => { try { await fn(); toast.success(msg); load(); reloadPeople(); } catch (err) { toast.error(errText(err)); } };
  return (
    <div className="space-y-3" data-testid="hr-exits">
      <div className="flex items-center justify-between gap-2"><p className="text-sm text-slate-600">Resignations, terminations and the notice period.</p>
        <Button onClick={() => setDlg(true)} variant="outline" className="h-10 gap-1.5 border-rose-200 text-rose-700 hover:bg-rose-50" data-testid="hr-exit-new"><LogOut className="h-4 w-4" />Record exit</Button></div>
      {!rows ? <Loading /> : rows.length === 0 ? <Empty icon={LogOut} title="No exits" /> : (
        <ul className="space-y-2">{rows.map((e) => (
          <li key={e.id}><button type="button" onClick={() => setSel(e)} className="w-full rounded-xl border border-slate-200 bg-white p-3 text-left hover:border-emerald-300" data-testid={`hr-exit-${e.id}`}>
            <div className="flex flex-wrap items-center gap-2"><p className="font-medium text-slate-900">{e.name}</p><Chip tone={e.type === 'termination' ? 'red' : 'slate'}>{label(EXIT_TYPES, e.type)}</Chip>
              <Chip tone={e.status === 'serving_notice' ? 'amber' : e.status === 'completed' ? 'slate' : 'green'}>{e.status === 'serving_notice' ? `Last day ${fmtDate(e.last_working_day)}, ${e.days_left} days` : e.status === 'completed' ? `Left ${fmtDate(e.last_working_day)}` : 'Withdrawn'}</Chip></div>
            <p className="text-xs text-slate-500">{e.designation || ''}{e.designation ? ', ' : ''}checklist {e.checklist_done}/{e.checklist_total}{e.assets_with_person ? `, ${e.assets_with_person} company asset${e.assets_with_person === 1 ? '' : 's'} still with them` : ''}</p>
          </button></li>))}</ul>
      )}
      <ExitDialog open={dlg} people={people} settings={settings} onOpenChange={setDlg} onSaved={() => { load(); reloadPeople(); }} />
      <Sheet open={!!sel} onOpenChange={(o) => !o && setSel(null)}>
        <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg" data-testid="hr-exit-sheet">
          {sel && <div className="space-y-4">
            <SheetHeader className="space-y-1 text-left"><SheetTitle>{sel.name}, {label(EXIT_TYPES, sel.type)}</SheetTitle>
              <SheetDescription>Notice from {fmtDate(sel.notice_start)}, {sel.notice_days} days{sel.waived_days ? ` (${sel.waived_days} waived)` : ''}, last working day {fmtDate(sel.last_working_day)}</SheetDescription></SheetHeader>
            {sel.reason && <p className="rounded-lg bg-slate-50 p-2 text-sm">{sel.reason}</p>}
            {sel.assets_with_person > 0 && <p className="rounded-lg bg-amber-50 p-2 text-sm text-amber-900">{sel.assets_with_person} company asset{sel.assets_with_person === 1 ? ' is' : 's are'} still with them. <Link to="/dashboard/assets" className="underline">see Assets</Link>.</p>}
            <Card title="Handover checklist">
              <ul className="space-y-1">{sel.checklist.map((c, i) => (
                <li key={c.item}><button type="button" disabled={sel.status !== 'serving_notice'} aria-pressed={c.done} onClick={() => update(sel, { checklist: sel.checklist.map((x, j) => (j === i ? { ...x, done: !x.done } : x)) })}
                  className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-slate-50" data-testid={`hr-exit-check-${i}`}>
                  <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border ${c.done ? 'border-emerald-500 bg-emerald-500 text-white' : 'border-slate-300'}`}>{c.done && <Check className="h-3.5 w-3.5" />}</span>
                  <span className={c.done ? 'text-slate-500 line-through' : 'text-slate-800'}>{c.item}</span>{c.done_by && <span className="ml-auto text-[10px] text-slate-400">{c.done_by}</span>}</button></li>))}</ul>
            </Card>
            <Field label="Exit interview notes"><textarea rows={3} defaultValue={sel.exit_interview || ''} onBlur={(e) => e.target.value !== (sel.exit_interview || '') && update(sel, { exit_interview: e.target.value })} className="w-full rounded-md border border-slate-200 p-2 text-sm outline-none focus:border-emerald-400" /></Field>
            {sel.status === 'serving_notice' && <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => act(() => hrAPI.withdrawExit(sel.id), 'They stay')} data-testid="hr-exit-withdraw">Withdraw (they stay)</Button>
              <Button className="bg-rose-600 text-white hover:bg-rose-700" onClick={async () => (await confirmAction(`Relieve ${sel.name} now? Their login is switched off.`)) && act(() => hrAPI.completeExit(sel.id), 'Relieved. The login is switched off.')} data-testid="hr-exit-complete">Relieve now</Button>
            </div>}
          </div>}
        </SheetContent>
      </Sheet>
    </div>
  );
}
