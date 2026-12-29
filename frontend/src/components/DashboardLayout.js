import { useState, useEffect, useCallback, useMemo } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { dashboardAPI, alertsAPI, notificationsAPI } from '../utils/api';
import { Button } from './ui/button';
import { Badge } from './ui/badge';
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from './ui/sheet';
import {
  LogOut, Menu, X, Bell, AlertTriangle, HelpCircle, Search, ChevronDown, Plus, Home, FolderKanban, CalendarCheck,
  LayoutGrid, Lightbulb, KeyRound, Contact, UserPlus, FileSpreadsheet, FolderPlus, Keyboard, Star,
} from 'lucide-react';
import { NAV_SECTIONS, canSee, routeInfo, activeHref, defaultPins } from '../lib/navigation';
import { useLiveRefresh } from '../lib/liveSync';
import { loadWhatsApp, openWhatsApp, setWhatsAppNavigate } from '../lib/whatsapp';
import { useHotkeys, GO_TO, MOD } from '../lib/hotkeys';
import CommandPalette from './CommandPalette';
import ShortcutsHelp from './ShortcutsHelp';
import NewLeadDialog from './crm/NewLeadDialog';

const LOGO_URL = `${process.env.PUBLIC_URL}/logo.png`;
const PINS_KEY = 'sensoper.nav.pins';
const HELP_SEEN_KEY = 'sensoper.help.nudge.seen';

const readStore = (k, fallback) => { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : fallback; } catch { return fallback; } };
const writeStore = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage is optional */ } };

function NavLink({ item, active, badge, onNavigate, pinned, onPin }) {
  const Icon = item.icon;
  return (
    <div className="group/nav relative">
      <Link
        to={item.href}
        onClick={onNavigate}
        aria-current={active ? 'page' : undefined}
        title={item.help?.what}
        className={`relative flex items-center gap-3 rounded-lg py-2 pl-3 pr-9 text-sm transition-colors ${active ? 'bg-emerald-50 font-medium text-emerald-900' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}`}
        data-testid={`nav-${item.label.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`}
      >
        {active && <span className="absolute inset-y-1.5 left-0 w-[3px] rounded-r-full bg-emerald-600" aria-hidden="true" />}
        <Icon className={`h-[18px] w-[18px] shrink-0 ${active ? 'text-emerald-700' : 'text-slate-400 group-hover/nav:text-slate-600'}`} />
        <span className="flex-1 truncate">{item.label}</span>
        {badge > 0 && <span className="min-w-[20px] rounded-full bg-red-500 px-1.5 text-center text-[11px] font-semibold leading-5 text-white">{badge > 99 ? '99+' : badge}</span>}
      </Link>
      {onPin && (
        <button
          type="button"
          onClick={() => onPin(item.href)}
          aria-label={pinned ? `Unpin ${item.label}` : `Pin ${item.label} to the top`}
          title={pinned ? 'Unpin' : 'Pin to the top'}
          className={`absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-1 transition-opacity focus:opacity-100 ${pinned ? 'text-amber-500 opacity-0 group-hover/nav:opacity-100' : 'text-slate-300 opacity-0 hover:text-amber-500 group-hover/nav:opacity-100'} [@media(hover:none)]:opacity-60`}
          data-testid={`pin-${item.href.replace(/[^a-z0-9]+/gi, '-')}`}
        >
          <Star className="h-3.5 w-3.5" fill={pinned ? 'currentColor' : 'none'} />
        </button>
      )}
    </div>
  );
}

