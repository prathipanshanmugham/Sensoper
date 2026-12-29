/* Subsidy and net meter: every project that still has papers to make, the step it is at, whose turn it is, and what waits too long. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ChevronRight, ExternalLink, Phone, Plug, Search, Settings2 } from 'lucide-react';
import { toast } from 'sonner';
import { subsidyAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Chip, Empty, Loading, PageHeader, PillTabs, Tile, Tiles, box, errText } from '../components/kit/PageBits';
import { money } from '../components/accounts/bits';
import { PaperSettings, Paperwork, WHO_TONE, waitText } from '../components/project/PaperworkCard';

const phone10 = (p) => { const d = String(p || '').replace(/\D/g, ''); return d.length >= 10 ? d.slice(-10) : ''; };

export default function SubsidyPage() {
  const { isAdmin } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [d, setD] = useState(null);
  const [find, setFind] = useState('');
  const [step, setStep] = useState('');
  const [setup, setSetup] = useState(false);
  const show = sp.get('show') || 'open', open = sp.get('project');
  const setParam = useCallback((k, v) => { const n = new URLSearchParams(window.location.search); if (v) n.set(k, v); else n.delete(k); setSp(n, { replace: true }); }, [setSp]);
  const load = useCallback(() => subsidyAPI.board().then((r) => setD(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the papers')); setD((x) => x || { rows: [], summary: { by_step: [] }, who: {}, steps: [], settings: { days: {} } }); }), []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['projects'], load);
  const rows = useMemo(() => { const q = find.trim().toLowerCase(); return (d?.rows || []).filter((r) => (show === 'done' ? r.finished : !r.finished && (show === 'open' || (show === 'late' ? r.late : r.who === show))) && (!step || r.now === step) && (!q || `${r.customer} ${r.phone} ${r.ref || ''} ${r.application_number} ${r.district}`.toLowerCase().includes(q))); }, [d, find, show, step]);
  if (!d) return <Loading />;
  const s = d.summary, row = d.rows.find((r) => r.project_id === open);
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="subsidy-page">
      <PageHeader icon={Plug} title="Subsidy and net meter">{isAdmin && <Button variant="outline" className="h-11" onClick={() => setSetup(true)} data-testid="paper-setup"><Settings2 className="mr-1.5 h-4 w-4" />Days and person</Button>}</PageHeader>
      <Tiles>
        <Tile label="Waits too long" value={s.late || 0} tone={s.late ? 'warn' : undefined} sub={s.late ? 'Look at these first' : 'Nothing is late'} onClick={() => setParam('show', 'late')} testid="papers-late" />
        <Tile label="Our turn" value={s.ours || 0} sub="Something for us to do" onClick={() => setParam('show', 'us')} testid="papers-ours" />
        <Tile label="With the EB or the scheme" value={(s.eb || 0) + (s.gov || 0)} sub={`${s.eb || 0} EB, ${s.gov || 0} scheme`} onClick={() => setParam('show', 'eb')} testid="papers-eb" />
        <Tile label="Subsidy still to come" value={money(Math.round(s.to_come || 0))} sub={s.received > 0 ? `${money(Math.round(s.received))} came this year` : `for ${s.to_come_count || 0} customer${s.to_come_count === 1 ? '' : 's'}`} testid="papers-money" />
      </Tiles>
      <div className="flex flex-wrap items-center gap-2">
        <PillTabs tabs={[['open', 'Open'], ['late', 'Late', s.late || 0], ['us', 'Our turn'], ['eb', 'EB'], ['gov', 'Scheme'], ['done', 'Done']]} value={show} onChange={(v) => { setParam('show', v === 'open' ? null : v); setStep(''); }} label="Papers" testid="papers-tab" />
        {show !== 'done' && s.by_step.length > 1 && <select value={step} onChange={(e) => setStep(e.target.value)} aria-label="Which step" className={box('w-auto max-w-[16rem] pr-8')}><option value="">Every step</option>{s.by_step.map((x) => <option key={x.key} value={x.key}>{x.label} ({x.count})</option>)}</select>}
        <div className="relative min-w-[12rem] flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Customer, phone or application" aria-label="Find a project" className={box('pl-9')} data-testid="papers-search" /></div>
      </div>
      {rows.length === 0 ? <Empty icon={Plug} title={find || step ? 'None matches' : show === 'late' ? 'Nothing waits too long' : show === 'done' ? 'None is finished yet' : 'No papers to make'} text={!d.rows.length ? 'Approved projects show here by themselves: homes with a subsidy, other plants for their net meter.' : undefined} /> : (
        <Card className="!p-0" testid="papers-list"><ul className="divide-y divide-slate-100">{rows.map((r) => (
          <li key={r.project_id}><button type="button" onClick={() => setParam('project', r.project_id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`papers-${r.project_id}`}>
            <span className="min-w-0 flex-1"><span className="flex flex-wrap items-baseline gap-x-2"><span className="text-sm font-medium text-slate-900">{r.customer}</span><span className="text-xs text-slate-500">{[r.kw && `${r.kw} kW`, r.district].filter(Boolean).join(', ')}</span></span>
              <span className={`mt-0.5 block text-sm ${r.rejected ? 'text-rose-700' : 'text-slate-700'}`}>{r.now_text}</span>
              <span className="mt-1.5 flex gap-0.5" aria-hidden="true">{r.steps.map((x) => <span key={x.key} className={`h-1 flex-1 rounded-full ${x.done ? 'bg-emerald-600' : x.key === r.now ? 'bg-amber-400' : 'bg-slate-200'}`} />)}</span>
              {r.last_note && <span className="mt-1 block truncate text-xs text-slate-500">{r.last_note.what}</span>}</span>
            <span className="flex shrink-0 flex-col items-end gap-1">{r.finished ? <Chip tone="green">Done</Chip> : <><Chip tone={WHO_TONE[r.who]}>{d.who[r.who]}</Chip><span className={`text-xs tabular-nums ${r.late ? 'font-medium text-rose-700' : 'text-slate-500'}`}>{waitText(r)}</span></>}</span><ChevronRight className="hidden h-4 w-4 text-slate-300 sm:block" />
          </button></li>))}</ul></Card>
      )}
      <Sheet open={!!open} onOpenChange={(o) => !o && setParam('project', null)}>
        <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-md" data-testid="papers-sheet">
          <SheetHeader className="text-left"><SheetTitle className="pr-6 font-['Outfit']">{row?.customer || 'Papers'}</SheetTitle><SheetDescription className="text-xs">{[row?.ref, row?.kw && `${row.kw} kW`, row?.phone].filter(Boolean).join(', ') || 'Subsidy and net meter'}</SheetDescription></SheetHeader>
          <div className="mt-3 flex flex-wrap gap-2"><Button asChild variant="outline" size="sm" className="h-9"><Link to={`/dashboard/projects/${open}?tab=work`}><ExternalLink className="mr-1.5 h-4 w-4" />Open the project</Link></Button>{phone10(row?.phone) && <Button asChild variant="outline" size="sm" className="h-9"><a href={`tel:+91${phone10(row.phone)}`}><Phone className="mr-1.5 h-4 w-4" />Call</a></Button>}</div>
          <div className="mt-4">{open && <Paperwork projectId={open} onChanged={load} bare />}</div>
        </SheetContent>
      </Sheet>
      <PaperSettings open={setup} data={d} onClose={() => setSetup(false)} onDone={load} />
    </div>
  );
}
