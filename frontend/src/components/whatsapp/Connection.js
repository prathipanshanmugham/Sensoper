/* Linking the company's number (admins). It stays in the WhatsApp Business app on the phone; the chats are here as well. */
import { useCallback, useEffect, useState } from 'react';
import { Copy, ExternalLink, Loader2, Unplug } from 'lucide-react';
import { toast } from 'sonner';
import { whatsappAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Card, Chip, Field, Loading, errText, inputCls } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import { Choice, Group } from '../accounts/bits';
import { filled, when } from './bits';

const STATUS = { approved: ['Approved', 'green'], pending: ['Being looked at', 'amber'], submitted: ['Being looked at', 'amber'], in_appeal: ['Being looked at', 'amber'], rejected: ['Not approved', 'red'], paused: ['Paused', 'amber'], disabled: ['Stopped', 'red'], not_asked: ['Not asked yet', 'slate'] };
const copy = (t) => navigator.clipboard?.writeText(t).then(() => toast.success('Copied')).catch(() => toast.error('Could not copy. Press and hold to copy it.'));
const Step = ({ n, title, children }) => <li className="flex gap-3"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-emerald-50 text-xs font-semibold text-emerald-800 ring-1 ring-emerald-200">{n}</span><div className="min-w-0 flex-1 space-y-1 text-sm text-slate-600"><p className="font-medium text-slate-900">{title}</p>{children}</div></li>;
const Line = ({ label, value }) => <div className="space-y-1"><p className="text-xs font-medium text-slate-700">{label}</p><div className="flex items-center gap-2"><code className="min-w-0 flex-1 truncate rounded-md bg-slate-100 px-2 py-2 text-xs text-slate-800">{value}</code><Button variant="outline" size="icon" className="h-9 w-9 shrink-0" aria-label={`Copy ${label}`} onClick={() => copy(value)}><Copy className="h-4 w-4" /></Button></div></div>;

