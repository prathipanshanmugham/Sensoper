/* HR: people, hiring, leave, shifts, exits and pay. Each tab is its own file under components/hr. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { IdCard, Settings2 } from 'lucide-react';
import { hrAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Loading, PageHeader, PillTabs } from '../components/kit/PageBits';
import ExitsTab from '../components/hr/ExitsTab';
import HiringTab from '../components/hr/HiringTab';
import HrSettings from '../components/hr/HrSettings';
import LeaveTab from '../components/hr/LeaveTab';
import OverviewTab from '../components/hr/OverviewTab';
import PayTab from '../components/hr/PayTab';
import PeopleTab from '../components/hr/PeopleTab';
import ShiftsTab from '../components/hr/ShiftsTab';

export default function HRPage() {
  const { isAdmin, isManager, can } = useAuth();
  const canEdit = isAdmin || isManager || can('module_hr', 'edit');
  const seesExits = isAdmin || can('can_manage_exits');
  const seesHR = isAdmin || can('module_hr');
  const seesPay = isAdmin || can('module_payroll');
  const [params, setParams] = useSearchParams();
  const tab = (seesHR ? params.get('tab') : 'pay') || 'overview';
  const setTab = (t) => setParams((p) => { const n = new URLSearchParams(p); n.set('tab', t); return n; }, { replace: true });
  const [people, setPeople] = useState(null);
  const [shifts, setShifts] = useState([]);
  const [settings, setSettings] = useState(null);
  const [setOpen, setSetOpen] = useState(false);
  const loadPeople = useCallback(() => (seesHR ? hrAPI.people().then((r) => setPeople(r.data)).catch(() => setPeople([])) : setPeople([])), [seesHR]);
  const loadShifts = useCallback(() => (seesHR ? hrAPI.shifts().then((r) => setShifts(r.data)).catch(() => {}) : null), [seesHR]);
  const loadSettings = useCallback(() => (seesHR ? hrAPI.settings().then((r) => setSettings(r.data)).catch(() => {}) : null), [seesHR]);
  useEffect(() => { loadPeople(); loadShifts(); loadSettings(); }, [loadPeople, loadShifts, loadSettings]);
  useLiveRefresh(['hr', 'users'], loadPeople);
  const activePeople = useMemo(() => (people || []).filter((p) => p.active), [people]);
  if (!people) return <Loading />;
  return (
    <div className="px-4 py-5 sm:py-6">
      <div className="mx-auto max-w-7xl space-y-4">
        <PageHeader icon={IdCard} title="HR" testid="hr-page">
          {isAdmin && tab !== 'pay' && <Button variant="outline" className="h-10 gap-1.5" onClick={() => setSetOpen(true)} data-testid="hr-settings-btn"><Settings2 className="h-4 w-4" />Settings</Button>}
        </PageHeader>
        {seesHR && <PillTabs value={tab} onChange={setTab} testid="hr-tab" tabs={[['overview', 'Overview'], ['people', 'People'], ['hiring', 'Hiring'], ['cover', 'Leave'], ['shifts', 'Shifts'], seesExits && ['exits', 'Exits'], seesPay && ['pay', 'Pay & benefits']]} />}
        {tab === 'overview' && <OverviewTab onTab={setTab} />}
        {tab === 'people' && <PeopleTab people={people} shifts={shifts} settings={settings} canEdit={canEdit} reload={loadPeople} />}
        {tab === 'hiring' && <HiringTab people={activePeople} settings={settings} canEdit={canEdit} />}
        {tab === 'cover' && <LeaveTab people={activePeople} canEdit={canEdit} />}
        {tab === 'shifts' && <ShiftsTab shifts={shifts} canEdit={canEdit} reloadShifts={loadShifts} />}
        {tab === 'exits' && seesExits && <ExitsTab people={activePeople} settings={settings} reloadPeople={loadPeople} />}
        {tab === 'pay' && seesPay && <PayTab />}
      </div>
      {isAdmin && <HrSettings open={setOpen} settings={settings} onOpenChange={setSetOpen} onSaved={loadSettings} />}
    </div>
  );
}
