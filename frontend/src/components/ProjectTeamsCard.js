/* Which of our own crews work on this project. A tap puts a team on it or takes it off. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Check } from 'lucide-react';
import { toast } from 'sonner';
import { teamsAPI } from '../utils/api';
import { Card, errText } from './kit/PageBits';

export default function ProjectTeamsCard({ projectId, canManage }) {
  const [teams, setTeams] = useState([]);
  const [on, setOn] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => Promise.all([teamsAPI.list({ status: 'all' }), teamsAPI.projectTeams(projectId)]).then(([t, p]) => { setTeams(t.data || []); setOn(p.data.team_ids || []); }).catch(() => setOn([])), [projectId]);
  useEffect(() => { load(); }, [load]);
  const flip = async (id) => {
    setBusy(true);
    try { setOn((await teamsAPI.setProjectTeams(projectId, on.includes(id) ? on.filter((x) => x !== id) : [...on, id])).data.team_ids); } catch (e) { toast.error(errText(e, 'Could not change the teams')); } finally { setBusy(false); }
  };
  if (!on) return null;
  const shown = teams.filter((t) => on.includes(t.id) || (canManage && t.status !== 'inactive'));
  return (
    <Card title="Our teams" testid="project-teams-card" action={canManage && <Link to="/dashboard/teams" className="py-1 text-sm font-medium text-emerald-700 hover:underline" data-testid="project-teams-manage-link">Teams</Link>}>
      {shown.length === 0 ? <p className="text-sm text-slate-500">{canManage ? 'No teams yet. Make them under Teams.' : 'No team chosen yet.'}</p> : (
        <div className="flex flex-wrap gap-2" data-testid="project-teams-assigned">
          {shown.map((t) => {
            const yes = on.includes(t.id);
            return <button key={t.id} type="button" disabled={!canManage || busy} aria-pressed={yes} onClick={() => flip(t.id)} data-testid={`project-team-option-${t.id}`}
              className={`flex min-h-[44px] items-center gap-1.5 rounded-full border px-4 text-sm ${yes ? 'border-emerald-600 bg-emerald-50 font-medium text-emerald-900' : 'border-slate-300 text-slate-700 hover:border-slate-400'}`}>{yes && <Check className="h-4 w-4" />}{t.name}</button>;
          })}
        </div>
      )}
    </Card>
  );
}
