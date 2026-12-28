/* Customer support: what customers reported, who looks after it, and what they thought of the help. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { LifeBuoy, Loader2, MessageCircle, Phone, Plus, Search, SlidersHorizontal } from 'lucide-react';
import { toast } from 'sonner';
import { projectsAPI, supportAPI, usersAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../components/ui/dialog';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Chip, Empty, Field, Loading, PageHeader, PillTabs, Stars, Tile, Tiles, box, errText, inputCls } from '../components/kit/PageBits';
import { askReason } from '../components/kit/confirm';
import { Choice, Group } from '../components/accounts/bits';
import { Facts } from '../components/project/bits';

const KINDS = [['no_power', 'No power'], ['generation_drop', 'Makes less power'], ['inverter_fault', 'Inverter fault'], ['physical_damage', 'Something is broken'], ['net_metering_issue', 'Net metering'], ['billing_query', 'Question on a bill'], ['warranty_claim', 'Warranty'], ['installation_query', 'About the installation'], ['other', 'Something else']];
const URGENT = [['critical', 'Emergency'], ['high', 'Urgent'], ['medium', 'Normal'], ['low', 'Can wait']];
const VIA = [['phone', 'Phone'], ['whatsapp', 'WhatsApp'], ['walk_in', 'Walk-in'], ['email', 'Email'], ['app', 'App']];
const SAID = { ...Object.fromEntries(VIA), customer_dashboard: 'their own page', website: 'the website' };
const TONE = { open: 'amber', reopened: 'amber', assigned: 'blue', in_progress: 'blue', pending_customer: 'violet', resolved: 'green', closed: 'slate' };
const say = (list, k) => (list.find(([v]) => v === k) || [k, String(k || '').replace(/_/g, ' ')])[1];
const when = (iso) => (iso ? new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : '');
const hours = (h) => { const n = Math.abs(h); return n >= 48 ? `${Math.round(n / 24)} days` : n >= 1 ? `${Math.round(n)} h` : `${Math.max(1, Math.round(n * 60))} min`; };
/** How it stands against the promised time. */
const clock = (t) => {
  if (['resolved', 'closed'].includes(t.status)) return null;
  if (t.status === 'pending_customer') return ['clock stopped', 'text-slate-500'];
  const left = t.response_hours_left != null ? t.response_hours_left : t.resolution_hours_left;
  if (left == null) return null;
  return left < 0 ? [`${t.response_hours_left != null ? 'answer' : 'fix'} late by ${hours(left)}`, 'text-rose-700'] : [`${hours(left)} left to ${t.response_hours_left != null ? 'answer' : 'fix'}`, left < 6 ? 'text-amber-800' : 'text-slate-500'];
};
const BLANK = { customer_name: '', contact_phone: '', district: '', project_id: '', category: 'no_power', priority: 'medium', description: '', reported_via: 'phone', assigned_to: '' };
const told = (r) => { if (r.helper_can_open === false) toast.message(`${r.assigned_to_name} can’t open this page, so call them too. An admin can allow it under Permissions.`, { duration: 9000 }); };

