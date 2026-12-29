/* Activity log: who did what and when. Tap a line to see what was changed. */
import { useCallback, useEffect, useState } from 'react';
import { ChevronRight, Download, History, Search } from 'lucide-react';
import { saveAs } from 'file-saver';
import { toast } from 'sonner';
import { auditLogsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import Can from '../components/Can';
import LogArchivesPanel from '../components/LogArchivesPanel';
import { box, Card, Chip, Empty, errText, Field, fmtDate, inputCls, Loading, PageHeader, PillTabs, todayISO } from '../components/kit/PageBits';

const PAGE = 60;
const when = (t) => new Date(t).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
const tone = (l) => (/delete|remove|refuse|reject|clear|taken back|cancel/i.test(l.did) ? 'red' : /added|approved|completed|created|paid|received/i.test(l.did) ? 'green' : 'slate');
const note = (d) => (d && typeof d === 'string' ? d : '');

function Entry({ line, onClose }) {
  const [d, setD] = useState(null);
  useEffect(() => { setD(null); auditLogsAPI.entry(line.id).then((r) => setD(r.data)).catch((e) => { toast.error(errText(e, 'Could not open this line')); setD({ changes: [] }); }); }, [line.id]);
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="log-sheet">
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="pr-6 font-['Outfit']">{line.thing}{line.label ? `: ${line.label}` : ''}</SheetTitle>
          <SheetDescription>{line.did} by {line.user_name || 'the system'}, {fmtDate(line.timestamp)} at {new Date(line.timestamp).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })}</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {note(line.details) && <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-800">{note(line.details)}</p>}
          {!d ? <Loading /> : d.changes.length === 0 ? <p className="text-sm text-slate-500">No details were kept for this one.</p> : (
            <dl className="divide-y divide-slate-100" data-testid="log-changes">
              {d.changes.map((c) => (
                <div key={c.field} className="py-2.5"><dt className="text-xs text-slate-500">{c.field}</dt>
                  <dd className="mt-0.5 break-words text-sm text-slate-900">{c.before != null && <span className={c.after != null ? 'text-slate-500 line-through decoration-slate-300' : ''}>{c.before}</span>}{c.before != null && c.after != null && <br />}{c.after != null && <span className="font-medium">{c.after}</span>}</dd></div>
              ))}
            </dl>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

export default function AuditLogs() {
  const { isAdmin } = useAuth();
  const [opts, setOpts] = useState({ areas: [], people: [] });
  const [rows, setRows] = useState(null);
  const [more, setMore] = useState(false);
  const [f, setF] = useState({ area: '', user_id: '', start: '', end: '', search: '' });
  const [typed, setTyped] = useState('');
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { auditLogsAPI.options().then((r) => setOpts(r.data)).catch(() => {}); }, []);
  useEffect(() => { const t = setTimeout(() => setF((x) => (x.search === typed.trim() ? x : { ...x, search: typed.trim() })), 350); return () => clearTimeout(t); }, [typed]);
  const ask = useCallback((extra = {}) => auditLogsAPI.getAll({ ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)), limit: PAGE, ...extra }).then((r) => r.data), [f]);
  useEffect(() => {
    let live = true;
    setRows(null);
    ask().then((d) => { if (live) { setRows(d); setMore(d.length === PAGE); } }).catch((e) => { if (live) { toast.error(errText(e, 'Could not load the log')); setRows([]); } });
    return () => { live = false; };
  }, [ask]);
  const older = async () => {
    setBusy(true);
    try { const d = await ask({ before: rows[rows.length - 1].timestamp }); setRows([...rows, ...d]); setMore(d.length === PAGE); } catch (e) { toast.error(errText(e, 'Could not load more')); } finally { setBusy(false); }
  };
  const excel = async () => {
    setBusy(true);
    try {
      const [d, XLSX] = await Promise.all([ask({ limit: 2000 }), import('xlsx')]);
      const ws = XLSX.utils.json_to_sheet(d.map((l) => ({ When: new Date(l.timestamp).toLocaleString('en-IN'), Who: l.user_name, What: l.thing, Which: l.label, Did: l.did, Note: note(l.details) })));
      ws['!cols'] = [{ wch: 22 }, { wch: 22 }, { wch: 22 }, { wch: 30 }, { wch: 26 }, { wch: 60 }];
      const wb = XLSX.utils.book_new(); XLSX.utils.book_append_sheet(wb, ws, 'Activity');
      saveAs(new Blob([XLSX.write(wb, { bookType: 'xlsx', type: 'array' })]), `Activity-log-${todayISO()}.xlsx`);
      if (d.length === 2000) toast.info('The newest 2,000 lines are in the file. Pick dates for older ones.');
    } catch (e) { toast.error(errText(e, 'Could not make the file')); } finally { setBusy(false); }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4 sm:p-6" data-testid="activity-log-page">
      <PageHeader icon={History} title="Activity log" sub={isAdmin ? 'Who did what, and when.' : 'Who did what on the projects, and when.'}>
        <Can module="module_audit_logs" action="export"><Button variant="outline" className="h-11 w-full gap-1.5 sm:w-auto" disabled={busy || !rows?.length} onClick={excel} data-testid="logs-export-excel-btn"><Download className="h-4 w-4" />Excel</Button></Can>
      </PageHeader>
      {opts.areas.length > 1 && <PillTabs testid="log-area" value={f.area || 'all'} onChange={(k) => setF({ ...f, area: k === 'all' ? '' : k })} tabs={[['all', 'Everything'], ...opts.areas.map((a) => [a.key, a.label])]} />}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="relative col-span-2"><Search className="pointer-events-none absolute left-3 top-3.5 h-4 w-4 text-slate-400" /><input value={typed} onChange={(e) => setTyped(e.target.value)} className={box('pl-9')} placeholder="Search a name or number" aria-label="Search the log" data-testid="log-search" /></div>
        <select value={f.user_id} onChange={(e) => setF({ ...f, user_id: e.target.value })} className={box('col-span-2')} aria-label="Person" data-testid="log-person"><option value="">Everybody</option>{opts.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <Field label="From" className="sm:col-span-2"><input type="date" value={f.start} max={f.end || todayISO()} onChange={(e) => setF({ ...f, start: e.target.value })} className={inputCls} data-testid="log-from" /></Field>
        <Field label="To" className="sm:col-span-2"><input type="date" value={f.end} min={f.start} max={todayISO()} onChange={(e) => setF({ ...f, end: e.target.value })} className={inputCls} data-testid="log-to" /></Field>
      </div>

      {!rows ? <Loading /> : rows.length === 0 ? <Empty icon={History} title="Nothing found" text="Try other dates or fewer words." /> : (
        <Card className="!p-0"><ul className="divide-y divide-slate-100" data-testid="log-list">
          {rows.map((l) => (
            <li key={l.id}><button type="button" onClick={() => setOpen(l)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`log-${l.id}`}>
              <span className="min-w-0 flex-1"><span className="block truncate text-sm text-slate-900"><span className="font-medium">{l.thing}</span>{l.label ? `: ${l.label}` : ''}</span>
                <span className="block truncate text-xs text-slate-500">{l.user_name || 'The system'}, {when(l.timestamp)}{note(l.details) ? `. ${note(l.details)}` : ''}</span></span>
              <Chip tone={tone(l)} className="max-w-[45%] truncate">{l.did}</Chip><ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />
            </button></li>
          ))}
        </ul></Card>
      )}
      {more && rows && <Button variant="outline" className="h-11 w-full" disabled={busy} onClick={older} data-testid="log-older">Show older</Button>}
      <LogArchivesPanel isAdmin={isAdmin} />
      {open && <Entry line={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
