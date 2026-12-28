/* This month's sales against the target set for the company or the branch. */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { dashboardAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { LocationScopeSelect, useLocationScope } from './LocationScope';
import { Card, Chip } from './kit/PageBits';
import { money } from './accounts/bits';

const PACE = { achieved: ['Target reached', 'green'], on_track: ['On track', 'green'], at_risk: ['A little behind', 'amber'], behind: ['Behind', 'red'] };
const BAR = { achieved: 'bg-emerald-600', on_track: 'bg-emerald-600', at_risk: 'bg-amber-500', behind: 'bg-rose-500' };

export function MonthlyTargetPanel() {
  const { can } = useAuth();
  const scope = useLocationScope('dashboard_location_scope');
  const [d, setD] = useState(null);
  const load = () => { if (scope.ready) dashboardAPI.getMonthlyTarget(scope.locationId ? { location_id: scope.locationId } : {}).then((r) => setD(r.data)).catch(() => setD(null)); };
  useEffect(load, [scope.locationId, scope.ready]);
  useLiveRefresh(['money', 'sales', 'projects', 'amc'], load);
  if (!d) return null;
  const month = new Date(`${d.month}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'long' }), pace = PACE[d.pace], left = d.days_remaining;
  const say = d.pace === 'achieved' ? `Reached with ${left} ${left === 1 ? 'day' : 'days'} to go.` : `${money(Math.round(d.remaining))} more in ${left + 1} ${left ? 'days' : 'day'}. At this pace the month ends at about ${money(Math.round(d.projected))}.`;
  return (
    <Card testid="monthly-target-panel" className="!p-4 sm:!p-5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2"><p className="text-sm font-semibold text-slate-900">Sales in {month}</p>{pace && <Chip tone={pace[1]} testid="monthly-target-pace">{pace[0]}</Chip>}{scope.locations.length > 1 && <div className="ml-auto w-48"><LocationScopeSelect scope={scope} testIdPrefix="dashboard-location" /></div>}</div>
      <p className="mt-2 flex flex-wrap items-baseline gap-x-2"><span className="font-['Outfit'] text-3xl font-semibold tabular-nums text-slate-900" data-testid="monthly-achieved-value">{money(Math.round(d.achieved))}</span>{d.target > 0 && <span className="text-sm text-slate-600" data-testid="monthly-target-value">of {money(d.target)}{d.pct == null ? '' : `, ${Math.round(d.pct)}%`}</span>}</p>
      {d.target > 0 ? <><div className="mt-3 h-2.5 overflow-hidden rounded-full bg-slate-100" data-testid="monthly-target-bar"><div className={`h-full rounded-full ${BAR[d.pace] || 'bg-slate-400'}`} style={{ width: `${Math.min(d.pct || 0, 100)}%` }} /></div><p className="mt-2 text-sm text-slate-600" data-testid="monthly-target-projection">{say}</p></>
        : <p className="mt-2 text-sm text-slate-600">No target is set for this month.{can('module_ceo_dashboard', 'edit') && <> <Link to="/dashboard/health-score" className="underline">Set one</Link></>}</p>}
    </Card>
  );
}
