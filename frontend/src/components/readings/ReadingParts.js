/* One watched plant: its months, and the forms to add a plant or a month. */
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { projectsAPI, readingsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Field, box, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { FormDialog, FormSheet } from '../kit/FormDialog';
import { confirmAction } from '../kit/confirm';
import { Choice, Group, num } from '../accounts/bits';
import { Facts } from '../project/bits';

export const units = (v) => `${Math.round(Number(v) || 0).toLocaleString('en-IN')} units`;
export const monthName = (m, long) => (m ? new Date(`${m}-01T00:00:00`).toLocaleDateString('en-IN', { month: long ? 'long' : 'short', year: 'numeric' }) : '');
export const STATE = { active: ['Watching', 'green'], overdue: ['Time is up', 'amber'], completed: ['Finished', 'slate'] };

/** The units of one month. A month typed again is corrected. */
export function MonthForm({ site, onClose, onDone }) {
  const [f, setF] = useState({ month: '', kwh: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (site) setF({ month: site.missing_month || todayISO().slice(0, 7), kwh: '' }); }, [site]);
  const had = site?.generation_logs.find((g) => String(g.date).slice(0, 7) === f.month), pct = site?.estimated_monthly_kwh > 0 && num(f.kwh) >= 0 && f.kwh !== '' ? Math.round((num(f.kwh) / site.estimated_monthly_kwh) * 100) : null;
  const save = async () => {
    if (!f.month || !(num(f.kwh) >= 0)) { toast.error('Enter the month and the units'); return; }
    setBusy(true);
    try { await readingsAPI.logGeneration(site.id, { date: f.month, kwh: num(f.kwh) }); toast.success('Saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={!!site} onClose={onClose} title="Units of a month" text={site?.site_name} busy={busy} onSave={save} testid="gen">
      <div className="grid grid-cols-2 gap-3"><Field label="Month"><input type="month" max={todayISO().slice(0, 7)} value={f.month} onChange={(e) => setF({ ...f, month: e.target.value })} className={inputCls} data-testid="gen-month" /></Field><Field label="Units made in it *"><input type="number" min="0" step="any" inputMode="decimal" value={f.kwh} onChange={(e) => setF({ ...f, kwh: e.target.value })} className={inputCls} data-testid="gen-kwh" /></Field></div>
      <p className="text-xs text-slate-500">Take it from the inverter app, or this month’s meter reading minus last month’s.</p>
      {pct != null && <p className={`text-sm ${pct < 75 ? 'text-rose-700' : 'text-slate-700'}`}>{pct}% of the expected {units(site.estimated_monthly_kwh)}.</p>}
      {had && <p className="text-sm text-amber-900">This month has {units(had.kwh)} already. Saving replaces it.</p>}
    </FormDialog>
  );
}

const BLANK = { from: 'project', project_id: '', site_name: '', customer_name: '', customer_phone: '', site_address: '', start_date: '', days: '365', estimated_monthly_kwh: '', device_type: '', device_serial: '', notes: '' };

export function SiteForm({ open, site = null, onClose, onDone }) {
  const [f, setF] = useState(BLANK);
  const [projects, setProjects] = useState([]);
  const [find, setFind] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setFind(''); setF(site ? { ...BLANK, ...Object.fromEntries(Object.keys(BLANK).map((k) => [k, site[k] == null ? '' : String(site[k])])), from: site.project_id ? 'project' : 'other' } : { ...BLANK, start_date: todayISO() });
    if (!site) projectsAPI.getAll().then((r) => setProjects((r.data || []).filter((p) => ['approved', 'completed'].includes(p.status)))).catch(() => {});
  }, [open, site]);
  const set = (k) => (e) => { const v = e?.target ? e.target.value : e; setF((x) => ({ ...x, [k]: v })); };
  const name = (p) => p.customer?.name || p.customer_name || 'No name', chosen = projects.find((p) => p.id === f.project_id);
  const found = useMemo(() => { const q = find.trim().toLowerCase(); return projects.filter((p) => !q || `${name(p)} ${p.reference_number || ''}`.toLowerCase().includes(q)).sort((a, b) => (b.status === 'completed') - (a.status === 'completed')).slice(0, 8); }, [projects, find]);
  const save = async () => {
    const own = !site && f.from === 'project';
    if (own && !f.project_id) { toast.error('Choose the project'); return; }
    if (!own && !f.site_name.trim()) { toast.error('Enter the name of the site'); return; }
    if (!f.start_date || !(num(f.days) >= 1)) { toast.error('Enter from when and for how long'); return; }
    const common = { start_date: f.start_date, days: Math.round(num(f.days)), estimated_monthly_kwh: num(f.estimated_monthly_kwh) || 0, device_type: f.device_type.trim(), device_serial: f.device_serial.trim(), notes: f.notes.trim() };
    const rest = own ? { project_id: f.project_id } : { site_name: f.site_name.trim(), customer_name: f.customer_name.trim(), customer_phone: f.customer_phone.trim(), site_address: f.site_address.trim() };
    setBusy(true);
    try { const r = await (site ? readingsAPI.update(site.id, { ...common, ...rest }) : readingsAPI.create({ ...common, ...rest })); toast.success('Saved'); onDone(r.data.id); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const text = (k, label, more) => <Field label={label}><input value={f[k]} onChange={set(k)} className={inputCls} data-testid={`reading-${k}`} {...more} /></Field>;
  return (
    <FormSheet open={open} onClose={onClose} title={site ? `Change ${site.site_name}` : 'Watch a plant'} busy={busy} onSave={save} testid="reading">
      {!site && <Group label="Which plant?"><Choice options={[['project', 'One of our projects'], ['other', 'Another site']]} value={f.from} onChange={set('from')} testid="reading-from" label="Which plant?" /></Group>}
      {!site && f.from === 'project' && (chosen ? <div className="flex items-center justify-between gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm"><span className="min-w-0 truncate font-medium text-slate-900">{name(chosen)}<span className="block text-xs font-normal text-slate-600">{chosen.reference_number}</span></span><button type="button" className="min-h-[44px] font-medium text-emerald-700 underline" onClick={() => set('project_id')('')}>Change</button></div>
        : <div><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find by customer or number" aria-label="Find a project" className={inputCls} data-testid="reading-find" /><ul className="mt-1 divide-y divide-slate-100 rounded-lg border border-slate-200">{found.map((p) => <li key={p.id}><button type="button" onClick={() => set('project_id')(p.id)} className="flex min-h-[48px] w-full items-center justify-between gap-3 px-3 text-left text-sm hover:bg-slate-50" data-testid="reading-project"><span className="min-w-0 truncate text-slate-900">{name(p)}</span><span className="shrink-0 text-xs text-slate-500">{p.reference_number}</span></button></li>)}{!found.length && <li className="px-3 py-3 text-sm text-slate-500">No approved or finished project found.</li>}</ul></div>)}
      {(site ? !site.project_id : f.from === 'other') && <>{text('site_name', 'Name of the site *')}<div className="grid grid-cols-2 gap-3">{text('customer_name', 'Customer')}{text('customer_phone', 'Phone', { inputMode: 'tel' })}</div>{text('site_address', 'Address')}</>}
      <div className="grid grid-cols-2 gap-3">{text('start_date', 'From *', { type: 'date' })}{text('days', 'For how many days? *', { type: 'number', min: 1 })}</div>
      <Field label="Expected units a month" hint={!site && f.from === 'project' ? 'Empty = worked out from the plant’s size' : 'About 130 for each kW'}><input type="number" min="0" step="any" value={f.estimated_monthly_kwh === '0' ? '' : f.estimated_monthly_kwh} onChange={set('estimated_monthly_kwh')} className={inputCls} data-testid="reading-expected" /></Field>
      <div className="grid grid-cols-2 gap-3">{text('device_type', 'Meter or app', { placeholder: 'Polycab app' })}{text('device_serial', 'Its number')}</div>
      <Field label="Note"><textarea rows={2} value={f.notes} onChange={set('notes')} className={box('h-auto py-2')} /></Field>
    </FormSheet>
  );
}

export function SiteSheet({ site, canEdit, canDelete, onClose, onChanged, onMonth, onEdit }) {
  if (!site) return null;
  const run = async (call, ok) => { try { await call(); toast.success(ok); onChanged(); return true; } catch (e) { toast.error(errText(e, 'Could not save')); return false; } };
  const remove = async () => { if (await confirmAction({ title: `Delete ${site.site_name}?`, message: 'Its months go too. To keep them, finish watching instead.', confirmLabel: 'Delete', tone: 'danger' }) && await run(() => readingsAPI.delete(site.id), 'Deleted')) onClose(); };
  const logs = [...site.generation_logs].reverse(), top = Math.max(site.estimated_monthly_kwh || 0, ...logs.map((g) => Number(g.kwh) || 0), 1), [label, tone] = STATE[site.status] || STATE.active;
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}><SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="reading-sheet">
      <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="flex flex-wrap items-center gap-2 pr-6 font-['Outfit']">{site.site_name}<Chip tone={tone}>{label}</Chip></SheetTitle><SheetDescription className="text-xs">{[site.site_ref, site.system_kw && `${site.system_kw} kW`].filter(Boolean).join(', ') || 'Another site'}</SheetDescription></SheetHeader>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
        {site.low && <p className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">In {monthName(site.last.date, true)} it made only {site.last.percent}% of what it should. Look for shade, dust or a fault.</p>}
        <section><p className="text-sm font-semibold text-slate-900">Month by month</p>{logs.length === 0 ? <p className="mt-1 text-sm text-slate-500">No month entered yet.</p> : <ul className="mt-2 space-y-2.5">{logs.map((g) => <li key={g.date} className="text-sm"><div className="flex justify-between gap-3"><span className="text-slate-700">{monthName(String(g.date).slice(0, 7))}</span><span className="tabular-nums text-slate-900">{units(g.kwh)}{g.percent != null && <span className={`ml-2 text-xs ${g.percent < 75 ? 'text-rose-700' : 'text-slate-500'}`}>{g.percent}%</span>}</span></div><div className="mt-1 h-2 rounded-full bg-slate-100"><div className={`h-2 rounded-full ${g.percent != null && g.percent < 75 ? 'bg-rose-500' : 'bg-emerald-600'}`} style={{ width: `${Math.max(2, (g.kwh / top) * 100)}%` }} /></div></li>)}</ul>}</section>
        <Facts rows={[['Expected a month', site.estimated_monthly_kwh > 0 && units(site.estimated_monthly_kwh)], ['Watched from', fmtDate(site.start_date)], ['until', site.end_date && fmtDate(site.end_date)], ['Customer', site.customer_name], ['Phone', site.customer_phone && <a className="text-emerald-700 underline" href={`tel:${site.customer_phone}`}>{site.customer_phone}</a>], ['Address', site.site_address], ['Meter or app', [site.device_type, site.device_serial].filter(Boolean).join(', ')], ['Note', site.notes]]} />
        <div className="flex flex-wrap gap-x-5 text-sm font-medium">{site.project_id && <Link className="inline-flex min-h-[44px] items-center text-emerald-700 underline" to={`/dashboard/projects/${site.project_id}`}>Open the project</Link>}{canEdit && <button type="button" className="min-h-[44px] text-emerald-700 underline" onClick={onEdit}>Change</button>}{canEdit && <button type="button" className="min-h-[44px] text-slate-700 underline" onClick={() => run(() => readingsAPI.update(site.id, { status: site.status === 'completed' ? 'active' : 'completed' }), site.status === 'completed' ? 'Watching it again' : 'Finished')} data-testid="reading-finish">{site.status === 'completed' ? 'Watch it again' : 'Finish watching'}</button>}{canDelete && <button type="button" className="min-h-[44px] text-rose-700 underline" onClick={remove}>Delete</button>}</div>
      </div>
      {canEdit && site.status !== 'completed' && <div className="border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"><Button className="h-11 w-full bg-emerald-600 text-white hover:bg-emerald-700" onClick={onMonth} data-testid="reading-add-month">Enter {site.missing_month ? monthName(site.missing_month, true) : 'a month'}</Button></div>}
    </SheetContent></Sheet>
  );
}
