/* Where the project stands, what is missing, and the one next step for whoever is looking. */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, ChevronDown, Loader2, Send, Undo2 } from 'lucide-react';
import { toast } from 'sonner';
import { projectsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Card, errText, fmtDate } from '../kit/PageBits';
import { askReason, confirmAction } from '../kit/confirm';
import { money } from '../accounts/bits';
import { statusLabel } from './bits';

const D = { day: 'numeric', month: 'short', year: 'numeric' };

export default function NextStep({ project, onChanged, onComplete }) {
  const { user, isAdmin, isManager, can } = useAuth();
  const [busy, setBusy] = useState('');
  const [log, setLog] = useState(false);
  const st = project.status, id = project.id;
  const mine = project.created_by === user?.id;
  const missing = project.price_problems || [];
  const boss = isAdmin || isManager;
  const run = async (k, fn, ok) => { setBusy(k); try { const r = await fn(); toast.success(ok || r?.data?.message); onChanged(); } catch (e) { toast.error(errText(e, 'That didn’t work')); } finally { setBusy(''); } };
  const approve = async () => {
    if (missing.length && !isAdmin) { toast.error('Correct the price first'); return; }
    if (missing.length && !(await confirmAction({ title: 'Approve it although something is missing?', message: `${missing.join(' ')} This is noted in the history.`, confirmLabel: 'Approve anyway' }))) return;
    run('approve', () => projectsAPI.approve(id, missing.length ? { anyway: true } : {}), 'Approved');
  };
  const sendBack = async () => { const reason = await askReason({ title: 'Send it back?', message: `${project.created_by_name || 'The person who made it'} sees the reason and can correct it.`, label: 'What should be changed?', confirmLabel: 'Send back' }); if (reason) run('reject', () => projectsAPI.reject(id, reason), 'Sent back'); };
  const to = async (status, o) => { const reason = await askReason(o); if (reason) run(status, () => projectsAPI.updateStatus(id, status, { reason }), `Now ${statusLabel(status).toLowerCase()}`); };
  const Btn = ({ k, icon: Icon, children, ...p }) => <Button disabled={!!busy} className="h-10" {...p}>{busy === k ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : Icon && <Icon className="mr-1.5 h-4 w-4" />}{children}</Button>;
  const text = {
    draft: missing.length ? 'Not ready to send yet.' : project.price > 0 ? `Ready to send for approval at ${money(project.price)}.` : 'Add the system and the materials to get a price.',
    submitted: can('can_approve_quotation') ? `Check the price of ${money(project.price)}, then approve it or send it back.` : 'Waiting for someone who can approve quotations.',
    approved: 'The order is won. Mark it finished when the installation is handed over.',
    rejected: project.rejection_reason ? `Sent back: ${project.rejection_reason}` : 'Sent back to be corrected.',
    completed: `Finished${project.completed_at ? ` on ${fmtDate(project.completed_at, D)}` : ''}.`,
  }[st];
  const history = [...(project.status_history || [])].reverse();
  return (
    <Card title={statusLabel(st)} testid="next-step">
      <p className="text-sm text-slate-700">{text}</p>
      {project.reapproval_reason && st === 'submitted' && <p className="mt-2 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-950">{project.reapproval_reason}</p>}
      {missing.length > 0 && st !== 'rejected' && <div className="mt-2 flex gap-2 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-950" data-testid="price-problems"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><div className="space-y-1">{missing.map((x) => <p key={x}>{x}</p>)}</div></div>}
      <div className="mt-3 flex flex-wrap gap-2">
        {st === 'draft' && (mine || boss) && <Btn k="submit" icon={Send} disabled={!!busy || !(project.price > 0)} onClick={() => run('submit', () => projectsAPI.submit(id), 'Sent for approval')} data-testid="submit-btn">Send for approval</Btn>}
        {st === 'submitted' && can('can_approve_quotation') && <><Btn k="approve" icon={CheckCircle2} onClick={approve} data-testid="approve-btn">Approve</Btn><Btn k="reject" variant="outline" icon={Undo2} onClick={sendBack} data-testid="reject-btn">Send back</Btn></>}
        {st === 'approved' && can('can_complete_project') && <Btn icon={CheckCircle2} onClick={onComplete} data-testid="complete-btn">Mark as finished</Btn>}
        {st === 'rejected' && (mine || boss) && <Button asChild className="h-10"><Link to={`/dashboard/projects/${id}/edit`}>Correct it</Link></Button>}
        {st === 'rejected' && boss && <Btn k="draft" variant="outline" onClick={() => to('draft', { title: 'Make it a draft again?', confirmLabel: 'Make it a draft', tone: 'default' })}>Make it a draft again</Btn>}
        {st === 'approved' && boss && <Btn k="draft" variant="ghost" className="h-10 text-slate-600" onClick={() => to('draft', { title: 'Take back the approval?', message: 'It becomes a draft and stops counting as an order.', confirmLabel: 'Take it back' })}>Take back the approval</Btn>}
        {st === 'completed' && boss && <Btn k="approved" variant="ghost" className="h-10 text-slate-600" onClick={() => to('approved', { title: 'Open it again?', message: 'It goes back to Approved, so the price and the system can be changed.', confirmLabel: 'Open it again', tone: 'default' })}>Open it again</Btn>}
      </div>
      {history.length > 0 && <div className="mt-3 border-t border-slate-100 pt-2">
        <button type="button" onClick={() => setLog((x) => !x)} aria-expanded={log} className="flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900" data-testid="status-history"><ChevronDown className={`h-4 w-4 transition-transform ${log ? '' : '-rotate-90'}`} />What happened so far</button>
        {log && <ul className="mt-2 space-y-2 text-sm">{history.map((h, i) => <li key={i}><p className="text-slate-800">{h.from === h.to ? 'Changed' : `${statusLabel(h.from)} to ${statusLabel(h.to).toLowerCase()}`} by {h.by}</p><p className="text-xs text-slate-500">{fmtDate(h.at, D)}{h.reason ? `. ${h.reason}` : ''}{h.approved_anyway?.length ? `. Approved although: ${h.approved_anyway.join(' ')}` : ''}</p></li>)}</ul>}
      </div>}
    </Card>
  );
}
