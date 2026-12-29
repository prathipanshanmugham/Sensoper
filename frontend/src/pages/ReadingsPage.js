/* Generation readings: does each finished plant make the units it should? */
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Activity, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { readingsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Card, Chip, Empty, Loading, PageHeader, Tile, Tiles, errText } from '../components/kit/PageBits';
import { MonthForm, STATE, SiteForm, SiteSheet, monthName, units } from '../components/readings/ReadingParts';

const SHOW = { '': (r) => r.status !== 'completed', missing: (r) => !!r.missing_month, low: (r) => r.low && r.status !== 'completed', done: (r) => r.status === 'completed' };

export default function ReadingsPage() {
  const { can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const show = SHOW[sp.get('show')] ? sp.get('show') : '', openId = sp.get('site') || '';
  const [rows, setRows] = useState(null);
  const [form, setForm] = useState(null);          // {} new, {site} change
  const [month, setMonth] = useState(null);
  const go = (patch) => setSp((p) => { const n = new URLSearchParams(p); Object.entries(patch).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); return n; }, { replace: true });
  const load = useCallback(() => readingsAPI.list().then((r) => setRows(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the readings')); setRows((x) => x || []); }), []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['readings'], load);
  if (!rows) return <Loading />;
  const count = (k) => rows.filter(SHOW[k]).length, shown = rows.filter(SHOW[show]), open = rows.find((r) => r.id === openId), canEdit = can('module_readings', 'edit');
  const add = can('module_readings', 'create') && <Button className="h-11 flex-1 bg-emerald-600 text-white hover:bg-emerald-700 sm:flex-none" onClick={() => setForm({})} data-testid="new-reading-btn"><Plus className="mr-1.5 h-4 w-4" />Watch a plant</Button>;
  return (
    <div className="mx-auto max-w-4xl space-y-4 px-4 py-5" data-testid="readings-page">
      <PageHeader icon={Activity} title="Generation readings">{rows.length > 0 && add}</PageHeader>
      {rows.length === 0 ? <Empty icon={Activity} title="No plant is being watched" text="After handover, enter the units a plant makes each month. One that makes too little shows up here before the customer calls.">{add}</Empty> : <>
        <Tiles>
          <Tile label="Watching" value={count('')} onClick={() => go({ show: '' })} testid="readings-active" />
          <Tile label="Reading missing" value={count('missing')} sub="For last month" tone={count('missing') ? 'warn' : undefined} onClick={() => go({ show: 'missing' })} testid="readings-missing" />
          <Tile label="Making too little" value={count('low')} sub="Under 75% of expected" tone={count('low') ? 'bad' : undefined} onClick={() => go({ show: 'low' })} testid="readings-low" />
          <Tile label="Finished" value={count('done')} onClick={() => go({ show: 'done' })} testid="readings-done" />
        </Tiles>
        {shown.length === 0 ? <Empty icon={Activity} title="Nothing here" /> : <Card className="!p-0"><ul className="divide-y divide-slate-100" data-testid="readings-list">{shown.map((r) => <li key={r.id}><button type="button" onClick={() => go({ site: r.id })} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`reading-row-${r.id}`}>
          <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{r.site_name}</span><span className="block text-xs text-slate-500">{[r.site_ref, r.system_kw && `${r.system_kw} kW`, r.status === 'overdue' && 'time is up'].filter(Boolean).join(', ')}</span></span>
          <span className="shrink-0 text-right">{r.last ? <><span className="block text-sm tabular-nums text-slate-900">{units(r.last.kwh)}</span><span className={`text-xs ${r.low ? 'text-rose-700' : 'text-slate-500'}`}>{monthName(String(r.last.date).slice(0, 7))}{r.last.percent != null ? `, ${r.last.percent}%` : ''}</span></> : <Chip tone={r.missing_month ? 'amber' : STATE[r.status][1]}>{r.missing_month ? 'No reading yet' : STATE[r.status][0]}</Chip>}</span></button></li>)}</ul></Card>}
      </>}
      <SiteSheet site={open} canEdit={canEdit} canDelete={can('module_readings', 'delete')} onClose={() => go({ site: '' })} onChanged={load} onMonth={() => setMonth(open)} onEdit={() => setForm({ site: open })} />
      <SiteForm open={!!form} site={form?.site || null} onClose={() => setForm(null)} onDone={(id) => { load(); go({ site: id, show: '' }); }} />
      <MonthForm site={month} onClose={() => setMonth(null)} onDone={load} />
    </div>
  );
}
