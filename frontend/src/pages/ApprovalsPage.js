/* Approvals: everything that waits for a yes or no, and what was decided. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, ClipboardCheck, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { inboxAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Card, Chip, Empty, Loading, PageHeader, PillTabs, box, errText } from '../components/kit/PageBits';
import { askReason, confirmAction } from '../components/kit/confirm';
import { useLiveRefresh } from '../lib/liveSync';

const KINDS = { project_submission: 'Quotations', purchase_order: 'Purchase orders', deletion_request: 'Project deletions', inbound_action: 'Receipts to take back', action_request: 'Cancel or delete', leave: 'Leave', approval: 'Other requests' };
const when = (iso) => (iso ? new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : '');
const undoes = (it) => ['deletion_request', 'inbound_action', 'action_request'].includes(it.source) || it.kind === 'deletion';

export default function ApprovalsPage() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [past, setPast] = useState(null);
  const [tab, setTab] = useState('now');
  const [kind, setKind] = useState('');
  const [busy, setBusy] = useState('');
  const load = useCallback(() => (tab === 'now' ? inboxAPI.list().then((r) => setData(r.data)) : inboxAPI.history().then((r) => setPast(r.data))).catch((e) => { toast.error(errText(e, 'Could not load the approvals')); setData((x) => x || { items: [] }); setPast((x) => x || []); }), [tab]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['approvals', 'projects', 'purchases', 'inventory', 'deliveries', 'sales', 'returns', 'action-requests'], load);
  const yes = async (it) => {
    const missing = it.source === 'project_submission' && user?.role === 'admin' ? it.data?.pricing_issues || [] : [];          // an admin may approve it as it is; the history keeps that
    if (missing.length && !(await confirmAction({ title: 'Approve it although something is missing?', message: `${missing.join(' ')} This is noted in the history.`, confirmLabel: 'Approve anyway' }))) return;
    if (undoes(it) && !(await confirmAction({ title: `${it.title}?`, message: it.description, confirmLabel: 'Yes, do it', tone: 'danger' }))) return;
    setBusy(it.id);
    try { await inboxAPI.approve(it.source, it.id, missing.length ? { anyway: true } : {}); toast.success('Approved'); await load(); } catch (e) { toast.error(errText(e, 'Could not approve it')); } finally { setBusy(''); }
  };
  const no = async (it) => {
    const reason = await askReason({ title: `Say no to “${it.title}”?`, message: `${it.requested_by_name || 'They'} will see the reason.`, confirmLabel: 'Say no' });
    if (!reason) return;
    setBusy(it.id);
    try { await inboxAPI.reject(it.source, it.id, reason); toast.success('Sent back'); await load(); } catch (e) { toast.error(errText(e, 'Could not send it back')); } finally { setBusy(''); }
  };
  const rows = (data?.items || []).filter((i) => !kind || i.source === kind), mine = rows.filter((i) => i.can_act), others = rows.filter((i) => !i.can_act);
  const kinds = [...new Set((data?.items || []).map((i) => i.source))];
  const Row = ({ it }) => (
    <li className="flex flex-wrap items-start gap-x-4 gap-y-3 px-4 py-4" data-testid={`approval-item-${it.source}-${it.id}`}>
      <div className="min-w-[14rem] flex-1"><p className="text-sm font-medium text-slate-900">{it.link ? <Link to={it.link} className="hover:underline">{it.title}</Link> : it.title}</p>
        {it.description && <p className="mt-0.5 text-sm text-slate-600">{it.description}</p>}
        <p className="mt-1 text-xs text-slate-500">Asked by {it.mine ? 'you' : it.requested_by_name || 'someone'}{it.requested_at ? `, ${when(it.requested_at)}` : ''}</p>
        {it.data?.pricing_issues?.length > 0 && <p className="mt-1 text-xs text-amber-800" data-testid={`approval-pricing-issues-${it.id}`}>{it.data.pricing_issues[0]}{it.data.pricing_issues.length > 1 ? `, and ${it.data.pricing_issues.length - 1} more` : ''}. Open it before you approve.</p>}
        {!it.can_act && <p className="mt-1 text-xs text-slate-500">{it.why_not}.</p>}</div>
      {it.can_act && <div className="flex gap-2"><Button variant="outline" className="h-10" disabled={busy === it.id} onClick={() => no(it)} data-testid={`reject-${it.source}-${it.id}`}>Say no</Button><Button className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy === it.id} onClick={() => yes(it)} data-testid={`approve-${it.source}-${it.id}`}>{busy === it.id ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Check className="mr-1.5 h-4 w-4" />}Approve</Button></div>}
    </li>
  );
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="approvals-page">
      <PageHeader icon={ClipboardCheck} title="Approvals" />
      <div className="flex flex-wrap items-center gap-3"><PillTabs tabs={[['now', data?.to_decide ? `To decide (${data.to_decide})` : 'To decide'], ['past', 'Decided']]} value={tab} onChange={setTab} label="Approvals" testid="approvals-tab" />
        {tab === 'now' && kinds.length > 1 && <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Which requests" className={box('w-auto pr-8')} data-testid="approvals-kind"><option value="">Every kind</option>{kinds.map((k) => <option key={k} value={k}>{KINDS[k] || k}</option>)}</select>}</div>
      {tab === 'now' ? (!data ? <Loading /> : <>
        {mine.length ? <Card className="!p-0"><ul className="divide-y divide-slate-100">{mine.map((it) => <Row key={it.source + it.id} it={it} />)}</ul></Card> : <Empty icon={ClipboardCheck} title="Nothing waits for you" text={others.length ? undefined : 'Quotations, purchase orders and requests to delete or cancel something come here.'} />}
        {others.length > 0 && <Card title="Waiting for someone else" className="!pb-0"><ul className="-mx-5 divide-y divide-slate-100">{others.map((it) => <Row key={it.source + it.id} it={it} />)}</ul></Card>}
      </>) : !past ? <Loading /> : past.length === 0 ? <Empty icon={ClipboardCheck} title="Nothing decided yet" /> : (
        <Card className="!p-0" testid="approvals-history"><ul className="divide-y divide-slate-100">{past.map((h) => (
          <li key={h.source + h.id} className="flex items-start gap-3 px-4 py-3 text-sm" data-testid={`history-${h.source}-${h.id}`}>
            <div className="min-w-0 flex-1"><p className="text-slate-900">{h.title}</p><p className="text-xs text-slate-500">{h.status === 'approved' ? 'Approved' : 'Refused'} by {h.resolved_by_name || 'someone'}{h.resolved_at ? `, ${when(h.resolved_at)}` : ''}{h.requested_by_name && !h.same_person ? `. Asked by ${h.requested_by_name}` : ''}{h.reason ? `. ${h.reason}` : ''}</p>{h.same_person && <p className="text-xs text-amber-800">{h.resolved_by_name === user?.name ? 'You asked for this and approved it yourself' : 'Asked for and approved by the same person'}</p>}</div>
            <Chip tone={h.status === 'approved' ? 'green' : 'slate'}>{h.status === 'approved' ? 'Approved' : 'Refused'}</Chip></li>))}</ul></Card>
      )}
    </div>
  );
}
