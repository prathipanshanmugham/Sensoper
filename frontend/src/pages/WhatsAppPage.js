/* WhatsApp: every chat of the company's number, also what is written on the phone; the reminders that go by themselves; the link. */
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { MessageCircle, Search, Smartphone } from 'lucide-react';
import { toast } from 'sonner';
import { whatsappAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Empty, Loading, PageHeader, PillTabs, box, errText } from '../components/kit/PageBits';
import Chat from '../components/whatsapp/Chat';
import Reminders from '../components/whatsapp/Reminders';
import Connection from '../components/whatsapp/Connection';
import { digits, when } from '../components/whatsapp/bits';

function List({ d, q, setQ, show, setShow, open, onOpen }) {
  const typed = digits(q);
  return (
    <div className="space-y-3">
      <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or number" className={box('pl-9')} data-testid="wa-search" /></div>
      <div className="flex gap-1.5">{[['all', 'All'], ['unread', `Not read${d.unread ? ` ${d.unread}` : ''}`]].map(([k, l]) => <button key={k} type="button" onClick={() => setShow(k)} aria-pressed={show === k} className={`h-9 rounded-full border px-3 text-sm ${show === k ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-300 bg-white text-slate-700 hover:border-slate-400'}`} data-testid={`wa-show-${k}`}>{l}</button>)}</div>
      {!d.rows.length ? <Empty icon={MessageCircle} title={q ? 'No chat matches' : show === 'unread' ? 'Everything is read' : 'No chats yet'} text={!q && show === 'all' ? 'New messages to the company’s number show here.' : undefined}>{typed.length === 10 && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => onOpen(`91${typed}`)}>Write to {typed.slice(0, 5)} {typed.slice(5)}</Button>}</Empty>
        : <ul className="divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 bg-white" data-testid="wa-list">{d.rows.map((r) => (
          <li key={r.phone}><button type="button" onClick={() => onOpen(r.phone)} className={`flex w-full items-start gap-3 px-3 py-3 text-left hover:bg-slate-50 ${open === r.phone ? 'bg-emerald-50/60' : ''}`} data-testid={`wa-row-${r.phone}`}>
            <span className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full font-['Outfit'] text-sm font-semibold ${r.kind === 'customer' ? 'bg-emerald-50 text-emerald-800' : r.kind === 'lead' ? 'bg-sky-50 text-sky-800' : 'bg-slate-100 text-slate-600'}`}>{/^[A-Za-z\u0B80-\u0BFF]/.test(r.name) ? r.name.charAt(0).toUpperCase() : <Smartphone className="h-4 w-4" />}</span>
            <span className="min-w-0 flex-1"><span className="flex items-baseline gap-2"><span className={`min-w-0 flex-1 truncate text-sm ${r.unread ? 'font-semibold text-slate-900' : 'font-medium text-slate-900'}`}>{r.name}</span><span className="shrink-0 text-xs text-slate-500">{when(r.last_at)}</span></span>
              <span className="flex items-center gap-2"><span className={`min-w-0 flex-1 truncate text-sm ${r.unread ? 'text-slate-900' : 'text-slate-500'}`}>{r.last_dir === 'out' ? (r.last_via === 'auto' ? 'By itself: ' : 'We: ') : ''}{r.last_text}</span>{r.unread > 0 && <span className="min-w-[1.25rem] shrink-0 rounded-full bg-emerald-600 px-1.5 text-center text-[11px] font-semibold leading-5 text-white">{r.unread}</span>}</span>
              {r.what && <span className="block truncate text-xs text-slate-500">{r.what}</span>}</span>
          </button></li>))}</ul>}
    </div>
  );
}

export default function WhatsAppPage() {
  const { user } = useAuth();
  const admin = user?.role === 'admin';
  const [sp, setSp] = useSearchParams();
  const tab = ['reminders', ...(admin ? ['connection'] : [])].includes(sp.get('tab')) ? sp.get('tab') : 'chats';
  const phone = tab === 'chats' ? digits(sp.get('chat')) : '';
  const [d, setD] = useState(null);
  const [q, setQ] = useState('');
  const [show, setShow] = useState('all');
  const load = useCallback(() => whatsappAPI.chats({ q: q.trim(), show }).then((r) => setD(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the chats')); setD((x) => x || { rows: [], unread: 0 }); }), [q, show]);
  useEffect(() => { const t = setTimeout(load, q ? 250 : 0); return () => clearTimeout(t); }, [load, q]);
  useLiveRefresh(['whatsapp', 'public'], load);
  const go = (next) => setSp(next);
  const tabs = [['chats', 'Chats', d?.unread], ['reminders', 'Reminders'], admin && ['connection', 'Connection']];
  const one = phone && <Chat key={phone} phone={phone} text={sp.get('text') || ''} due={sp.get('due') || ''} onBack={() => go({})} onChanged={load} />;
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="whatsapp-page">
      <PageHeader icon={MessageCircle} title="WhatsApp" />
      <PillTabs tabs={tabs} value={tab} onChange={(k) => go(k === 'chats' ? {} : { tab: k })} label="WhatsApp" testid="wa-tab" />
      {tab === 'reminders' && <div className="max-w-3xl"><Reminders onChat={(p) => go({ chat: p })} /></div>}
      {tab === 'connection' && <div className="max-w-3xl"><Connection /></div>}
      {tab === 'chats' && (!d ? <Loading /> : !d.on && !d.rows.length && !phone ? (
        <Empty icon={MessageCircle} title="The company’s WhatsApp number isn’t linked yet" text="Once it is, every chat shows here with the lead or customer it belongs to, and WhatsApp on the phone goes on as before.">{admin ? <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => go({ tab: 'connection' })} data-testid="wa-start">Link the number</Button> : <p className="text-sm text-slate-500">An admin links it.</p>}</Empty>
      ) : (
        <>
          {d.problem && <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-900">{d.problem}</p>}
          <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
            <List d={d} q={q} setQ={setQ} show={show} setShow={setShow} open={phone} onOpen={(p) => go({ chat: p })} />
            <div className="hidden overflow-hidden rounded-xl border border-slate-200 lg:block lg:h-[calc(100dvh-14rem)] lg:min-h-[28rem]">{phone && window.matchMedia('(min-width: 1024px)').matches ? one : <div className="flex h-full items-center justify-center p-6"><Empty icon={MessageCircle} title="Pick a chat" /></div>}</div>
          </div>
          {phone && !window.matchMedia('(min-width: 1024px)').matches && <div className="fixed inset-x-0 top-0 z-50 !mt-0 h-[100dvh] bg-white lg:hidden">{one}</div>}
        </>
      ))}
    </div>
  );
}
