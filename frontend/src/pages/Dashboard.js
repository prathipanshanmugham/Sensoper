/* Home: what to do now, how the month is going, and the latest projects. */
import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Activity, CalendarCheck, ChevronRight, ClipboardCheck, Clock, FileText, FolderKanban, FolderPlus, HandCoins, NotebookPen, Package, Repeat, ShieldCheck, Users } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { amcAPI, attendanceAPI, dailyReportsAPI, dashboardAPI, projectsAPI } from '../utils/api';
import { MonthlyTargetPanel } from '../components/MonthlyTargetPanel';
import CeoReport from './CeoReport';
import { NAV_SECTIONS, canSee } from '../lib/navigation';
import { greeting, inrShort, localDate } from '../lib/format';
import { useLiveRefresh } from '../lib/liveSync';
import { Card, Empty, PillTabs, Tile, Tiles } from '../components/kit/PageBits';
import { StatusChip } from '../components/project/bits';
import { money } from '../components/accounts/bits';

const REPORT = { not_started: 'Not started', draft: 'Saved, not sent yet', submitted: 'Sent' };
const n = (count, one, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

function Action({ to, icon: Icon, title, note, main, testid }) {
  return (
    <Link to={to} className={`flex min-h-[92px] flex-col justify-between gap-2 rounded-xl border p-4 transition-colors ${main ? 'border-emerald-700 bg-emerald-700 text-white hover:bg-emerald-800' : 'border-slate-200 bg-white text-slate-900 hover:border-slate-300 hover:bg-slate-50'}`} data-testid={testid}>
      <Icon className={`h-6 w-6 ${main ? 'text-white' : 'text-emerald-700'}`} aria-hidden="true" />
      <span><span className="block font-['Outfit'] text-[15px] font-semibold leading-tight">{title}</span>{note && <span className={`mt-0.5 block text-xs ${main ? 'text-white' : 'text-slate-600'}`}>{note}</span>}</span>
    </Link>
  );
}

function Today({ user, manager, sees, allowed }) {
  const go = useNavigate();
  const teamReports = allowed('can_review_daily_reports'), amc = allowed('module_amc'), mustReport = user?.daily_report_required !== false, today = localDate();
  const [d, setD] = useState({ projects: null, stats: null, mine: null, team: null });
  const [here, setHere] = useState(null);
  const [offers, setOffers] = useState(0);
  const load = useCallback(async () => {
    const [s, p, r, t] = await Promise.allSettled([dashboardAPI.getStats(), projectsAPI.getAll(), dailyReportsAPI.mine(today), teamReports ? dailyReportsAPI.team(today) : Promise.resolve({ data: null })]);
    const of = (x, old) => (x.status === 'fulfilled' ? x.value.data : old);
    setD((o) => ({ stats: of(s, o.stats), projects: of(p, o.projects) || [], mine: of(r, o.mine), team: of(t, o.team) }));
    if (amc) amcAPI.offersCount().then((x) => setOffers(x.data.without_quote || 0)).catch(() => {});
  }, [today, teamReports, amc]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { attendanceAPI.today().then((r) => setHere(r.data)).catch(() => {}); }, []);
  useLiveRefresh(['projects', 'money', 'sales', 'approvals', 'daily-reports', 'inventory', 'purchases', 'amc'], load);

  const { stats, projects, mine, team } = d, own = (projects || []).filter((p) => p.created_by === user?.id), drafts = own.filter((p) => p.status === 'draft');
  const report = REPORT[mine?.status || 'not_started'] || REPORT.not_started, waiting = stats?.pending_approvals || 0, low = stats?.low_stock_alerts || 0;
  const todo = [
    here && !here.record && new Date().getHours() < 20 && ['/dashboard/attendance', Clock, 'You haven’t checked in today', 'Your time and place are saved when you do', 'checkin-alert'],
    allowed('module_approvals') && waiting > 0 && ['/dashboard/approvals', ClipboardCheck, `${n(waiting, 'request waits', 'requests wait')} for your approval`, 'Quotations, purchases, leave and requests to delete', 'pending-approvals-alert'],
    stats?.collect_today > 0 && ['/dashboard/credits?section=dues&show=today', HandCoins, `${n(stats.collect_today, 'customer')} to ask for ${money(Math.round(stats.collect_amount))}`, stats.promises_not_kept > 0 ? `${n(stats.promises_not_kept, 'promise wasn’t', 'promises weren’t')} kept` : 'Late bills, and the days customers chose', 'collect-alert'],
    stats?.fixed_to_pay > 0 && ['/dashboard/credits?section=fixed', Repeat, `${n(stats.fixed_to_pay, 'fixed cost')} to pay, ${money(Math.round(stats.fixed_amount))}`, `${stats.fixed_late > 0 ? `${stats.fixed_late} missed: ` : ''}${stats.fixed_names.join(', ')}${stats.fixed_to_pay > stats.fixed_names.length ? ' and more' : ''}`, 'fixed-costs-alert'],
    team && team.counts.missing + team.counts.draft > 0 && ['/dashboard/daily-report?tab=team', Users, `${team.counts.submitted} of ${team.counts.expected ?? team.rows.length} daily reports are in`, [team.counts.missing && `${team.counts.missing} not started`, team.counts.draft && `${team.counts.draft} saved but not sent`].filter(Boolean).join(', '), 'team-reports-alert'],
    allowed('module_inventory') && low > 0 && ['/dashboard/inventory?show=low', Package, `${n(low, 'item is', 'items are')} running low`, 'Order before the next installation', 'low-stock-alert'],
    mustReport && mine && mine.status !== 'submitted' && sees('/dashboard/daily-report') && ['/dashboard/daily-report', CalendarCheck, 'Your daily report isn’t sent yet', report, 'my-report-alert'],
    amc && offers > 0 && ['/dashboard/amc?tab=offers', ShieldCheck, `${n(offers, 'customer is', 'customers are')} ready for a maintenance offer`, 'Their plants are old enough for a contract', 'amc-offers-alert'],
    drafts.length > 0 && ['/dashboard/projects?status=draft', FileText, `${n(drafts.length, 'draft')} of yours to finish`, drafts.slice(0, 3).map((p) => p.customer?.name || 'No name yet').join(', '), 'my-drafts-alert'],
  ].filter(Boolean);

  return (
    <div className="space-y-5">
      <section aria-label="Start something" className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {sees('/dashboard/projects/new') && <Action main to="/dashboard/projects/new" icon={FolderPlus} title="New project" note="Site visit and quotation" testid="qa-new-project" />}
        {sees('/dashboard/daily-report') && <Action to="/dashboard/daily-report" icon={CalendarCheck} title="Daily report" note={!mustReport && report === REPORT.not_started ? 'If you want to send one' : report} testid="qa-daily-report" />}
        {sees('/dashboard/site-diary') && <Action to="/dashboard/site-diary" icon={NotebookPen} title="Site diary" note="Write down today’s site work" testid="qa-site-diary" />}
        {sees('/dashboard/approvals') ? <Action to="/dashboard/approvals" icon={ClipboardCheck} title="Approvals" note={waiting ? `${waiting} waiting` : 'Nothing waiting'} testid="qa-approvals" />
          : sees('/dashboard/readings') && <Action to="/dashboard/readings" icon={Activity} title="Readings" note="Units a plant has made" testid="qa-readings" />}
      </section>
      {todo.length > 0 && <Card title="To do now" className="!px-0 !pb-0 [&>div:first-child]:px-4" testid="home-todo"><ul className="divide-y divide-slate-100">{todo.map(([to, Icon, title, detail, testid]) => <li key={testid}><Link to={to} className="flex items-center gap-3 px-4 py-3 hover:bg-slate-50" data-testid={testid}><Icon className="h-5 w-5 shrink-0 text-emerald-700" aria-hidden="true" /><span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">{title}</span><span className="block truncate text-xs text-slate-500">{detail}</span></span><ChevronRight className="h-4 w-4 shrink-0 text-slate-300" aria-hidden="true" /></Link></li>)}</ul></Card>}
      {manager && <MonthlyTargetPanel />}
      <Tiles>
        <Tile label="Projects" value={stats ? stats.total : '–'} sub={stats?.draft ? `${stats.draft} still in draft` : 'No drafts open'} onClick={() => go('/dashboard/projects')} testid="home-projects" />
        <Tile label="Waiting for approval" value={stats ? stats.submitted : '–'} onClick={() => go('/dashboard/projects?status=submitted')} testid="home-waiting" />
        <Tile label="Running" value={stats ? stats.approved : '–'} sub={`${stats?.completed || 0} finished`} onClick={() => go('/dashboard/projects?status=approved')} testid="home-running" />
        {manager ? <Tile label="Sales this financial year" value={stats ? inrShort(stats.fy_revenue) : '–'} sub={stats?.conversion_rate == null ? 'Projects, direct sales and AMC' : `${stats.conversion_rate}% of decided quotations won`} onClick={allowed('module_reports') ? () => go('/dashboard/reports?type=sales_revenue') : undefined} testid="home-sales" />
          : <Tile label="Made by you" value={projects ? own.length : '–'} sub={n(drafts.length, 'draft')} testid="home-mine" />}
      </Tiles>
      <Card title="Latest projects" action={<Link to="/dashboard/projects" className="text-sm font-medium text-emerald-700 hover:underline" data-testid="view-all-projects-btn">See all</Link>} className="!px-0 !pb-0 [&>div:first-child]:px-4" testid="home-latest">
        {projects?.length ? <ul className="divide-y divide-slate-100">{projects.slice(0, 6).map((p) => <li key={p.id}><Link to={`/dashboard/projects/${p.id}`} className="flex items-center gap-3 px-4 py-3 hover:bg-slate-50" data-testid={`project-row-${p.id}`}><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{p.customer?.name || 'No name yet'}</span><span className="block truncate text-xs text-slate-500">{[p.location?.district || p.location?.address, p.system_size_kw ? `${p.system_size_kw} kW` : null, p.reference_number].filter(Boolean).join(', ')}</span></span>{p.price > 0 && <span className="hidden text-sm font-semibold tabular-nums text-slate-900 sm:block">{money(p.price)}</span>}<StatusChip status={p.status} /></Link></li>)}</ul>
          : <div className="p-4 pt-0"><Empty icon={FolderKanban} title={projects ? 'No projects yet' : 'Loading projects'}>{projects && sees('/dashboard/projects/new') && <Link to="/dashboard/projects/new" className="inline-flex h-11 items-center rounded-md bg-emerald-700 px-4 text-sm font-medium text-white hover:bg-emerald-800">Make the first one</Link>}</Empty></div>}
      </Card>
    </div>
  );
}

export default function Dashboard() {
  const { user, isAdmin, isManager, perms, can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const ceo = can('module_ceo_dashboard'), tab = ceo && sp.get('tab') === 'health' ? 'health' : 'overview';
  const menu = NAV_SECTIONS.flatMap((s) => s.items).filter((i) => canSee(i, user?.role, perms || {}, user?.location_ids)).map((i) => i.href);
  return (
    <div className="mx-auto max-w-6xl space-y-5 px-4 py-5 sm:px-6">
      <div><p className="text-sm text-slate-500">{new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' })}</p><h1 className="font-['Outfit'] text-2xl font-semibold tracking-tight text-slate-900" data-testid="home-greeting">{greeting()}, {user?.name?.split(' ')[0]}</h1></div>
      {ceo && <PillTabs tabs={[['overview', 'Today'], ['health', 'CEO report']]} value={tab} onChange={(v) => setSp(v === 'health' ? { tab: 'health' } : {}, { replace: true })} label="Home" testid="home-tab" />}
      {tab === 'health' ? <CeoReport embedded /> : <Today user={user} manager={isAdmin || isManager} sees={(href) => menu.includes(href)} allowed={can} />}
    </div>
  );
}
