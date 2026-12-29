/* Maintenance contracts (AMC): what runs, the visits, who to offer one to, the quotations and the report. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { FileSignature, MoreHorizontal, Plus, Search, ShieldCheck } from 'lucide-react';
import { toast } from 'sonner';
import { amcAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../components/ui/dropdown-menu';
import { Card, Chip, Empty, Loading, PageHeader, PillTabs, box, errText, fmtDate } from '../components/kit/PageBits';
import { LocationScopeSelect, useLocationScope } from '../components/LocationScope';
import { money } from '../components/accounts/bits';
import { plantOf, stateOf, useAmcBrand } from '../components/amc/amcCommon';
import AmcOverview from '../components/amc/AmcOverview';
import ContractForm from '../components/amc/ContractForm';
import ContractSheet from '../components/amc/ContractSheet';
import QuoteBuilder from '../components/amc/QuoteBuilder';
import VisitsTab from '../components/amc/VisitsTab';
import { OffersTab, QuotesTab } from '../components/amc/AmcTabs';
import AmcReportTab from '../components/amc/AmcReportTab';
import { AmcSettingsSheet } from '../components/amc/AmcSettings';

const TABS = ['overview', 'contracts', 'visits', 'offers', 'quotes', 'report'];
const live = (c) => ['active', 'upcoming'].includes(c.status);
const SHOW = {
  live: ['Running now', live], active: ['Running now', live], ending: ['Ending in 60 days', (c) => c.status === 'active' && !c.renewed && c.days_left <= 60], expired: ['Ended, not renewed', (c) => c.status === 'expired'], owing: ['Money to collect', (c) => c.outstanding > 0],
  noprice: ['No price', (c) => live(c) && !(c.value > 0)], renewed: ['Renewed', (c) => c.renewed], cancelled: ['Cancelled', (c) => c.status === 'cancelled'], all: ['All', () => true],
};

export default function AMCDashboard() {
  const { isAdmin, isManager, can } = useAuth();
  const manager = isAdmin || isManager, canEdit = manager || can('module_amc', 'edit'), canMake = canEdit && can('module_amc', 'create');
  const scope = useLocationScope('amc_location_scope');
  const { brand, reload: reloadBrand } = useAmcBrand();
  const [sp, setSp] = useSearchParams();
  const tab = TABS.includes(sp.get('tab')) ? sp.get('tab') : 'overview', open = sp.get('contract') || '', show = SHOW[sp.get('show')] ? sp.get('show') : 'live';
  const [d, setD] = useState(null);
  const [contracts, setContracts] = useState([]);
  const [offers, setOffers] = useState(0);
  const [find, setFind] = useState('');
  const [tick, setTick] = useState(0);
  const [quote, setQuote] = useState(null);          // null, or what the quotation starts from
  const [form, setForm] = useState(null);
  const [settings, setSettings] = useState(false);
  const go = useCallback((patch) => setSp((p) => { const n = new URLSearchParams(p); Object.entries(patch).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); return n; }, { replace: true }), [setSp]);
  const goTab = (to) => { const [t, s] = to.split(':'); go({ tab: t, show: s || '' }); };
  const load = useCallback(async () => {
    if (!scope.ready) return;
    const loc = scope.locationId ? { location_id: scope.locationId } : {};
    try { const [a, b, o] = await Promise.all([amcAPI.dashboard(loc), amcAPI.list(loc), amcAPI.offers({ include_upcoming: true }).catch(() => ({ data: { due: 0, soon: 0 } }))]); setD(a.data); setContracts(b.data || []); setOffers((o.data.due || 0) + (o.data.soon || 0)); }
    catch (e) { toast.error(errText(e, 'Could not load the contracts')); setD((x) => x || {}); }
  }, [scope.ready, scope.locationId]);
  useEffect(() => { load(); }, [load]);
  const changed = useCallback(() => { load(); setTick((x) => x + 1); }, [load]);
  useLiveRefresh(['amc', 'projects', 'money'], changed);
  const shown = useMemo(() => { const q = find.trim().toLowerCase(); return contracts.filter(q ? (c) => `${c.customer_name} ${c.contact || ''} ${c.contract_number} ${c.district || ''}`.toLowerCase().includes(q) : SHOW[show][1]); }, [contracts, show, find]);
  if (!d) return <Loading />;
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="amc-page">
      <PageHeader icon={ShieldCheck} title="Maintenance (AMC)">
        {scope.locations.length > 1 && <div className="w-full sm:w-44"><LocationScopeSelect scope={scope} testIdPrefix="amc-location" className="h-11" /></div>}
        {canEdit && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setQuote({})} data-testid="amc-new-quote"><FileSignature className="mr-1.5 h-4 w-4" />New quotation</Button>}
        {canMake && <Button variant="outline" className="h-11" onClick={() => setForm({})} data-testid="add-amc-btn"><Plus className="mr-1.5 h-4 w-4" />Contract</Button>}
        {isAdmin && <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" className="h-11 px-3" aria-label="More" data-testid="amc-more-btn"><MoreHorizontal className="h-4 w-4" /></Button></DropdownMenuTrigger><DropdownMenuContent align="end"><DropdownMenuItem onSelect={() => setSettings(true)} data-testid="amc-settings-btn">Plans, prices and company</DropdownMenuItem></DropdownMenuContent></DropdownMenu>}
      </PageHeader>
      <PillTabs tabs={[['overview', 'Overview'], ['contracts', 'Contracts'], ['visits', 'Visits', d.overdue_visits], ['offers', 'Offers', offers], ['quotes', 'Quotations'], ['report', 'Report']]} value={tab} onChange={(t) => go({ tab: t, show: '' })} label="Maintenance" testid="amc-tab" />
      {tab === 'overview' && <AmcOverview d={d} contracts={contracts} offers={offers} onTab={goTab} />}
      {tab === 'contracts' && <Card className="!p-0" testid="amc-contracts-tab">
        <div className="flex gap-2 border-b border-slate-100 p-3"><div className="relative min-w-0 flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Name, phone or number" aria-label="Find a contract" className={box('pl-9')} data-testid="amc-search" /></div>
          <select value={show === 'active' ? 'live' : show} onChange={(e) => go({ show: e.target.value })} aria-label="Which contracts" className={box('w-auto max-w-[11rem] pr-8')} data-testid="amc-status-filter">{Object.entries(SHOW).filter(([k]) => k !== 'active').map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select></div>
        {shown.length ? <ul className="divide-y divide-slate-100">{shown.map((c) => { const [l, tone] = stateOf(c); return (
          <li key={c.id}><button type="button" onClick={() => go({ contract: c.id })} className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`amc-row-${c.id}`}>
            <span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-900">{c.customer_name}<Chip tone={tone}>{l}</Chip></span><span className="block text-xs text-slate-500">{[c.contract_number, plantOf(c), c.plan_name, c.district].filter(Boolean).join(', ')}</span><span className="block text-xs text-slate-500">{[c.status === 'cancelled' ? null : `${c.status === 'expired' || c.status === 'renewed' ? 'Ended' : 'Ends'} ${fmtDate(c.end_date)}`, live(c) ? (c.next_visit_date ? `next visit ${fmtDate(c.next_visit_date, { day: 'numeric', month: 'short' })}` : c.visits_remaining > 0 ? `${c.visits_remaining} visits to plan` : 'visits done') : null].filter(Boolean).join(', ')}</span></span>
            <span className="shrink-0 text-right">{c.value > 0 ? <span className="block text-sm font-semibold tabular-nums text-slate-900">{money(Math.round(c.value))}</span> : <span className="block text-sm text-amber-800">No price</span>}{c.outstanding > 0 && <span className="block text-xs text-rose-700">{money(c.outstanding)} due</span>}</span></button></li>); })}</ul>
          : <div className="p-4"><Empty icon={ShieldCheck} title={find ? `No contract matches “${find}”` : contracts.length ? 'None of the contracts are like that' : 'No contracts yet'} text={contracts.length ? undefined : 'Make a quotation first, or enter a contract you already have.'} /></div>}
      </Card>}
      {tab === 'visits' && <VisitsTab canEdit={canEdit} manager={manager} onOpen={(id) => go({ contract: id })} onChanged={load} />}
      {tab === 'offers' && <OffersTab canEdit={canEdit} manager={canMake} onQuote={setQuote} onContract={setForm} />}
      {tab === 'quotes' && <QuotesTab brand={brand} canEdit={canEdit} reloadKey={tick} onChanged={load} onOpen={(id) => go({ contract: id })} />}
      {tab === 'report' && <AmcReportTab />}

      <ContractSheet id={open} canEdit={canEdit} manager={manager} admin={isAdmin} onClose={() => go({ contract: '' })} onOpen={(id) => go({ contract: id })} onChanged={load} />
      <ContractForm open={!!form} start={form} covered={contracts.filter(live).map((c) => c.project_id).filter(Boolean)} onClose={() => setForm(null)} onDone={(id) => { changed(); go({ contract: id }); }} />
      <QuoteBuilder open={!!quote} onOpenChange={(o) => !o && setQuote(null)} prefill={quote?.source_id ? quote : null} onSaved={() => { changed(); go({ tab: 'quotes', show: '' }); }} />
      {isAdmin && <AmcSettingsSheet open={settings} onOpenChange={setSettings} onSaved={() => { changed(); reloadBrand(); }} />}
    </div>
  );
}
