/* What the customer (and, for some schemes, the government) has paid on a project, and what is still due. */
import { useCallback, useEffect, useState } from 'react';
import { Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { paymentsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Card, errText, fmtDate } from '../kit/PageBits';
import { askReason } from '../kit/confirm';
import { modeLabel, money } from '../accounts/bits';
import { ReceiveDialog } from '../accounts/MoneyDialogs';
import { useLiveRefresh } from '../../lib/liveSync';

export function usePayments(projectId) {
  const [m, setM] = useState(null);
  const load = useCallback(async () => {
    try { const [s, l] = await Promise.all([paymentsAPI.summary(projectId), paymentsAPI.getByProject(projectId)]); setM({ ...s.data, rows: l.data }); } catch { setM((x) => x || { rows: [], failed: true }); }
  }, [projectId]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['money'], load);
  return [m, load];
}

export default function PaymentsCard({ project, m, reload, onChanged }) {
  const { can } = useAuth();
  const [pay, setPay] = useState(null);
  if (!m) return null;
  const who = { type: 'project', id: project.id, customer: project.customer?.name, ref: project.reference_number };
  const changed = () => { reload(); onChanged?.(); };
  const remove = async (p) => {
    const reason = await askReason({ title: `Remove the ${money(p.amount)} payment?`, message: 'It stays on record, crossed out, and is due again.', confirmLabel: 'Remove' });
    if (!reason) return;
    try { toast.success((await paymentsAPI.void(p.id, reason)).data.message); changed(); } catch (e) { toast.error(errText(e, 'Could not remove it')); }
  };
  const open = project.status !== 'rejected' && can('module_projects', 'edit');
  const advance = !['approved', 'completed'].includes(project.status);
  return (
    <Card title="Payments" testid="payments-card">
      {m.price > 0 && <dl className="grid grid-cols-3 gap-3 border-b border-slate-100 pb-3">{[['Price', m.price], ['Received', m.received], ['Still due', Math.max(m.due, 0)]].map(([l, v]) => <div key={l}><dt className="text-xs text-slate-500">{l}</dt><dd className="font-['Outfit'] text-lg font-semibold tabular-nums text-slate-900" data-testid={`paid-${l.split(' ')[0].toLowerCase()}`}>{money(v)}</dd></div>)}</dl>}
      {m.rows.length === 0 ? <p className="py-3 text-sm text-slate-500">No payment recorded yet.</p> : <ul className="divide-y divide-slate-100">{m.rows.map((p) => (
        <li key={p.id} className={`flex items-center gap-3 py-2.5 text-sm ${p.voided ? 'text-slate-400' : ''}`}>
          <div className="min-w-0 flex-1"><p className={p.voided ? 'line-through' : 'font-medium text-slate-900'}>{money(p.amount)}{p.payer === 'subsidy' ? ' subsidy' : ''}</p><p className="text-xs text-slate-500">{fmtDate(p.paid_on || p.created_at)}, {modeLabel(p.payment_method)}{p.reference ? `, ref. ${p.reference}` : ''}{p.voided ? `, removed: ${p.void_reason}` : p.recorded_by_name ? `, ${p.recorded_by_name}` : ''}{p.notes ? `. ${p.notes}` : ''}</p></div>
          {!p.voided && can('module_credits', 'delete') && <Button variant="ghost" size="icon" className="h-9 w-9 text-slate-400" aria-label="Remove payment" onClick={() => remove(p)}><Trash2 className="h-4 w-4" /></Button>}
        </li>))}</ul>}
      {open && <div className="flex flex-wrap gap-2 pt-2">
        {(m.price <= 0 || m.customer_due >= 1) && <Button onClick={() => setPay({ ...who, balance: m.price > 0 ? m.customer_due : undefined })} className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" data-testid="record-payment">{advance ? 'Record an advance' : 'Record payment'}</Button>}
        {m.subsidy_due >= 1 && !advance && <Button variant="outline" onClick={() => setPay({ ...who, customer: 'the government', payer: 'subsidy', balance: m.subsidy_due })} className="h-10">Subsidy received</Button>}
      </div>}
      <ReceiveDialog own open={!!pay} preset={pay} onClose={() => setPay(null)} onDone={changed} />
    </Card>
  );
}
