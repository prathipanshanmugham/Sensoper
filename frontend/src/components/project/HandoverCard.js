/* What was handed over: finished photos, the inverter login (its password is fetched, and logged, only when someone asks) and
 * what the customer said. */
import { useEffect, useState } from 'react';
import { Copy, ExternalLink, Eye, EyeOff } from 'lucide-react';
import { toast } from 'sonner';
import { projectsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Card, errText, fmtDate } from '../kit/PageBits';
import { Facts } from './bits';

const API = process.env.REACT_APP_BACKEND_URL;

export default function HandoverCard({ project: p }) {
  const [pw, setPw] = useState(null);
  const [show, setShow] = useState(false);
  useEffect(() => { setPw(null); setShow(false); }, [p.id]);        // never carry one project's password to the next
  const login = p.inverter_login || {}, media = p.completion_media || [];
  if (!p.completion_drive_link && !login.url && !login.username && !login.has_password && !p.customer_feedback && !media.length) return null;
  const get = async () => { if (pw) return pw; try { const r = await projectsAPI.inverterPassword(p.id); setPw(r.data.password); return r.data.password; } catch (e) { toast.error(errText(e, 'Could not load the password')); return null; } };
  const copy = async () => { const v = await get(); if (!v) return; try { await navigator.clipboard.writeText(v); toast.success('Password copied'); } catch { toast.error('This browser didn’t allow copying. Tap the eye to read it.'); } };
  return (
    <Card title="Handover" testid="completion-handover-card">
      <Facts rows={[['Commissioned', p.commissioning_date && fmtDate(p.commissioning_date)], ['Photos and videos', p.completion_drive_link && <a href={p.completion_drive_link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-emerald-700 hover:underline" data-testid="completion-drive-link">Open the folder<ExternalLink className="h-3.5 w-3.5" /></a>],
        ['Inverter app', login.url && (/^https?:/.test(login.url) ? <a href={login.url} target="_blank" rel="noreferrer" className="text-emerald-700 hover:underline">{login.url}</a> : login.url)], ['Username', login.username],
        ['Password', login.has_password && <span className="inline-flex items-center gap-1"><span className="font-mono" data-testid="inverter-login-password">{show && pw ? pw : '••••••••'}</span><Button variant="ghost" size="icon" className="h-8 w-8" aria-label={show ? 'Hide password' : 'Show password'} onClick={async () => { if (show) setShow(false); else if (await get()) setShow(true); }}>{show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}</Button><Button variant="ghost" size="icon" className="h-8 w-8" aria-label="Copy password" onClick={copy}><Copy className="h-4 w-4" /></Button></span>],
        ['Note', login.notes], ['The customer said', p.customer_feedback]]} />
      {media.length > 0 && <div className="mt-3 grid grid-cols-3 gap-2">{media.map((f, i) => { const url = `${API}/api/files/${f.storage_path}`; return <a key={f.storage_path || i} href={url} target="_blank" rel="noreferrer" className="block aspect-square overflow-hidden rounded-lg border border-slate-200 bg-slate-50">{f.content_type?.startsWith('video/') ? <span className="flex h-full items-center justify-center p-2 text-center text-xs text-slate-600">{f.filename || 'Video'}</span> : <img src={url} alt={f.filename || ''} loading="lazy" className="h-full w-full object-cover" />}</a>; })}</div>}
    </Card>
  );
}