function SidebarContent({ sections, active, stats, user, onNavigate, onLogout, onClose }) {
  const [query, setQuery] = useState('');
  const pinKey = `${PINS_KEY}.${user?.id || 'me'}`;
  const [pins, setPins] = useState(() => readStore(pinKey, null) || defaultPins(user?.role));
  const all = useMemo(() => sections.flatMap((s) => s.items), [sections]);
  const pinnedItems = pins.map((h) => all.find((i) => i.href === h)).filter(Boolean);
  const togglePin = (href) => setPins((p) => { const n = p.includes(href) ? p.filter((x) => x !== href) : [...p, href].slice(-8); writeStore(pinKey, n); return n; });
  const activeSection = sections.find((s) => s.items.some((i) => i.href === active))?.id;
  const [open, setOpen] = useState(() => (activeSection && activeSection !== 'home' ? activeSection : null));
  useEffect(() => { if (activeSection && activeSection !== 'home') setOpen(activeSection); }, [activeSection]);
  const q = query.trim().toLowerCase();
  const results = q ? sections.flatMap((s) => s.items.filter((i) => `${i.label} ${i.keywords || ''} ${s.label} ${i.help?.what || ''}`.toLowerCase().includes(q)).map((i) => ({ ...i, section: s.label }))) : null;
  const badgeOf = (i) => (i.badge ? stats?.[i.badge] || 0 : 0);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-3 border-b border-slate-200 px-4 py-3">
        <Link to="/dashboard" onClick={onNavigate} className="shrink-0"><img src={LOGO_URL} alt="Sensoper Controls & Renewables" className="h-11 w-auto object-contain" /></Link>
        {onClose && <button type="button" className="ml-auto rounded-md p-1.5 text-slate-500 hover:bg-slate-100" onClick={onClose} aria-label="Close menu" data-testid="mobile-menu-close"><X className="h-5 w-5" /></button>}
      </div>

      <div className="px-3 pt-3">
        <label className="relative block">
          <span className="sr-only">Find a page</span>
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            id="nav-search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Find a page…"
            className="h-9 w-full rounded-lg border border-slate-200 bg-slate-50 pl-9 pr-3 text-sm outline-none placeholder:text-slate-400 focus:border-emerald-400 focus:bg-white focus:ring-2 focus:ring-emerald-100"
            data-testid="nav-search"
          />
        </label>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 py-3" aria-label="Main menu">
        {results ? (
          <div className="space-y-0.5">
            {results.length === 0 && <p className="px-3 py-6 text-center text-sm text-slate-400">No page matches “{query}”.</p>}
            {results.map((i) => (
              <div key={i.href}>
                <NavLink item={i} active={i.href === active} badge={badgeOf(i)} onNavigate={() => { setQuery(''); onNavigate?.(); }} pinned={pins.includes(i.href)} onPin={togglePin} />
                <p className="-mt-1 pb-1 pl-[42px] text-[11px] text-slate-400">{i.section}</p>
              </div>
            ))}
          </div>
        ) : (
          <div className="space-y-3">
            {sections.filter((s) => s.id === 'home').map((s) => (
              <div key={s.id} className="space-y-0.5">{s.items.map((i) => <NavLink key={i.href} item={i} active={i.href === active} onNavigate={onNavigate} />)}</div>
            ))}

            <div data-testid="nav-pinned">
              <p className="flex items-center gap-1.5 px-3 pb-1 text-xs font-medium text-slate-500"><Star className="h-3.5 w-3.5 text-amber-500" fill="currentColor" />Pinned</p>
              {pinnedItems.length === 0
                ? <p className="px-3 py-1 text-xs text-slate-400">Point at any page below and tap the star to keep it here.</p>
                : <div className="space-y-0.5">{pinnedItems.map((i) => <NavLink key={`pin-${i.href}`} item={i} active={i.href === active} badge={badgeOf(i)} onNavigate={onNavigate} pinned onPin={togglePin} />)}</div>}
            </div>

            <div className="space-y-0.5 border-t border-slate-100 pt-3">
              {sections.filter((s) => s.id !== 'home').map((s) => {
                const isOpen = open === s.id;
                const SIcon = s.icon || LayoutGrid;
                const sectionBadges = s.items.reduce((n, i) => n + badgeOf(i), 0);
                const here = s.id === activeSection;
                return (
                  <div key={s.id}>
                    <button
                      type="button"
                      onClick={() => setOpen(isOpen ? null : s.id)}
                      className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors ${isOpen ? 'font-medium text-slate-900' : here ? 'font-medium text-emerald-800' : 'text-slate-700 hover:bg-slate-100'}`}
                      aria-expanded={isOpen}
                      data-testid={`nav-section-${s.id}`}
                    >
                      <SIcon className={`h-[18px] w-[18px] shrink-0 ${isOpen || here ? 'text-emerald-700' : 'text-slate-500'}`} />
                      <span className="flex-1 text-left">{s.label}</span>
                      {!isOpen && sectionBadges > 0 && <span className="min-w-[18px] rounded-full bg-red-500 px-1 text-center text-[10px] font-semibold leading-[18px] text-white">{sectionBadges > 99 ? '99+' : sectionBadges}</span>}
                      <ChevronDown className={`h-4 w-4 text-slate-400 transition-transform ${isOpen ? '' : '-rotate-90'}`} />
                    </button>
                    {isOpen && (
                      <div className="mb-2 ml-[21px] border-l border-slate-200 pl-2" data-testid={`nav-group-${s.id}`}>
                        {s.blurb && <p className="px-3 pb-1 pt-0.5 text-[11px] text-slate-400">{s.blurb}</p>}
                        <div className="space-y-0.5">
                          {s.items.map((i) => <NavLink key={i.href} item={i} active={i.href === active} badge={badgeOf(i)} onNavigate={onNavigate} pinned={pins.includes(i.href)} onPin={togglePin} />)}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </nav>

      <div className="border-t border-slate-200 px-3 py-3">
        <div className="flex items-center gap-3 px-2 py-1.5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-emerald-100 text-sm font-semibold text-emerald-700">{user?.name?.charAt(0).toUpperCase()}</div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-slate-900">{user?.name}</p>
            <p className="text-[11px] capitalize text-slate-500">{user?.role}</p>
          </div>
          <button type="button" onClick={onLogout} className="rounded-md p-2 text-slate-400 hover:bg-red-50 hover:text-red-600" aria-label="Sign out" title="Sign out" data-testid="logout-btn"><LogOut className="h-4 w-4" /></button>
        </div>
      </div>
    </div>
  );
}

function HelpPanel({ open, onOpenChange, info }) {
  const help = info?.help;
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-md" data-testid="help-panel">
        <SheetHeader className="text-left">
          <p className="text-xs font-medium text-emerald-700">{info?.section || 'Help'}</p>
          <SheetTitle className="font-['Outfit'] text-xl">{info?.label}</SheetTitle>
          <SheetDescription className="text-[15px] leading-relaxed text-slate-600">{help?.what || 'Help for this screen is coming soon.'}</SheetDescription>
        </SheetHeader>
        {help?.steps?.length > 0 && (
          <div className="mt-6">
            <h3 className="mb-3 text-sm font-semibold text-slate-900">How to use it</h3>
            <ol className="space-y-3">
              {help.steps.map((s, i) => (
                <li key={s} className="flex gap-3 text-sm leading-relaxed text-slate-700">
                  <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-900 text-xs font-semibold text-white">{i + 1}</span>
                  <span className="pt-0.5">{s}</span>
                </li>
              ))}
            </ol>
          </div>
        )}
        {help?.tip && (
          <div className="mt-6 flex gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            <Lightbulb className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" /><p>{help.tip}</p>
          </div>
        )}
        <div className="mt-8 border-t border-slate-200 pt-4 text-xs leading-relaxed text-slate-500">
          Looking for another screen? Press <b>{MOD}+K</b> to search everything, or use <b>Find a page</b> at the top of the menu.
          Press <b>?</b> for every keyboard shortcut.
        </div>
      </SheetContent>
    </Sheet>
  );
}

function NotificationBell({ alertInfo, onRefresh }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (!e.target.closest?.('[data-alert-panel-root]')) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);
  return (
    <div className="relative" data-alert-panel-root data-testid="notification-bell-wrapper">
      <button type="button" onClick={() => setOpen((v) => !v)} className="relative rounded-full p-2 text-slate-600 transition-colors hover:bg-slate-100" data-testid="notification-bell-btn" aria-label="Alerts and notifications">
        <Bell className="h-5 w-5" />
        {alertInfo?.total_alerts > 0 && <span className="absolute -right-0.5 -top-0.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white" data-testid="notification-count">{alertInfo.total_alerts > 99 ? '99+' : alertInfo.total_alerts}</span>}
      </button>
      {open && (
        <div className="fixed inset-x-3 top-16 z-50 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-2 sm:w-96" data-testid="notification-panel">
          <div className="border-b border-slate-100 px-4 py-3">
            <p className="flex items-center gap-1.5 text-sm font-semibold text-slate-900"><AlertTriangle className="h-4 w-4 text-red-500" />Alerts & notifications</p>
            <p className="text-xs text-slate-500">{alertInfo?.ownOnly ? `${alertInfo?.total_alerts || 0} for you` : <>{alertInfo?.total_alerts || 0} active, money at risk ₹{(alertInfo?.total_leakage || 0).toLocaleString('en-IN')}</>}</p>
          </div>
          <div className="max-h-[60vh] overflow-y-auto">
            {alertInfo?.notifications?.length > 0 && (
              <ul className="divide-y divide-slate-100 border-b border-slate-200 bg-amber-50/40" data-testid="notification-inapp-list">
                {alertInfo.notifications.map((n) => (
                  <li key={n.id} className="flex items-start gap-2 px-4 py-2.5" data-testid={`inapp-notification-${n.id}`}>
                    <div className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.kind === 'vault_rotation' ? 'bg-red-500' : 'bg-sky-500'}`} />
                    <Link to={n.link} onClick={() => setOpen(false)} className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-slate-900">{n.title}</p>
                      <p className="truncate text-xs text-slate-500">{n.message}</p>
                    </Link>
                    <button type="button" onClick={async (e) => { e.stopPropagation(); try { await notificationsAPI.dismiss(n.id); onRefresh(); } catch { /* ignore */ } }} className="shrink-0 text-[11px] text-slate-400 hover:text-slate-700" data-testid={`inapp-dismiss-${n.id}`}>Dismiss</button>
                  </li>
                ))}
              </ul>
            )}
            {alertInfo?.top_risks?.length > 0 ? (
              <ul className="divide-y divide-slate-100">
                {alertInfo.top_risks.slice(0, 6).map((r) => (
                  <li key={r.id}>
                    <Link to={`/dashboard/projects/${r.id}`} onClick={() => setOpen(false)} className="flex items-start gap-3 px-4 py-3 hover:bg-slate-50" data-testid={`notification-item-${r.id}`}>
                      <div className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${r.risk_level === 'High' ? 'bg-red-500' : r.risk_level === 'Medium' ? 'bg-amber-500' : 'bg-slate-400'}`} />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium text-slate-900">{r.customer || 'Unnamed'}</p>
                        <p className="truncate text-xs text-slate-500">{r.ref}, {r.alert_count} alert{r.alert_count !== 1 ? 's' : ''}</p>
                      </div>
                      <Badge variant="outline" className={`shrink-0 text-[10px] ${r.risk_level === 'High' ? 'border-red-300 bg-red-50 text-red-700' : r.risk_level === 'Medium' ? 'border-amber-300 bg-amber-50 text-amber-700' : 'border-slate-200 text-slate-600'}`}>{r.risk_level}</Badge>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : alertInfo?.ownOnly ? (
              !alertInfo?.notifications?.length && <div className="py-10 text-center"><p className="text-sm font-medium text-slate-600">All clear</p><p className="text-xs text-slate-400">Nothing new for you.</p></div>
            ) : (
              <div className="py-10 text-center"><p className="text-sm font-medium text-slate-600">All clear</p><p className="text-xs text-slate-400">No projects are losing money right now.</p></div>
            )}
          </div>
          {!alertInfo?.ownOnly && <Link to="/dashboard/alerts" onClick={() => setOpen(false)} className="block border-t border-slate-100 bg-slate-50 px-4 py-2.5 text-center text-xs font-medium text-emerald-700 hover:bg-emerald-50" data-testid="notification-view-all">See all profit alerts →</Link>}
        </div>
      )}
    </div>
  );
}

export default function DashboardLayout({ children }) {
  const { user, logout, perms, can: allowed } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [stats, setStats] = useState(null);
  const [alertInfo, setAlertInfo] = useState(null);
  const [nudge, setNudge] = useState(() => !readStore(HELP_SEEN_KEY, false));
  const seesAlerts = allowed('module_alerts');
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [keysOpen, setKeysOpen] = useState(false);
  const [newLeadOpen, setNewLeadOpen] = useState(false);

  const fetchStats = useCallback(async () => { try { setStats((await dashboardAPI.getStats()).data); } catch { /* the menu works without counts */ } }, []);
  const fetchAlerts = useCallback(async () => {
    try {
      if (seesAlerts) { setAlertInfo((await alertsAPI.getDashboard()).data); return; }
      // everyone else still gets their own notes (covers, interviews, calendar events…)
      const r = (await notificationsAPI.list()).data;
      const rows = (r.rows || []).filter((n) => n.status === 'pending').slice(0, 8);
      setAlertInfo({ total_alerts: rows.length, notifications: rows.map((n) => ({ ...n, link: n.link || '/dashboard' })), top_risks: [], total_leakage: 0, ownOnly: true });
    } catch { /* optional */ }
  }, [seesAlerts]);
  useEffect(() => { fetchStats(); fetchAlerts(); }, [fetchStats, fetchAlerts]);
  useLiveRefresh(['projects', 'approvals', 'inventory', 'purchases', 'amc', 'action-requests', 'hr', 'calendar', 'loans', 'brands', 'crm', 'public', 'whatsapp'], () => { fetchStats(); fetchAlerts(); }, { enabled: !!user });
  useEffect(() => { window.addEventListener('sensoper:leads-changed', fetchStats); return () => window.removeEventListener('sensoper:leads-changed', fetchStats); }, [fetchStats]);
  useEffect(() => { setDrawerOpen(false); window.scrollTo?.(0, 0); }, [location.pathname]);
  // a WhatsApp button anywhere opens the chat here when the company's number is linked (lib/whatsapp.js); links marked data-device never do
  useEffect(() => { setWhatsAppNavigate(navigate); loadWhatsApp(); }, [navigate]);
  useEffect(() => {
    const onClick = (e) => { const a = e.target.closest?.('a[href^="https://wa.me/"]'); if (a && a.dataset.device === undefined && !e.ctrlKey && !e.metaKey && openWhatsApp(a.href, {}, true)) e.preventDefault(); };
    document.addEventListener('click', onClick, true);
    return () => document.removeEventListener('click', onClick, true);
  }, []);

  const sections = useMemo(() => NAV_SECTIONS
    .map((s) => ({ ...s, items: s.items.filter((i) => canSee(i, user?.role, perms, user?.location_ids)) }))
    .filter((s) => s.items.length > 0), [user?.role, user?.location_ids, perms]);
  const visible = useMemo(() => sections.flatMap((s) => s.items), [sections]);
  const active = activeHref(location.pathname, visible);
  const info = routeInfo(location.pathname);
  const can = (href) => visible.some((i) => i.href === href);

  const handleLogout = async () => {
    if ('serviceWorker' in navigator && navigator.serviceWorker.controller) {
      try { navigator.serviceWorker.controller.postMessage({ type: 'CLEAR_CACHE' }); } catch { /* ignore */ }
    }
    await logout();
    navigate('/login');
  };
  const openHelp = () => { setHelpOpen(true); if (nudge) { setNudge(false); writeStore(HELP_SEEN_KEY, true); } };

  // ── keyboard: Ctrl+K search, N new lead, Q new quotation, G + letter to go somewhere, / search box, ? shortcuts ──
  const canLead = allowed('module_leads', 'create');
  const canQuote = allowed('module_material_quotes', 'create');
  const newLead = useCallback(() => {
    if (location.pathname === '/dashboard/leads') navigate('/dashboard/leads?new=1');
    else setNewLeadOpen(true);
  }, [location.pathname, navigate]);
  const goKeys = useMemo(() => Object.fromEntries(GO_TO.map(([k, href]) => [href, k])), []);
  const paletteActions = useMemo(() => [
    canLead && { id: 'lead', label: 'New lead', sub: 'Someone called, walked in or messaged', icon: UserPlus, keys: ['N'], keywords: 'add enquiry customer crm', run: newLead },
    canQuote && { id: 'quote', label: 'New material quotation', sub: 'Itemised quote with GST and a PDF', icon: FileSpreadsheet, keys: ['Q'], keywords: 'quote estimate price', run: () => navigate('/dashboard/quotations/new') },
    can('/dashboard/projects/new') && { id: 'project', label: 'New project (site visit)', icon: FolderPlus, keywords: 'site visit solar install', run: () => navigate('/dashboard/projects/new') },
    { id: 'keys', label: 'Keyboard shortcuts', icon: Keyboard, keys: ['?'], keywords: 'help keys hotkeys', run: () => setKeysOpen(true) },
  ].filter(Boolean), [canLead, canQuote, newLead, navigate, visible]);   // eslint-disable-line react-hooks/exhaustive-deps
  const palettePages = useMemo(() => sections.flatMap((s) => s.items.map((i) => ({ ...i, section: s.label, keys: goKeys[i.href] ? ['G', goKeys[i.href].toUpperCase()] : undefined }))), [sections, goKeys]);
  useHotkeys([
    { keys: 'mod+k', inInput: true, inDialog: true, run: () => setPaletteOpen((v) => !v) },
    { keys: '?', run: () => setKeysOpen(true) },
    { keys: '/', run: () => { const el = document.querySelector('[data-shortcut="search"]'); if (el) el.focus(); else setPaletteOpen(true); } },
    { keys: 'n', when: () => canLead, run: newLead },
    { keys: 'q', when: () => canQuote, run: () => navigate('/dashboard/quotations/new') },
    ...GO_TO.map(([k, href]) => ({ keys: `g ${k}`, when: () => can(href), run: () => navigate(href) })),
  ], [canLead, canQuote, newLead, visible]);

  const sidebarProps = { sections, active, stats, user, onLogout: handleLogout };
  const bottomItems = [
    { href: '/dashboard', label: 'Home', icon: Home },
    { href: '/dashboard/leads', label: 'Leads', icon: Contact, badge: stats?.leads_due },
    { href: '/dashboard/projects', label: 'Projects', icon: FolderKanban },
    { href: '/dashboard/projects/new', label: 'New', icon: Plus, primary: true },
    { href: '/dashboard/daily-report', label: 'Report', icon: CalendarCheck },
  ].filter((i) => can(i.href));

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-64 border-r border-slate-200 bg-white lg:block" data-testid="sidebar">
        <SidebarContent {...sidebarProps} />
      </aside>

      {/* Phone / tablet drawer */}
      {drawerOpen && <div className="fixed inset-0 z-50 bg-slate-900/40 lg:hidden" onClick={() => setDrawerOpen(false)} aria-hidden="true" />}
      <aside className={`fixed inset-y-0 left-0 z-50 w-[86%] max-w-xs bg-white shadow-xl transition-transform duration-200 lg:hidden ${drawerOpen ? 'translate-x-0' : '-translate-x-full'}`} aria-hidden={!drawerOpen} data-testid="mobile-drawer">
        {drawerOpen && <SidebarContent {...sidebarProps} onNavigate={() => setDrawerOpen(false)} onClose={() => setDrawerOpen(false)} />}
      </aside>

      <div className="lg:pl-64">
        <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/90 backdrop-blur-md" style={{ paddingTop: 'env(safe-area-inset-top, 0px)' }}>
          <div className="flex h-14 items-center gap-2 px-3 sm:px-6">
            <button type="button" className="-ml-1 rounded-md p-2 text-slate-600 hover:bg-slate-100 lg:hidden" onClick={() => setDrawerOpen(true)} aria-label="Open menu" data-testid="mobile-menu-btn"><Menu className="h-5 w-5" /></button>
            <div className="flex min-w-0 flex-1 items-baseline gap-2 leading-tight" data-testid="page-crumb">
              {info?.section && info.section !== info.label && <><span className="hidden shrink-0 text-sm text-slate-500 sm:inline">{info.section}</span><span className="hidden text-slate-300 sm:inline" aria-hidden="true">/</span></>}
              <p className="truncate font-['Outfit'] text-base font-semibold text-slate-900 sm:text-[15px]" data-testid="page-title">{info?.label}</p>
            </div>
            <button type="button" onClick={() => setPaletteOpen(true)} className="hidden h-9 items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 pl-2.5 pr-1.5 text-sm text-slate-500 transition-colors hover:border-slate-300 hover:bg-white md:flex" data-testid="open-palette" aria-label={`Search everything (${MOD}+K)`}>
              <Search className="h-4 w-4" /><span className="pr-6">Search…</span><kbd className="rounded border border-slate-200 bg-white px-1.5 text-[10px] font-medium">{MOD} K</kbd>
            </button>
            <button type="button" onClick={() => setPaletteOpen(true)} className="rounded-full p-2 text-slate-600 hover:bg-slate-100 md:hidden" aria-label="Search everything" data-testid="open-palette-mobile"><Search className="h-5 w-5" /></button>
            <div className="relative">
              <Button variant="ghost" size="sm" onClick={openHelp} className="gap-1.5 px-2.5 text-slate-600" data-testid="help-btn" aria-label="Help for this screen">
                <HelpCircle className="h-5 w-5" /><span className="hidden sm:inline">Help</span>
              </Button>
              {nudge && (
                // the tip sits over the page's own top-right buttons (New, Export…): let clicks through, except on "Got it"
                <div className="pointer-events-none absolute right-0 top-full z-40 mt-2 w-56 rounded-lg bg-slate-900 p-3 text-xs leading-relaxed text-white shadow-lg" role="note" data-testid="help-nudge">
                  New here? Every screen has a Help button explaining what it's for.
                  <button type="button" onClick={() => { setNudge(false); writeStore(HELP_SEEN_KEY, true); }} className="pointer-events-auto mt-2 block font-semibold text-emerald-300">Got it</button>
                </div>
              )}
            </div>
            <NotificationBell alertInfo={alertInfo} onRefresh={fetchAlerts} />
            {can('/dashboard/projects/new') && !['/dashboard/projects', '/dashboard/projects/new'].includes(location.pathname) && (
              <Link to="/dashboard/projects/new" className="hidden sm:block">
                <Button size="sm" className="h-9 gap-1.5 px-3.5" data-testid="new-project-btn"><Plus className="h-4 w-4" />New project</Button>
              </Link>
            )}
          </div>
        </header>

        {user?.must_reset_password && location.pathname !== '/dashboard/security' && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900 sm:px-6" data-testid="must-reset-banner">
            <KeyRound className="h-4 w-4 shrink-0" />
            <span className="flex-1">Your password needs to be changed.</span>
            <Link to="/dashboard/security" className="font-semibold underline underline-offset-2">Change it now</Link>
          </div>
        )}

        <main className="pb-24 lg:pb-8">{children}</main>
      </div>

      {/* Phone bottom bar */}
      <nav className="fixed inset-x-0 bottom-0 z-30 border-t border-slate-200 bg-white/95 backdrop-blur lg:hidden" style={{ paddingBottom: 'env(safe-area-inset-bottom, 0px)' }} aria-label="Quick menu" data-testid="bottom-bar">
        <div className="mx-auto flex max-w-lg items-stretch justify-around">
          {bottomItems.map((i) => {
            const on = i.href === active;
            if (i.primary) {
              return (
                <Link key={i.href} to={i.href} className="flex flex-1 flex-col items-center justify-center py-1.5" aria-label="New project" data-testid="bottom-new">
                  <span className="flex h-11 w-11 items-center justify-center rounded-full bg-emerald-600 text-white shadow-md shadow-emerald-600/30"><Plus className="h-6 w-6" /></span>
                </Link>
              );
            }
            return (
              <Link key={i.href} to={i.href} className={`relative flex flex-1 flex-col items-center gap-0.5 py-2 text-[11px] font-medium ${on ? 'text-emerald-700' : 'text-slate-500'}`} aria-current={on ? 'page' : undefined} data-testid={`bottom-${i.label.toLowerCase()}`}>
                <i.icon className="h-5 w-5" />{i.label}
                {i.badge > 0 && <span className="absolute right-[calc(50%-18px)] top-1 min-w-[16px] rounded-full bg-red-500 px-1 text-center text-[10px] font-semibold leading-4 text-white">{i.badge > 99 ? '99+' : i.badge}</span>}
              </Link>
            );
          })}
          <button type="button" onClick={() => setDrawerOpen(true)} className="flex flex-1 flex-col items-center gap-0.5 py-2 text-[11px] font-medium text-slate-500" data-testid="bottom-menu">
            <LayoutGrid className="h-5 w-5" />Menu
          </button>
        </div>
      </nav>

      <HelpPanel open={helpOpen} onOpenChange={setHelpOpen} info={info} />
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} pages={palettePages} actions={paletteActions} />
      <ShortcutsHelp open={keysOpen} onOpenChange={setKeysOpen} />
      {canLead && <NewLeadDialog open={newLeadOpen} onOpenChange={setNewLeadOpen} />}
    </div>
  );
}
