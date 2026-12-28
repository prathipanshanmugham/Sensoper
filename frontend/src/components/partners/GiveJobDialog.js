/* Give a job: from the subcontractor's page (choose the project) or from the project's page (choose who). The amount is worked out
 * from their rates and shown before it is saved. */
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { partnersAPI, projectsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Field, box, errText, inputCls, todayISO } from '../kit/PageBits';
import { money, num } from '../accounts/bits';
import { rateOn } from './bits';

const guess = (scope, rate) => { const w = `${rate.activity} ${rate.unit || ''}`; return (/kw/i.test(w) && scope?.system_size_kw) || (/sq\s?ft|structure/i.test(w) && scope?.structure_sqft) || (/cable|met(er|re)/i.test(w) && scope?.cable_length_m) || 1; };

export default function GiveJobDialog({ open, partner = null, projectId = '', onClose, onDone }) {
  const [list, setList] = useState([]);
  const [who, setWho] = useState('');
  const [project, setProject] = useState('');
  const [scope, setScope] = useState(null);
  const [qty, setQty] = useState({});
  const [by, setBy] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setWho(partner?.id || ''); setProject(projectId); setQty({}); setBy(''); setScope(null); setList([]);
    (partner ? projectsAPI.getAll('approved') : partnersAPI.list({ status: 'active' })).then((r) => setList(r.data?.items || r.data || [])).catch((e) => toast.error(errText(e, 'Could not load the list')));
  }, [open, partner, projectId]);
  useEffect(() => { if (open && project) partnersAPI.projectScope(project).then((r) => setScope(r.data)).catch(() => setScope(null)); }, [open, project]);
  const p = partner || list.find((x) => x.id === who), card = p?.rate_card || [];
  const work = [...new Set(card.map((r) => r.activity))].map((a) => ({ activity: a, rate: rateOn(card, a, todayISO()) }));
  const lines = work.filter((x) => x.rate && qty[x.activity] !== undefined), total = lines.reduce((t, x) => t + (num(qty[x.activity]) || 0) * x.rate.rate, 0);
  const save = async () => {
    if (!who || !project) { toast.error(partner ? 'Choose the project' : 'Choose who does it'); return; }
    if (!lines.length) { toast.error('Tick at least one kind of work'); return; }
    const bad = lines.find((x) => !(num(qty[x.activity]) > 0));
    if (bad) { toast.error(`${bad.activity}: enter how much`); return; }
    setBusy(true);
    try { await partnersAPI.createAssignment(who, { project_id: project, expected_completion: by || null, activities: lines.map((x) => ({ activity: x.activity, quantity: num(qty[x.activity]) })) }); toast.success('Job given'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not give the job')); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[92dvh] max-w-lg flex-col gap-0 p-0" data-testid="give-job">
        <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="font-['Outfit']">{partner ? `Give ${partner.name} a job` : 'Give this work to someone'}</DialogTitle><DialogDescription className="sr-only">The work, the amount and when it should be done</DialogDescription></DialogHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {partner ? <Field label="Which project? *"><select value={project} onChange={(e) => setProject(e.target.value)} className={inputCls} data-testid="assign-project-select"><option value="">Choose…</option>{list.map((x) => <option key={x.id} value={x.id}>{x.customer?.name || 'No name'}, {x.reference_number}</option>)}</select></Field>
            : <Field label="Who does it? *"><select value={who} onChange={(e) => { setWho(e.target.value); setQty({}); }} className={inputCls} data-testid="project-assign-partner-select"><option value="">Choose…</option>{list.map((x) => <option key={x.id} value={x.id}>{x.name}{x.partner_type === 'internal_team' ? ' (our team)' : ''}</option>)}</select></Field>}
          {p && (work.length === 0 ? <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">{p.name} has no rates yet. Add them on their page first.</p> : <div><p className="text-xs font-medium text-slate-700">What work? *</p><ul className="divide-y divide-slate-100">{work.map(({ activity, rate }) => { const on = qty[activity] !== undefined; return (
            <li key={activity} className="flex items-center gap-3 py-2"><label className="flex min-w-0 flex-1 items-start gap-2 text-sm"><input type="checkbox" checked={on} disabled={!rate} onChange={() => setQty((q) => { const n = { ...q }; if (on) delete n[activity]; else n[activity] = String(guess(scope, rate)); return n; })} className="mt-0.5 h-4 w-4 accent-emerald-600" data-testid={`assign-activity-${activity.replace(/\s+/g, '-')}`} /><span className="min-w-0">{activity}<span className="block text-xs text-slate-500">{rate ? `${money(rate.rate)}${rate.unit ? ` per ${rate.unit}` : ''}` : 'Its rate hasn’t started yet'}</span></span></label>
              {on && <input type="number" min="0" step="any" inputMode="decimal" value={qty[activity]} onChange={(e) => setQty((q) => ({ ...q, [activity]: e.target.value }))} aria-label={`${activity}: how much`} className={box('h-10 w-24 text-right')} data-testid={`assign-qty-${activity.replace(/\s+/g, '-')}`} />}</li>); })}</ul></div>)}
          <Field label="Should be done by"><input type="date" min={todayISO()} value={by} onChange={(e) => setBy(e.target.value)} className={inputCls} data-testid="assign-expected-completion" /></Field>
          {total > 0 && <p className="flex items-baseline justify-between rounded-xl bg-slate-50 px-4 py-3 text-sm"><span>To pay for it{p?.retention_pct > 0 ? `, ${money(Math.round(total * p.retention_pct / 100))} of it after commissioning` : ''}</span><b className="font-['Outfit'] text-lg tabular-nums">{money(Math.round(total * 100) / 100)}</b></p>}
        </div>
        <DialogFooter className="flex-row justify-end gap-2 border-t border-slate-100 px-5 py-3"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={save} data-testid="assign-submit-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Give the job</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
