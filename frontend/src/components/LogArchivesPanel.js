/* Files of the activity log: every quarter is put into an Excel and a PDF file when it ends. Clearing an old quarter off the live log is
 * only possible while its file holds every line of it. */
import { useCallback, useEffect, useState } from 'react';
import { Download, FolderArchive, Trash2 } from 'lucide-react';
import { saveAs } from 'file-saver';
import { toast } from 'sonner';
import { auditLogsAPI } from '../utils/api';
import { Button } from './ui/button';
import { Switch } from './ui/switch';
import { Card, Chip, errText, Field, fmtDate, inputCls } from './kit/PageBits';
import { confirmAction } from './kit/confirm';

const NAME = { Q1: 'January to March', Q2: 'April to June', Q3: 'July to September', Q4: 'October to December' };
const label = (q) => `${NAME[q.split('-')[1]] || q} ${q.split('-')[0]}`;
const lastQuarter = () => { const d = new Date(); const q = Math.floor(d.getMonth() / 3); return q ? `${d.getFullYear()}-Q${q}` : `${d.getFullYear() - 1}-Q4`; };

export default function LogArchivesPanel({ isAdmin }) {
  const [files, setFiles] = useState([]);
  const [cfg, setCfg] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    auditLogsAPI.archives().then((r) => setFiles(r.data)).catch(() => {});
    if (isAdmin) auditLogsAPI.getArchiveConfig().then((r) => setCfg(r.data)).catch(() => {});
  }, [isAdmin]);
  useEffect(() => { load(); }, [load]);

  const act = async (fn, done) => {
    setBusy(true);
    try { const r = await fn(); toast.success(typeof done === 'function' ? done(r.data) : done); load(); } catch (e) { toast.error(errText(e, 'Could not do that')); } finally { setBusy(false); }
  };
  const keep = (patch) => act(() => auditLogsAPI.updateArchiveConfig({ ...cfg, ...patch }), 'Saved');
  const get = async (f, format) => { try { saveAs((await auditLogsAPI.file(f.id, format)).data, `Activity-log-${f.quarter}.${format}`); } catch (e) { toast.error(errText(e, 'Could not download the file')); } };
  const clear = async (f) => {
    if (await confirmAction({ title: `Clear ${label(f.quarter)} from the log?`, message: `Its ${f.row_count} lines leave this page and stay in the files.`, confirmLabel: 'Clear', tone: 'danger' })) act(() => auditLogsAPI.purgeQuarter(f.quarter), (d) => `${d.purged_rows} lines cleared`);
  };

  return (
    <Card title="Files of past quarters" sub="Made by itself when a quarter ends. They are kept for good." testid="log-archives-panel">
      {files.length === 0 ? <p className="py-2 text-sm text-slate-500">No file yet. The first is made when this quarter ends.</p> : (
        <ul className="divide-y divide-slate-100">
          {files.map((f) => (
            <li key={f.id} className="flex flex-wrap items-center gap-2 py-2.5" data-testid={`archive-row-${f.quarter}`}>
              <span className="min-w-0 flex-1 basis-48"><span className="block text-sm font-medium text-slate-900">{label(f.quarter)}</span>
                <span className="block text-xs text-slate-500">{f.status === 'archived' ? `${f.row_count} lines, file made ${fmtDate(f.created_at)}${f.purged_at ? `, cleared from the log ${fmtDate(f.purged_at)}` : ''}` : `The file could not be made${f.attempts > 1 ? ` (${f.attempts} tries)` : ''}. It is tried again tomorrow.`}</span></span>
              {f.status !== 'archived' ? <Chip tone="red">Not made</Chip> : <>
                <Button variant="outline" className="h-10 gap-1.5" onClick={() => get(f, 'xlsx')} data-testid={`archive-download-xlsx-${f.quarter}`}><Download className="h-4 w-4" />Excel</Button>
                <Button variant="outline" className="h-10 gap-1.5" onClick={() => get(f, 'pdf')} data-testid={`archive-download-pdf-${f.quarter}`}><Download className="h-4 w-4" />PDF</Button>
                {isAdmin && !f.purged_at && <Button variant="ghost" className="h-10 w-10 p-0 text-rose-700 hover:bg-rose-50" disabled={busy} onClick={() => clear(f)} aria-label={`Clear ${label(f.quarter)} from the log`} data-testid={`archive-purge-${f.quarter}`}><Trash2 className="h-4 w-4" /></Button>}</>}
            </li>
          ))}
        </ul>
      )}
      {isAdmin && cfg && (
        <div className="mt-3 space-y-3 border-t border-slate-100 pt-3" data-testid="log-retention-config">
          <label className="flex min-h-[44px] items-center justify-between gap-3 text-sm text-slate-800">Make the file by itself when a quarter ends<Switch checked={cfg.auto_archive} disabled={busy} onCheckedChange={(v) => keep({ auto_archive: v })} data-testid="auto-archive-switch" /></label>
          <label className="flex min-h-[44px] items-center justify-between gap-3 text-sm text-slate-800">Clear old quarters from the log by itself<Switch checked={cfg.auto_purge} disabled={busy} onCheckedChange={(v) => keep({ auto_purge: v })} data-testid="auto-purge-switch" /></label>
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Keep in the log" className="w-44"><select value={cfg.keep_quarters_live} disabled={busy} onChange={(e) => keep({ keep_quarters_live: Number(e.target.value) })} className={inputCls} data-testid="keep-quarters-input">{[1, 2, 3, 4, 6, 8, 12].map((n) => <option key={n} value={n}>{n === 1 ? 'This quarter' : `The last ${n} quarters`}</option>)}</select></Field>
            <Button variant="outline" className="h-11 gap-1.5" disabled={busy} onClick={() => act(() => auditLogsAPI.runArchive(lastQuarter()), (d) => (d.status === 'archived' ? `File made with ${d.row_count} lines` : 'The file could not be made'))} data-testid="archive-now-btn"><FolderArchive className="h-4 w-4" />Make last quarter’s file now</Button>
          </div>
        </div>
      )}
    </Card>
  );
}