function NewRequest({ open, people, onClose, onDone }) {
  const [f, setF] = useState(BLANK);
  const [customers, setCustomers] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setF(BLANK); projectsAPI.getAll().then((r) => setCustomers((r.data || []).filter((p) => ['approved', 'completed'].includes(p.status)))).catch(() => setCustomers([])); } }, [open]);
  const set = (k) => (e) => { const v = e?.target ? e.target.value : e; setF((x) => ({ ...x, [k]: v })); };
  const typed = (k) => (e) => { const v = e.target.value; setF((x) => ({ ...x, [k]: v, project_id: '' })); };
  const q = f.customer_name.trim().toLowerCase(), digits = f.contact_phone.replace(/\D/g, '').slice(-10);
  const found = f.project_id || (q.length < 2 && digits.length < 4) ? [] : customers.filter((p) => (q.length > 1 && (p.customer?.name || '').toLowerCase().includes(q)) || (digits.length > 3 && String(p.customer?.phone || '').replace(/\D/g, '').includes(digits))).slice(0, 4);
  const save = async () => {
    if (!f.customer_name.trim()) { toast.error('Enter the customer’s name'); return; }
    if (!f.description.trim()) { toast.error('Say what is wrong'); return; }
    setBusy(true);
    try { const r = await supportAPI.tickets.create({ ...f, project_id: f.project_id || null, assigned_to: f.assigned_to || null }); toast.success(`${r.data.ticket_number} saved`); told(r.data); onDone(r.data.id); onClose(); }
    catch (e) { toast.error(errText(e, 'Could not save the request')); } finally { setBusy(false); }
  };
  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="ticket-form">
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="font-['Outfit']">New request</SheetTitle><SheetDescription className="sr-only">A customer needs help</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          <div className="grid grid-cols-2 gap-3"><Field label="Customer *" className="col-span-2"><input value={f.customer_name} onChange={typed('customer_name')} placeholder="Type the name" className={inputCls} data-testid="ticket-customer-input" /></Field>
            {found.length > 0 && <ul className="col-span-2 -mt-1 divide-y divide-slate-100 rounded-lg border border-emerald-200 bg-emerald-50/50" data-testid="ticket-found">{found.map((p) => <li key={p.id}><button type="button" onClick={() => setF((x) => ({ ...x, project_id: p.id, customer_name: p.customer?.name || x.customer_name, contact_phone: p.customer?.phone || x.contact_phone, district: p.location?.district || x.district }))} className="flex min-h-[44px] w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-emerald-50"><span className="font-medium text-slate-900">{p.customer?.name}</span><span className="text-xs text-slate-600">{[p.system_size_kw ? `${p.system_size_kw} kW` : null, p.location?.district, p.reference_number].filter(Boolean).join(', ')}</span></button></li>)}</ul>}
            {f.project_id && <p className="col-span-2 -mt-1 text-xs text-emerald-800">Linked to {customers.find((p) => p.id === f.project_id)?.reference_number}. The customer sees it on their page.</p>}
            <Field label="Phone"><input type="tel" value={f.contact_phone} onChange={f.project_id ? set('contact_phone') : typed('contact_phone')} className={inputCls} data-testid="ticket-phone" /></Field><Field label="District"><input value={f.district} onChange={set('district')} className={inputCls} /></Field></div>
          <Field label="What is it about?"><select value={f.category} onChange={set('category')} className={inputCls} data-testid="ticket-category-select">{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Field label="What is wrong? *"><textarea rows={4} value={f.description} onChange={set('description')} placeholder="Inverter shows a red light since this morning" className={box('h-auto py-2')} data-testid="ticket-description-input" /></Field>
          <Group label="How urgent is it?"><Choice options={URGENT} value={f.priority} onChange={set('priority')} testid="ticket-priority" label="How urgent is it?" /></Group>
          <div className="grid grid-cols-2 gap-3"><Field label="How did they tell us?"><select value={f.reported_via} onChange={set('reported_via')} className={inputCls}>{VIA.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field><Field label="Who looks after it?"><select value={f.assigned_to} onChange={set('assigned_to')} className={inputCls} data-testid="ticket-assign-new"><option value="">Decide later</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field></div>
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" disabled={busy} onClick={save} data-testid="save-ticket-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></div>
      </SheetContent>
    </Sheet>
  );
}

