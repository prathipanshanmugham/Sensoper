/* One subcontractor or team: their jobs, what is due, their rates, and what they were paid. */
import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Loader2, Pencil, Phone, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { partnersAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../components/ui/dialog';
import { Card, Chip, Empty, Field, Loading, PillTabs, Stars, Tile, Tiles, errText, fmtDate, inputCls, todayISO } from '../components/kit/PageBits';
import { askReason } from '../components/kit/confirm';
import { useLiveRefresh } from '../lib/liveSync';
import { modeLabel, money, num } from '../components/accounts/bits';
import { qty } from '../components/stock/ItemPicker';
import { Facts } from '../components/project/bits';
import PartnerForm from '../components/partners/PartnerForm';
import GiveJobDialog from '../components/partners/GiveJobDialog';
import { JobDialog, PayJobDialog } from '../components/partners/JobDialogs';
import { JobChip, STATE, rateOn, typeLabel } from '../components/partners/bits';

const PAID = { advance: 'Advance', milestone: 'Part payment', final: 'Final payment', retention_release: 'What was held back' };
const mode = (m) => modeLabel(m === 'bank_transfer' ? 'bank' : m);

/** A new rate, or a correction of one (`row` with its place in the list). */
function RateDialog({ rate, partner, onClose, onDone }) {
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (rate) setF({ activity: rate.row?.activity || '', unit: rate.row?.unit || '', rate: rate.row ? String(rate.row.rate) : '', effective_from: rate.row && !rate.again ? rate.row.effective_from : todayISO() }); }, [rate]);
  if (!rate) return null;
  const fixing = rate.row && !rate.again;
  const save = async () => {
    if (!f.activity.trim() || !(num(f.rate) > 0) || !f.effective_from) { toast.error('Enter the work, its rate and the day it starts'); return; }
    setBusy(true);
    try { const body = { activity: f.activity.trim(), unit: f.unit.trim(), rate: num(f.rate), effective_from: f.effective_from }; await (fixing ? partnersAPI.editRateCard(partner.id, { ...body, index: rate.index }) : partnersAPI.addRateCard(partner.id, body)); toast.success('Rate saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save the rate')); } finally { setBusy(false); }
  };
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="rate-dialog">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">{fixing ? 'Correct this rate' : rate.again ? 'New rate for the same work' : 'Add a rate'}</DialogTitle><DialogDescription className="text-xs">{fixing ? 'For a typing mistake. When the price itself changed, add a new rate instead.' : 'Jobs given from that day use it. Jobs already given keep their price.'}</DialogDescription></DialogHeader>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Work *" className="col-span-2"><input value={f.activity} onChange={set('activity')} disabled={!!rate.again} placeholder="On-grid installation" className={`${inputCls} disabled:bg-slate-50`} data-testid="new-rate-activity" /></Field>
          <Field label="Rate (₹) *"><input type="number" min="0" step="any" inputMode="decimal" value={f.rate} onChange={set('rate')} className={inputCls} data-testid="new-rate-amount" /></Field>
          <Field label="For each"><input value={f.unit} onChange={set('unit')} placeholder="kW" className={inputCls} /></Field>
          <Field label="Starts on *" className="col-span-2"><input type="date" value={f.effective_from} onChange={set('effective_from')} className={inputCls} /></Field>
        </div>
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11" disabled={busy} onClick={save} data-testid="new-rate-submit">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function PartnerDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [sp, setSp] = useSearchParams();
  const { isAdmin, can } = useAuth();
  const may = can('module_partners', 'edit');
  const [p, setP] = useState(null);
  const [edit, setEdit] = useState(false);
  const [give, setGive] = useState(false);
  const [pay, setPay] = useState(null);
  const [job, setJob] = useState(null);
  const [rate, setRate] = useState(null);
  const load = useCallback(() => partnersAPI.get(id).then((r) => setP(r.data)).catch((e) => { toast.error(errText(e, 'Not found')); navigate('/dashboard/partners'); }), [id, navigate]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['partners', 'money'], load);
  if (!p) return <Loading />;
  const tab = sp.get('tab') || 'jobs', card = p.rate_card || [], jobs = p.assignments || [], pays = p.payments || [];
  const remove = async () => { const reason = await askReason({ title: `Delete ${p.name}?`, message: 'Only when nothing is going on or due. Past jobs and payments stay in the reports.', confirmLabel: 'Delete' }); if (!reason) return; try { await partnersAPI.remove(id, reason); toast.success('Deleted'); navigate('/dashboard/partners'); } catch (e) { toast.error(errText(e, 'Could not delete')); } };
  const undo = async (x) => { const reason = await askReason({ title: `Remove the ${money(x.amount)} payment?`, message: 'It stays on record, crossed out, and goes back into cash or the bank.', confirmLabel: 'Remove' }); if (!reason) return; try { await partnersAPI.voidPayment(x.id, reason); toast.success('Removed'); load(); } catch (e) { toast.error(errText(e, 'Could not remove it')); } };
  const jobName = (aid) => jobs.find((a) => a.id === aid)?.project_name;
  const s = p.scorecard || {};
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="partner-detail-page">
      <Link to="/dashboard/partners" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800"><ArrowLeft className="h-4 w-4" />Subcontractors</Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0"><h1 className="flex flex-wrap items-center gap-2 font-['Outfit'] text-2xl font-semibold tracking-tight text-slate-900" data-testid="partner-name">{p.name}{(p.status || 'active') !== 'active' && <Chip tone={STATE[p.status]?.[1]}>{STATE[p.status]?.[0]}</Chip>}</h1><p className="mt-1 text-sm text-slate-500">{[typeLabel(p), (p.specialities || []).join(', ')].filter(Boolean).join('. ')}</p></div>
        <div className="flex flex-wrap gap-2">
          {p.phone && <Button asChild variant="outline" size="icon" className="h-10 w-10"><a href={`tel:${p.phone}`} aria-label="Call"><Phone className="h-4 w-4" /></a></Button>}
          {may && <Button variant="outline" className="h-10" onClick={() => setEdit(true)} data-testid="edit-partner-btn"><Pencil className="mr-1.5 h-4 w-4" />Change</Button>}
          {may && (p.status || 'active') === 'active' && <Button className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setGive(true)} data-testid="new-assignment-btn"><Plus className="mr-1.5 h-4 w-4" />Give a job</Button>}
        </div>
      </div>
      <Tiles>
        <Tile label="To pay now" value={money(Math.round(p.running_balance || 0))} sub={p.retention_held_open > 0 ? `${money(Math.round(p.retention_held_open))} more after commissioning` : 'Nothing held back'} testid="partner-running-balance" />
        <Tile label="Paid so far" value={money(Math.round(p.total_paid || 0))} sub={`of ${money(Math.round(p.lifetime_business || 0))} of work`} testid="partner-paid" />
        <Tile label="Quality" value={s.avg_quality_rating ? `${s.avg_quality_rating} / 5` : '—'} sub={s.avg_quality_rating ? 'Average of finished jobs' : 'Not rated yet'} testid="partner-avg-rating" />
        <Tile label="On time" value={s.on_time_rate == null ? '—' : `${s.on_time_rate}%`} sub={s.on_time_rate == null ? 'No finished job with a date' : 'Finished by the agreed day'} testid="partner-ontime-rate" />
      </Tiles>
      <PillTabs tabs={[['jobs', 'Jobs'], ['rates', 'Rates'], ['payments', 'Payments'], ['about', 'About']]} value={tab} onChange={(t) => setSp(t === 'jobs' ? {} : { tab: t }, { replace: true })} label="Subcontractor" testid="partner-tab" />
      {tab === 'jobs' && (jobs.length === 0 ? <Empty title="No jobs yet" text={card.length ? undefined : 'Add their rates first, then give a job.'} /> : <div className="space-y-3" data-testid="partner-assignments-list">{jobs.map((a) => (
        <Card key={a.id} testid={`assignment-card-${a.id}`}>
          <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><p className="font-medium text-slate-900"><Link to={`/dashboard/projects/${a.project_id}?tab=work`} className="hover:underline">{a.project_name}</Link></p><p className="text-xs text-slate-500">Given {fmtDate(a.assigned_date)}{a.actual_completion ? `, finished ${fmtDate(a.actual_completion)}${a.delay_days > 0 ? `, ${a.delay_days} days late` : ''}` : a.expected_completion ? `, to be done by ${fmtDate(a.expected_completion)}` : ''}</p></div><JobChip job={a} /></div>
          <ul className="mt-2 text-sm text-slate-700">{(a.activities || []).map((x, i) => <li key={i} className="flex justify-between gap-3 py-0.5"><span>{x.activity}, {qty(x.quantity)}{x.unit ? ` ${x.unit}` : ''} × {money(x.rate)}</span><span className="tabular-nums">{money(x.amount)}</span></li>)}</ul>
          <dl className="mt-3 grid grid-cols-2 gap-3 border-t border-slate-100 pt-3 text-sm sm:grid-cols-4">{[['Total', a.status === 'cancelled' ? 0 : a.gross_amount], ['Paid', a.paid], ['To pay now', a.payable_now], ['Held back', a.retention_open]].map(([l, v]) => <div key={l}><dt className="text-xs text-slate-500">{l}</dt><dd className="font-semibold tabular-nums">{money(Math.round(v * 100) / 100)}</dd></div>)}</dl>
          {a.quality_rating > 0 && <p className="mt-2 flex items-center gap-2 text-xs text-slate-500"><Stars value={a.quality_rating} />{a.quality_notes}</p>}
          {may && a.status !== 'cancelled' && <div className="mt-3 flex flex-wrap gap-2">
            {a.payable_now >= 1 && <Button className="h-9" onClick={() => setPay({ job: a })} data-testid={`record-payment-${a.id}`}>Pay</Button>}
            {a.retention_open > 0 && a.actual_completion && <Button variant="outline" className="h-9" onClick={() => setPay({ job: a, held: true })} data-testid={`release-retention-${a.id}`}>Pay what was held back</Button>}
            <Button variant="outline" className="h-9" onClick={() => setJob(a)} data-testid={`update-assignment-${a.id}`}>{a.actual_completion ? 'Rate or correct' : 'How is it going?'}</Button></div>}
        </Card>))}</div>)}
      {tab === 'rates' && <Card title="Rates" sub="A job uses the rate of the day it is given" testid="partner-rate-card" action={may && <Button variant="outline" className="h-10" onClick={() => setRate({})} data-testid="add-rate-btn"><Plus className="mr-1.5 h-4 w-4" />Add</Button>}>
        {card.length === 0 ? <p className="text-sm text-slate-500">None yet. Add what they charge, for example ₹2,500 for each kW installed.</p> : <ul className="divide-y divide-slate-100 text-sm">{card.map((r, i) => { const now = rateOn(card, r.activity, todayISO()) === r; return (
          <li key={i} className={`flex items-center gap-3 py-2.5 ${now ? '' : 'text-slate-500'}`} data-testid={`rate-row-${i}`}><span className="min-w-0 flex-1">{r.activity}<span className="block text-xs text-slate-500">{now ? 'Now' : r.effective_from > todayISO() ? 'Starts' : 'Old rate'}, from {fmtDate(r.effective_from)}</span></span><span className="shrink-0 tabular-nums">{money(r.rate)}{r.unit ? ` / ${r.unit}` : ''}</span>{may && <span className="flex shrink-0">{now && <Button variant="ghost" className="h-9 px-2 text-sm" onClick={() => setRate({ row: r, again: true })}>New rate</Button>}<Button variant="ghost" size="icon" className="h-9 w-9 text-slate-400" aria-label={`Correct the rate for ${r.activity}`} onClick={() => setRate({ row: r, index: i })} data-testid={`edit-rate-${i}`}><Pencil className="h-4 w-4" /></Button></span>}</li>); })}</ul>}
      </Card>}
      {tab === 'payments' && (pays.length === 0 ? <Empty title="Nothing paid yet" /> : <Card className="!p-0" testid="partner-payments-list"><ul className="divide-y divide-slate-100">{pays.map((x) => (
        <li key={x.id} className={`flex items-center gap-3 px-4 py-3 text-sm ${x.voided ? 'text-slate-400' : ''}`}><div className="min-w-0 flex-1"><p className={x.voided ? 'line-through' : 'text-slate-900'}>{PAID[x.type] || x.type}{jobName(x.assignment_id) ? `, ${jobName(x.assignment_id)}` : ''}</p><p className="text-xs text-slate-500">{fmtDate(x.date)}, {mode(x.mode)}{x.reference ? `, ref. ${x.reference}` : ''}{x.notes ? `. ${x.notes}` : ''}{x.voided ? `. Removed: ${x.void_reason}` : ''}</p></div><span className="shrink-0 font-semibold tabular-nums">{money(x.amount)}</span>{may && !x.voided && <Button variant="ghost" size="icon" className="h-9 w-9 text-slate-400 hover:text-rose-700" aria-label="Remove payment" onClick={() => undo(x)} data-testid={`void-payment-${x.id}`}><Trash2 className="h-4 w-4" /></Button>}</li>))}</ul></Card>)}
      {tab === 'about' && <Card><Facts rows={[['Contact person', p.contact_person], ['Phone', p.phone], ['Email', p.email], ['Address', p.address], ['GSTIN', p.gstin], ['PAN', p.pan], ['Works in', (p.service_districts || []).join(', ')], ['People', p.team_size || null], ['Held back from each job', `${p.retention_pct || 0}%`], ['Payment terms', p.payment_terms], ['With us since', p.onboarded_date && fmtDate(p.onboarded_date)]]} />{isAdmin && <Button variant="ghost" className="mt-3 h-10 text-rose-700" onClick={remove} data-testid="delete-partner-btn"><Trash2 className="mr-1.5 h-4 w-4" />Delete</Button>}</Card>}
      <PartnerForm open={edit} partner={p} onClose={() => setEdit(false)} onSaved={load} />
      <GiveJobDialog open={give} partner={p} onClose={() => setGive(false)} onDone={load} />
      <PayJobDialog pay={pay} partner={p} onClose={() => setPay(null)} onDone={load} />
      <JobDialog job={job} onClose={() => setJob(null)} onDone={load} />
      <RateDialog rate={rate} partner={p} onClose={() => setRate(null)} onDone={load} />
    </div>
  );
}