function LinkForm({ d, onDone, onCancel }) {
  const [f, setF] = useState({ partner: d.partner, key: '', number: d.number || '', phone_number_id: d.phone_number_id || '', waba_id: d.waba_id || '', app_secret: '' });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e?.target ? e.target.value : e }));
  const meta = f.partner === 'meta';
  const save = async () => {
    setBusy(true);
    try { const r = await whatsappAPI.link(f); toast[r.data.problem ? 'warning' : 'success'](r.data.message); onDone(r.data); } catch (e) { toast.error(errText(e, 'Could not link it')); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-4">
      <Group label="Linked through"><Choice options={Object.entries(d.partners)} value={f.partner} onChange={set('partner')} testid="wa-partner" label="Linked through" /></Group>
      <ol className="space-y-4">
        <Step n={1} title="Get the phone ready"><p>The number must be in the WhatsApp Business app (the green one with a B), version 2.24.17 or newer, and in use there for a week or more. It stays on the phone: all chats, and everyone’s names.</p></Step>
        {meta ? <Step n={2} title="Link it in your own Meta app"><p>Only for a company with an app that Meta has approved as a Tech Provider. From the app you need the four things below. Its webhook must listen to messages, smb_message_echoes, smb_app_state_sync, history and account_update.</p></Step>
          : <Step n={2} title="Link it at 360dialog"><p>Open an account, choose to connect a number that is in the WhatsApp Business app, and scan the QR code with the phone. When the phone asks, share the chats, so the last six months come here too. 360dialog has a monthly fee.</p><a href="https://app.360dialog.com" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-emerald-700 hover:underline">Open 360dialog<ExternalLink className="h-3.5 w-3.5" /></a></Step>}
        <Step n={3} title={meta ? 'Paste them here' : 'Paste the number’s API key here'}><div className="space-y-3 pt-1">
          <Field label={meta ? 'Access token' : 'API key'} hint={d.has_key && f.partner === d.partner ? 'Leave blank to keep the one saved' : 'Kept encrypted, and never shown again'}><input type="password" autoComplete="off" value={f.key} onChange={set('key')} className={inputCls} data-testid="wa-key" /></Field>
          {meta ? <><Field label="Phone number ID"><input inputMode="numeric" value={f.phone_number_id} onChange={set('phone_number_id')} className={inputCls} data-testid="wa-phone-id" /></Field><Field label="WhatsApp Business account ID"><input inputMode="numeric" value={f.waba_id} onChange={set('waba_id')} className={inputCls} data-testid="wa-waba-id" /></Field><Field label="App secret" hint={d.has_secret ? 'Leave blank to keep the one saved' : 'Proves that new messages really come from Meta'}><input type="password" autoComplete="off" value={f.app_secret} onChange={set('app_secret')} className={inputCls} data-testid="wa-secret" /></Field></>
            : <Field label="The number"><input inputMode="tel" value={f.number} onChange={set('number')} placeholder="94430 00000" className={inputCls} data-testid="wa-number" /></Field>}
        </div></Step>
      </ol>
      <div className="flex gap-2">{onCancel && <Button variant="outline" className="h-11" onClick={onCancel}>Cancel</Button>}<Button onClick={save} disabled={busy} className="h-11 flex-1 bg-emerald-600 text-white hover:bg-emerald-700" data-testid="wa-link">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Link and test</Button></div>
    </div>
  );
}

export default function Connection() {
  const [d, setD] = useState(null);
  const [edit, setEdit] = useState(false);
  const [busy, setBusy] = useState('');
  const load = useCallback(() => whatsappAPI.connection().then((r) => setD(r.data)).catch((e) => toast.error(errText(e, 'Could not load it'))), []);
  useEffect(() => { load(); }, [load]);
  if (!d) return <Loading />;
  const run = async (what, fn) => { setBusy(what); try { const r = await fn(); setD(r.data); if (r.data.message) toast.success(r.data.message); (r.data.failed || []).slice(0, 2).forEach((f) => toast.error(f)); } catch (e) { toast.error(errText(e)); } finally { setBusy(''); } };
  const unlink = async () => { if (await confirmAction({ title: 'Take the link off?', message: 'The chats so far stay here, and WhatsApp on the phone goes on as before. New messages no longer come here and no reminders are sent.', confirmLabel: 'Take it off', tone: 'danger' })) run('unlink', whatsappAPI.unlink); };
  const idle = d.app_seen_at ? Math.floor((Date.now() - new Date(d.app_seen_at)) / 864e5) : null, h = d.history;
  const ask = d.messages.some((m) => m.key && ['not_asked', 'rejected'].includes(m.status));
  return (
    <div className="space-y-4" data-testid="wa-connection">
      {d.problem && <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-900" data-testid="wa-problem">{d.problem}</p>}
      {!d.on || edit ? <Card title={d.on ? 'Change the link' : 'Link the company’s WhatsApp number'} sub="Go on using WhatsApp on the phone, and answer, remind and follow up from here with the same number."><LinkForm d={d} onDone={(x) => { setD(x); setEdit(false); }} onCancel={edit ? () => setEdit(false) : null} /></Card> : (
        <Card title={d.number || 'Linked'} sub={[d.name, `through ${d.partners[d.partner]}`].filter(Boolean).join(', ')} action={<Chip tone="green">Linked</Chip>}>
          <dl className="space-y-1.5 text-sm">
            {[['Last message brought here', d.last_in_at ? when(d.last_in_at) : 'None yet'], ['Chats', d.chats], ['Names from the phone', d.contacts], h && ['Older chats', h.state === 'done' ? 'All here' : h.state === 'declined' ? 'Not shared: “don’t share” was chosen on the phone' : `Coming in, ${h.progress || 0}%`]].filter(Boolean).map(([k, v]) => <div key={k} className="flex justify-between gap-3"><dt className="text-slate-600">{k}</dt><dd className="text-right text-slate-900">{v}</dd></div>)}
          </dl>
          <p className={`mt-3 rounded-md px-3 py-2 text-sm ${idle >= 9 ? 'bg-amber-50 text-amber-950' : 'bg-slate-50 text-slate-600'}`}>Open WhatsApp Business on the phone at least once in 13 days, or WhatsApp takes the link off.{idle >= 9 ? ` It was last used ${idle} days ago.` : ''}</p>
          <div className="mt-3 flex flex-wrap gap-2"><Button variant="outline" size="sm" className="h-10" onClick={() => setEdit(true)}>Change</Button>{d.partner === 'meta' && !h && !d.old_asked_at && <Button variant="outline" size="sm" className="h-10" disabled={!!busy} onClick={() => run('old', whatsappAPI.oldChats)}>Bring in the old chats</Button>}<Button variant="ghost" size="sm" className="h-10 text-rose-700" onClick={unlink} data-testid="wa-unlink"><Unplug className="mr-1.5 h-4 w-4" />Take the link off</Button></div>
        </Card>
      )}
      {d.on && <Card title="Messages that can go at any time" sub="WhatsApp approves the words once, usually within a day. The reminders use them.">
        <ul className="divide-y divide-slate-100">{d.messages.map((m) => { const [label, tone] = STATUS[m.status] || [m.status, 'slate']; return <li key={`${m.name}:${m.language}`} className="space-y-1 py-2.5 text-sm"><p className="flex flex-wrap items-center gap-2 font-medium text-slate-900">{m.what}{m.language !== 'en' && <span className="text-xs font-normal text-slate-500">{m.language === 'ta' ? 'Tamil' : m.language}</span>}<Chip tone={tone}>{label}</Chip></p><p className="whitespace-pre-wrap text-slate-600">{filled(m.words, [], m.parts)}</p>{m.reason && <p className="text-rose-700">{m.reason}</p>}</li>; })}</ul>
        <Button onClick={() => run('ask', whatsappAPI.askApproval)} disabled={!!busy} variant={ask ? 'default' : 'outline'} className={`mt-2 h-11 ${ask ? 'bg-emerald-600 text-white hover:bg-emerald-700' : ''}`} data-testid="wa-approval">{busy === 'ask' && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{ask ? 'Send them to WhatsApp for approval' : 'Look how far they are'}</Button>
      </Card>}
      {(d.on || d.partner === 'meta') && <details className="rounded-xl border border-slate-200 bg-white px-4 py-3"><summary className="cursor-pointer text-sm font-medium text-slate-900">Where WhatsApp brings new messages</summary><div className="mt-3 space-y-3"><p className="text-sm text-slate-600">Set by itself when you link. Only if no messages arrive, enter it by hand at {d.partner === 'meta' ? 'Meta' : '360dialog'}. Don’t share this address.</p><Line label="Web address (webhook)" value={d.hook_url} />{d.partner === 'meta' && <Line label="Verify token" value={d.verify_token} />}</div></details>}
    </div>
  );
}
