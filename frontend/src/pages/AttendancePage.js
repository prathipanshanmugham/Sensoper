/* Attendance: check in and out, the team for a day, and the monthly register. */
import { useSearchParams } from 'react-router-dom';
import { Clock } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { PageHeader, PillTabs } from '../components/kit/PageBits';
import MyDay from '../components/attendance/MyDay';
import TeamDay from '../components/attendance/TeamDay';
import Register from '../components/attendance/Register';

const TABS = [['me', 'My day'], ['team', 'Team'], ['register', 'Monthly register']];

export default function AttendancePage() {
  const { can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const boss = can('can_view_team_attendance'), tab = boss && TABS.some(([k]) => k === sp.get('tab')) ? sp.get('tab') : 'me';
  return (
    <div className={`mx-auto space-y-4 px-4 py-5 ${tab === 'register' ? 'max-w-6xl' : 'max-w-3xl'}`} data-testid="attendance-page">
      <PageHeader icon={Clock} title="Attendance" />
      {boss && <PillTabs tabs={TABS} value={tab} onChange={(k) => setSp(k === 'me' ? {} : { tab: k }, { replace: true })} label="Attendance" testid="attendance-tab" />}
      {tab === 'me' ? <MyDay /> : tab === 'team' ? <TeamDay /> : <Register />}
    </div>
  );
}
