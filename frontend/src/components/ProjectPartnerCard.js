/* Who installs this project: subcontractors and teams given a job on it, and what is due to them. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { partnersAPI } from '../utils/api';
import { Button } from './ui/button';
import { Card } from './kit/PageBits';
import { money } from './accounts/bits';
import { JobChip } from './partners/bits';
import GiveJobDialog from './partners/GiveJobDialog';

export default function ProjectPartnerCard({ projectId, canManage }) {
  const [rows, setRows] = useState(null);
  const [give, setGive] = useState(false);
  const load = useCallback(() => partnersAPI.assignmentsByProject(projectId).then((r) => setRows(r.data || [])).catch(() => setRows([])), [projectId]);
  useEffect(() => { load(); }, [load]);
  if (!rows) return null;
  return (
    <Card title="Subcontractors" testid="project-partner-card" action={canManage && <Button variant="outline" className="h-10" onClick={() => setGive(true)} data-testid="project-assign-partner-btn"><Plus className="mr-1.5 h-4 w-4" />Give a job</Button>}>
      {rows.length === 0 ? <p className="text-sm text-slate-500">Nobody has been given work on it.</p> : <ul className="divide-y divide-slate-100 text-sm" data-testid="project-partner-assignments-list">{rows.map((a) => (
        <li key={a.id} className="flex items-center gap-3 py-2.5" data-testid={`project-assignment-${a.id}`}><div className="min-w-0 flex-1"><Link to={`/dashboard/partners/${a.partner_id}`} className="font-medium text-slate-900 hover:underline">{a.partner_name}</Link><p className="text-xs text-slate-500">{money(a.gross_amount)}{a.balance_due >= 1 ? `, ${money(a.balance_due)} still to pay` : ', paid in full'}</p></div><JobChip job={a} /></li>))}</ul>}
      <GiveJobDialog open={give} projectId={projectId} onClose={() => setGive(false)} onDone={load} />
    </Card>
  );
}