function CloseDialog({ ticket, onClose, onDone }) {
  const [stars, setStars] = useState(0);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (ticket) { setStars(0); setNote(ticket.resolution_notes || ''); } }, [ticket]);
  const save = async () => { setBusy(true); try { await supportAPI.tickets.close(ticket.id, { customer_satisfaction_rating: stars || null, resolution_notes: note }); toast.success('Closed'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not close it')); } finally { setBusy(false); } };
  return (
    <Dialog open={!!ticket} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="csat-dialog">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">Close this request</DialogTitle><DialogDescription>{ticket?.customer_name}</DialogDescription></DialogHeader>
        <Field label="What was done?"><textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="The customer sees this on their page" className={box('h-auto py-2')} data-testid="close-note" /></Field>
        <Group label="How did the customer rate the help?" hint={stars ? undefined : 'Leave it empty when they didn’t say.'}><div className="flex gap-1">{[1, 2, 3, 4, 5].map((n) => <button key={n} type="button" aria-label={`${n} stars`} aria-pressed={stars === n} onClick={() => setStars(stars === n ? 0 : n)} className={`h-11 w-11 rounded-md border text-lg ${n <= stars ? 'border-amber-300 bg-amber-50 text-amber-500' : 'border-slate-200 text-slate-300'}`} data-testid={`csat-star-${n}`}>★</button>)}</div></Group>
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" disabled={busy} onClick={save} data-testid="confirm-close-btn">Close it</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function TicketSheet({ id, people, canEdit, onClose, onChanged }) {
  const [t, setT] = useState(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [closing, setClosing] = useState(null);
  const load = useCallback(() => { if (id) supportAPI.tickets.get(id).then((r) => setT(r.data)).catch((e) => { toast.error(errText(e, 'Could not open the request')); onClose(); }); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setT(null); setNote(''); load(); }, [load]);
  useLiveRefresh(['support'], load);
  const act = async (call, ok) => { setBusy(true); try { const r = await call(); setT((x) => ({ ...x, ...r.data })); toast.success(ok); told(r.data); onChanged(); } catch (e) { toast.error(errText(e, 'Could not save')); load(); } finally { setBusy(false); } };
  const move = (status, ok, words = '') => act(() => supportAPI.tickets.transitionStatus(t.id, { status, note: words }), ok);
  const fixed = async () => { const what = await askReason({ title: 'What was done?', message: 'The customer sees this on their page.', label: 'In a few words', placeholder: 'Changed the DC fuse', confirmLabel: 'Mark as fixed', tone: 'default' }); if (what !== null) move('resolved', 'Marked as fixed', what); };
  const again = async () => { const why = await askReason({ title: 'Open it again?', label: 'What is still wrong?', confirmLabel: 'Open again', tone: 'default' }); if (why !== null) move('reopened', 'Opened again', why); };
  const next = t?.next || [], time = t && clock(t), phone = String(t?.contact_phone || '').replace(/\D/g, '');
  return (
    <>
      <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
        <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="ticket-detail-dialog">
          <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="flex flex-wrap items-center gap-2 pr-6 font-['Outfit']">{t?.customer_name || 'Request'}{t && <Chip tone={TONE[t.status]}>{t.status_label}</Chip>}</SheetTitle><SheetDescription className="text-xs">{t ? `${t.ticket_number}, ${when(t.created_at)} by ${SAID[t.reported_via] || t.reported_via}` : 'Opening'}</SheetDescription></SheetHeader>
          {!t ? <Loading /> : <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
            <div><p className="text-xs text-slate-500">{[say(KINDS, t.category), say(URGENT, t.priority)].join(', ')}{time && <span className={time[1]}>, {time[0]}</span>}</p><p className="mt-1 whitespace-pre-line text-[15px] text-slate-900">{t.description}</p></div>
            {phone && <div className="flex gap-2"><a href={`tel:${t.contact_phone}`} className="inline-flex h-11 flex-1 items-center justify-center rounded-md border border-slate-300 text-sm font-medium text-slate-900"><Phone className="mr-1.5 h-4 w-4" />Call</a><a href={`https://wa.me/${phone.length === 10 ? `91${phone}` : phone}`} target="_blank" rel="noreferrer" className="inline-flex h-11 flex-1 items-center justify-center rounded-md border border-slate-300 text-sm font-medium text-slate-900"><MessageCircle className="mr-1.5 h-4 w-4" />WhatsApp</a></div>}
            <Facts rows={[['Phone', t.contact_phone], ['Plant', [t.system_capacity_kw ? `${t.system_capacity_kw} kW` : null, t.district].filter(Boolean).join(', ')], ['Project', t.project_id && <Link to={`/dashboard/projects/${t.project_id}`} className="text-emerald-700 underline">Open it</Link>], ['Maintenance contract', t.amc_contract_id && <Link to={`/dashboard/amc?contract=${t.amc_contract_id}`} className="text-emerald-700 underline">Covered, open it</Link>], ['What was done', t.resolution_notes], ['Their rating', t.customer_satisfaction_rating ? <Stars value={t.customer_satisfaction_rating} /> : null], ['Opened again', t.reopen_count ? `${t.reopen_count} ${t.reopen_count === 1 ? 'time' : 'times'}` : null]]} />
            {canEdit && !['resolved', 'closed'].includes(t.status) && <Field label="Who looks after it?"><select value={t.assigned_to || ''} disabled={busy} onChange={(e) => e.target.value && act(() => supportAPI.tickets.update(t.id, { assigned_to: e.target.value }), 'Given, and they have a note in the bell')} className={inputCls} data-testid="assign-select"><option value="">{t.assigned_to_name && !t.assigned_to ? t.assigned_to_name : 'Nobody yet'}</option>{t.assigned_to && !people.some((p) => p.id === t.assigned_to) && <option value={t.assigned_to}>{t.assigned_to_name}</option>}{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>}
            {canEdit && <div className="flex gap-2"><input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a note for the team" aria-label="Note" className={inputCls} data-testid="ticket-note" /><Button variant="outline" className="h-11" disabled={busy || !note.trim()} onClick={() => { act(() => supportAPI.tickets.update(t.id, { note }), 'Note added'); setNote(''); }} data-testid="ticket-note-save">Add</Button></div>}
            <section><p className="text-sm font-semibold text-slate-900">What happened</p><ol className="mt-2 space-y-3 border-l border-slate-200 pl-4">{[...(t.timeline || [])].reverse().map((x, i) => <li key={i} className="text-sm"><p className="text-slate-900">{x.action?.startsWith('status:') ? `${{ open: 'New', assigned: 'Given to someone', in_progress: 'Work started', pending_customer: 'Waiting for the customer', resolved: 'Fixed', closed: 'Closed', reopened: 'Opened again' }[x.action.slice(7)] || x.action.slice(7)}${x.note ? `: ${x.note}` : ''}` : x.note || 'Changed'}</p><p className="text-xs text-slate-500">{[x.actor, when(x.timestamp)].filter(Boolean).join(', ')}</p></li>)}</ol></section>
          </div>}
          {t && canEdit && <div className="flex flex-wrap justify-end gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
            {next.includes('in_progress') && <Button variant="outline" className="h-11" disabled={busy} onClick={() => move('in_progress', 'Work started')} data-testid="transition-in_progress">{t.status === 'pending_customer' ? 'Customer answered' : 'Start work'}</Button>}
            {next.includes('pending_customer') && t.status === 'in_progress' && <Button variant="outline" className="h-11" disabled={busy} onClick={() => move('pending_customer', 'Waiting for the customer')} data-testid="transition-pending_customer">Wait for customer</Button>}
            {next.includes('reopened') && <Button variant="outline" className="h-11" disabled={busy} onClick={again} data-testid="transition-reopened">Open again</Button>}
            {next.includes('resolved') && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={fixed} data-testid="transition-resolved">Mark as fixed</Button>}
            {t.status === 'resolved' && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={() => setClosing(t)} data-testid="close-with-csat-btn">Close it</Button>}
          </div>}
        </SheetContent>
      </Sheet>
      <CloseDialog ticket={closing} onClose={() => setClosing(null)} onDone={() => { load(); onChanged(); }} />
    </>
  );
}

function TimesDialog({ open, onClose, onDone }) {
  const [s, setS] = useState(null);
  useEffect(() => { if (open) supportAPI.slaConfig.get().then((r) => setS(Object.fromEntries(URGENT.flatMap(([p]) => [[`${p}_response_hours`, String(r.data[p].response)], [`${p}_resolution_hours`, String(r.data[p].resolution)]])))).catch((e) => { toast.error(errText(e, 'Could not load the times')); onClose(); }); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = async () => { try { await supportAPI.slaConfig.update(Object.fromEntries(Object.entries(s).map(([k, v]) => [k, parseFloat(v) || 0]))); toast.success('Saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="sla-config-dialog">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">How fast we promise to help</DialogTitle><DialogDescription>In hours. The clock stops while we wait for the customer.</DialogDescription></DialogHeader>
        {s && <div className="grid grid-cols-[1fr_6rem_6rem] items-center gap-x-3 gap-y-2 text-sm"><span /><span className="text-xs text-slate-500">To answer</span><span className="text-xs text-slate-500">To fix</span>{URGENT.map(([p, l]) => [<span key={p} className="text-slate-900">{l}</span>, ...['response', 'resolution'].map((k) => <input key={p + k} type="number" min="0.5" step="0.5" inputMode="decimal" aria-label={`${l}, hours ${k === 'response' ? 'to answer' : 'to fix'}`} value={s[`${p}_${k}_hours`]} onChange={(e) => { const v = e.target.value; setS((x) => ({ ...x, [`${p}_${k}_hours`]: v })); }} className={inputCls} data-testid={`sla-${p}-${k}`} />)])}</div>}
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" disabled={!s} onClick={save} data-testid="save-sla-btn">Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function CustomerSupportPage() {
  const { user, isAdmin, can } = useAuth();
  const canEdit = isAdmin || can('module_support', 'edit');
  const [sp, setSp] = useSearchParams();
  const tab = ['open', 'mine', 'done', 'all'].includes(sp.get('show')) ? sp.get('show') : 'open', openId = sp.get('ticket') || '';
  const [rows, setRows] = useState(null);
  const [d, setD] = useState({});
  const [people, setPeople] = useState([]);
  const [find, setFind] = useState('');
  const [adding, setAdding] = useState(false);
  const [times, setTimes] = useState(false);
  const go = useCallback((patch) => setSp((p) => { const n = new URLSearchParams(p); Object.entries(patch).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); return n; }, { replace: true }), [setSp]);
  const load = useCallback(() => Promise.all([supportAPI.tickets.list(), supportAPI.dashboard()]).then(([a, b]) => { setRows(a.data || []); setD(b.data || {}); }).catch((e) => { toast.error(errText(e, 'Could not load the requests')); setRows((x) => x || []); }), []);
  useEffect(() => { load(); usersAPI.directory().then((r) => setPeople(r.data || [])).catch(() => {}); }, [load]);
  useLiveRefresh(['support', 'portal'], load);
  const shown = useMemo(() => {
    const q = find.trim().toLowerCase(), done = (t) => ['resolved', 'closed'].includes(t.status);
    const list = (rows || []).filter((t) => (q ? `${t.ticket_number} ${t.customer_name} ${t.contact_phone || ''} ${t.description} ${t.district || ''}`.toLowerCase().includes(q) : tab === 'all' ? true : tab === 'done' ? done(t) : tab === 'mine' ? t.assigned_to === user?.id && !done(t) : !done(t)));
    return tab === 'open' || tab === 'mine' ? [...list].sort((a, b) => (a.response_hours_left ?? a.resolution_hours_left ?? 999) - (b.response_hours_left ?? b.resolution_hours_left ?? 999)) : list;
  }, [rows, find, tab, user]);
  if (!rows) return <Loading />;
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="customer-support-page">
      <PageHeader icon={LifeBuoy} title="Customer support">{can('module_support', 'create') && <Button className="h-11 flex-1 bg-emerald-600 text-white hover:bg-emerald-700 sm:flex-none" onClick={() => setAdding(true)} data-testid="new-ticket-btn"><Plus className="mr-1.5 h-4 w-4" />New request</Button>}{isAdmin && <Button variant="outline" className="h-11 px-3" onClick={() => setTimes(true)} aria-label="How fast we promise to help" data-testid="sla-config-btn"><SlidersHorizontal className="h-4 w-4" /></Button>}</PageHeader>
      <Tiles>
        <Tile label="Open" value={d.open_tickets ?? 0} sub={d.not_given ? `${d.not_given} not given to anyone` : 'All given to someone'} onClick={() => go({ show: '' })} testid="support-kpi-open" />
        <Tile label="Late" value={d.overdue_by_sla ?? 0} sub="Past the promised time" tone={d.overdue_by_sla ? 'bad' : undefined} testid="support-kpi-overdue" />
        <Tile label="Time to fix" value={d.avg_resolution_hours ? hours(d.avg_resolution_hours) : '—'} sub="On average, without waiting time" testid="support-kpi-avgres" />
        <Tile label="Rating" value={d.csat_count ? `${d.avg_csat} of 5` : '—'} sub={d.csat_count ? `From ${d.csat_count} ${d.csat_count === 1 ? 'customer' : 'customers'}` : 'Nobody rated yet'} testid="support-kpi-csat" />
      </Tiles>
      <PillTabs tabs={[['open', 'Open', d.open_tickets], ['mine', 'Given to me', d.mine], ['done', 'Fixed'], ['all', 'All']]} value={tab} onChange={(t) => go({ show: t === 'open' ? '' : t })} label="Requests" testid="support-tab" />
      <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Customer, phone, number or problem" aria-label="Find a request" className={box('pl-9')} data-testid="ticket-search" /></div>
      {shown.length === 0 ? <Empty icon={LifeBuoy} title={find ? `Nothing matches “${find}”` : tab === 'open' ? 'Nobody is waiting for help' : 'Nothing here'} text={tab === 'open' && !find ? 'Requests from the customers’ own page show up here by themselves.' : undefined} /> : <Card className="!p-0"><ul className="divide-y divide-slate-100" data-testid="tickets-table">{shown.map((t) => { const time = clock(t); return (
        <li key={t.id}><button type="button" onClick={() => go({ ticket: t.id })} className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`ticket-row-${t.id}`}>
          <span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-900">{t.customer_name}<Chip tone={TONE[t.status]}>{t.status_label}</Chip>{['critical', 'high'].includes(t.priority) && !['resolved', 'closed'].includes(t.status) && <Chip tone="red">{say(URGENT, t.priority)}</Chip>}</span><span className="block truncate text-sm text-slate-700">{t.description}</span><span className="block text-xs text-slate-500">{[t.ticket_number, say(KINDS, t.category), t.district, t.assigned_to_name || 'nobody yet'].filter(Boolean).join(', ')}</span></span>
          <span className="shrink-0 text-right text-xs">{time ? <span className={time[1]}>{time[0]}</span> : t.customer_satisfaction_rating ? <Stars value={t.customer_satisfaction_rating} /> : <span className="text-slate-500">{when(t.resolved_at || t.created_at)}</span>}</span></button></li>); })}</ul></Card>}
      <NewRequest open={adding} people={people} onClose={() => setAdding(false)} onDone={(id) => { load(); go({ ticket: id }); }} />
      <TicketSheet id={openId} people={people} canEdit={canEdit} onClose={() => go({ ticket: '' })} onChanged={load} />
      {isAdmin && <TimesDialog open={times} onClose={() => setTimes(false)} onDone={load} />}
    </div>
  );
}
