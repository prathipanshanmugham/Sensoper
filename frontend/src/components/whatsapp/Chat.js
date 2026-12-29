/* One chat: what they wrote, what was sent from the phone and from here, and the box to answer. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, Bot, FileText, Loader2, MapPin, MoreVertical, Paperclip, Phone, SendHorizontal, Smartphone, UserPlus } from 'lucide-react';
import { toast } from 'sonner';
import { whatsappAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../ui/dropdown-menu';
import { Chip, Field, Loading, errText, inputCls } from '../kit/PageBits';
import { money } from '../accounts/bits';
import { Ticks, clock, dayOf, dayTitle, filled, when } from './bits';

function File_({ m }) {
  const url = whatsappAPI.fileUrl(m.id), name = m.file?.name || 'File';
  if (m.type === 'image' || m.type === 'sticker') return <a href={url} target="_blank" rel="noreferrer"><img src={url} alt={name} loading="lazy" className="max-h-64 w-full rounded-md bg-slate-100 object-cover" /></a>;
  if (m.type === 'audio' || m.type === 'voice') return <audio controls preload="none" src={url} className="h-10 w-60 max-w-full" />;
  if (m.type === 'video') return <video controls preload="none" src={url} className="max-h-64 w-full rounded-md bg-slate-900" />;
  return <a href={url} target="_blank" rel="noreferrer" className="flex items-center gap-2 rounded-md bg-slate-900/5 px-3 py-2 text-sm font-medium text-slate-900"><FileText className="h-5 w-5 shrink-0 text-slate-500" /><span className="min-w-0 truncate">{name}</span></a>;
}

function Bubble({ m }) {
  const out = m.dir === 'out';
  return (
    <li className={`flex ${out ? 'justify-end' : 'justify-start'}`} data-testid={`wa-msg-${m.id}`}>
      <div className={`relative max-w-[82%] space-y-1 rounded-xl px-3 py-2 text-sm ${out ? 'bg-emerald-100/80 text-slate-900' : 'border border-slate-200 bg-white text-slate-900'}`}>
        {m.taken_back ? <p className="italic text-slate-500">Taken back on the phone</p> : <>{m.file && <File_ m={m} />}{m.map ? <a href={m.map} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 text-emerald-800 underline"><MapPin className="h-4 w-4 shrink-0" />{m.text}</a> : m.text && <p className="whitespace-pre-wrap break-words">{m.text}</p>}</>}
        <p className="flex items-center justify-end gap-1 text-[11px] text-slate-500">{out && (m.auto ? <><Bot className="h-3 w-3" />by itself, </> : m.via === 'app' || m.via === 'old' ? <><Smartphone className="h-3 w-3" />phone, </> : m.by ? `${m.by.split(' ')[0]}, ` : '')}{clock(m.at)}{out && <Ticks status={m.status} />}</p>
        {m.error && <p className="text-xs text-rose-700">Not delivered. {m.error}</p>}
        {m.reaction && <span className="absolute -bottom-2 left-2 rounded-full border border-slate-200 bg-white px-1 text-xs">{m.reaction}</span>}
      </div>
    </li>
  );
}

/** Outside the 24 hours: an approved message, or the phone's own WhatsApp. */
function Approved({ d, draft, onSent, admin }) {
  const [list, setList] = useState(null);
  const [pick, setPick] = useState('');
  const [parts, setParts] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { whatsappAPI.messages().then((r) => setList(r.data.rows.filter((m) => m.key !== 'day'))).catch(() => setList([])); }, []);
  const t = (list || []).find((x) => `${x.name}:${x.language}` === pick);
  const last = d.messages.filter((m) => m.dir === 'in').slice(-1)[0];
  const choose = (v) => { setPick(v); const x = list.find((y) => `${y.name}:${y.language}` === v); setParts((x?.parts || []).map((p) => (p === 'Name' ? (/^[\d+ ]+$/.test(d.name) ? '' : d.name) : ''))); };
  const send = async () => {
    if (parts.some((p) => !p.trim())) { toast.error('Fill in every part of the message'); return; }
    setBusy(true);
    try { await whatsappAPI.send(d.phone, { template: t.name, language: t.language, params: parts }); toast.success('Sent'); setPick(''); onSent(); } catch (e) { toast.error(errText(e, 'Could not send it')); } finally { setBusy(false); }
  };
  return (
    <div className="max-h-[60dvh] space-y-3 overflow-y-auto border-t border-slate-200 bg-white px-4 py-3 text-sm" data-testid="wa-closed">
      <p className="text-slate-600">{last ? `They last wrote ${when(last.at).includes(':') ? 'more than a day ago' : when(last.at) === 'Yesterday' ? 'yesterday' : `on ${when(last.at)}`}.` : 'They haven’t written yet.'} From here WhatsApp allows our own words only within 24 hours of their message. The phone has no such limit.</p>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button asChild variant="outline" className="h-11"><a data-device="" href={`https://wa.me/${d.phone}${draft ? `?text=${encodeURIComponent(draft)}` : ''}`} target="_blank" rel="noreferrer" data-testid="wa-device"><Smartphone className="mr-1.5 h-4 w-4" />Write from the phone’s WhatsApp</a></Button>
        {list?.length > 0 && <select value={pick} onChange={(e) => choose(e.target.value)} aria-label="Approved message" className="h-11 w-full min-w-0 rounded-md border border-slate-300 bg-white px-2 text-sm sm:w-auto sm:flex-1" data-testid="wa-template"><option value="">Send an approved message</option>{list.map((x) => <option key={`${x.name}:${x.language}`} value={`${x.name}:${x.language}`}>{x.what}{x.language !== 'en' ? ` (${x.language})` : ''}</option>)}</select>}
      </div>
      {list && !list.length && admin && <p className="text-slate-600">To write from here at any time, get the messages approved under <Link to="/dashboard/whatsapp?tab=connection" className="font-medium text-emerald-700 hover:underline">Connection</Link>.</p>}
      {t && <div className="space-y-3 rounded-lg bg-slate-50 p-3">
        <div className="grid grid-cols-2 gap-2">{t.parts.map((p, n) => <Field key={p + n} label={p}><input value={parts[n] || ''} onChange={(e) => setParts((x) => x.map((v, i) => (i === n ? e.target.value : v)))} className={inputCls} data-testid={`wa-part-${n}`} /></Field>)}</div>
        <p className="whitespace-pre-wrap rounded-md border border-slate-200 bg-white px-3 py-2 text-slate-800">{filled(t.words, parts, t.parts)}</p>
        <Button onClick={send} disabled={busy} className="h-11 w-full bg-emerald-600 text-white hover:bg-emerald-700" data-testid="wa-template-send">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Send. WhatsApp charges for it</Button>
      </div>}
    </div>
  );
}

function Composer({ d, draft, setDraft, due, onSent }) {
  const [busy, setBusy] = useState(false);
  const box = useRef(null), pick = useRef(null);
  useEffect(() => { const el = box.current; if (el) { el.style.height = 'auto'; el.style.height = `${Math.min(el.scrollHeight, 160)}px`; } }, [draft]);
  const run = async (fn) => { setBusy(true); try { await fn(); setDraft(''); onSent(); } catch (e) { toast.error(errText(e, 'Could not send it')); } finally { setBusy(false); } };
  const send = () => { if (draft.trim() && !busy) run(() => whatsappAPI.send(d.phone, { text: draft, ...(due ? { due_key: due } : {}) })); };
  const file = (e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) run(() => whatsappAPI.sendFile(d.phone, f, draft)); };
  return (
    <div className="flex items-end gap-2 border-t border-slate-200 bg-white px-3 py-2 pb-[max(0.5rem,env(safe-area-inset-bottom))]">
      <input ref={pick} type="file" accept="application/pdf,image/jpeg,image/png,video/mp4,.docx,.xlsx" className="hidden" onChange={file} data-testid="wa-file" />
      <Button variant="ghost" size="icon" className="h-11 w-11 shrink-0 text-slate-500" disabled={busy} aria-label="Send a photo or a file" onClick={() => pick.current?.click()}><Paperclip className="h-5 w-5" /></Button>
      <textarea ref={box} rows={1} value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && window.matchMedia('(pointer: fine)').matches) { e.preventDefault(); send(); } }} placeholder="Write a message" aria-label="Message" className="max-h-40 min-h-[44px] flex-1 resize-none rounded-2xl border border-slate-300 bg-white px-4 py-2.5 text-sm outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/25" data-testid="wa-text" />
      <Button size="icon" className="h-11 w-11 shrink-0 rounded-full bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy || !draft.trim()} aria-label="Send" onClick={send} data-testid="wa-send">{busy ? <Loader2 className="h-5 w-5 animate-spin" /> : <SendHorizontal className="h-5 w-5" />}</Button>
    </div>
  );
}

export default function Chat({ phone, text = '', due = '', onBack, onChanged }) {
  const { can, user } = useAuth();
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState('');
  const [draft, setDraft] = useState(text);
  const [older, setOlder] = useState([]);
  const [more, setMore] = useState(false);
  const end = useRef(null), seen = useRef('');
  const load = useCallback(() => whatsappAPI.chat(phone).then((r) => { setD(r.data); setFailed(''); return r.data; }).catch((e) => setFailed(errText(e, 'Could not open the chat'))), [phone]);
  useEffect(() => { setD(null); setOlder([]); setDraft(text); load().then((x) => setMore(!!x?.more)); }, [load, text]);
  useEffect(() => { const t = setInterval(() => { if (document.visibilityState !== 'hidden') load(); }, 6000); return () => clearInterval(t); }, [load]);          // somebody may be writing right now
  const last = d?.messages[d.messages.length - 1];
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }); }, [last?.id]);
  useEffect(() => {        // read here: no longer new
    if (last && last.dir === 'in' && seen.current !== last.id) { seen.current = last.id; whatsappAPI.seen(phone).then(() => onChanged?.()).catch(() => {}); }
  }, [last, phone]);          // eslint-disable-line react-hooks/exhaustive-deps
  const days = useMemo(() => { const all = [...older, ...(d?.messages || []).filter((m) => !older.some((o) => o.id === m.id))], out = []; all.forEach((m) => { const k = dayOf(m.at); if (out[out.length - 1]?.k !== k) out.push({ k, title: dayTitle(m.at), list: [] }); out[out.length - 1].list.push(m); }); return out; }, [d, older]);
  if (failed && !d) return <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-sm text-slate-600"><p>{failed}</p><Button variant="outline" onClick={onBack}>Back to the chats</Button></div>;
  if (!d) return <Loading />;
  const send = can('module_whatsapp', 'create'), lead = d.known.some((k) => k.kind === 'lead' || k.kind === 'customer');
  const back = async () => { const r = await whatsappAPI.chat(phone, (older[0] || d.messages[0])?.at); setOlder((o) => [...r.data.messages, ...o]); setMore(r.data.more); };
  const makeLead = async () => { try { await whatsappAPI.makeLead(phone); toast.success('Added to Leads'); load(); } catch (e) { toast.error(errText(e)); } };
  const auto = async () => { try { await whatsappAPI.change(phone, { no_auto: !d.no_auto }); toast.success(d.no_auto ? 'They get reminders again' : 'They get no more reminders'); load(); } catch (e) { toast.error(errText(e)); } };
  return (
    <div className="flex h-full min-h-0 flex-col bg-slate-50" data-testid="wa-chat">
      <header className="flex items-center gap-2 border-b border-slate-200 bg-white px-2 py-2 sm:px-3">
        <Button variant="ghost" size="icon" className="h-10 w-10 shrink-0 lg:hidden" aria-label="Back to the chats" onClick={onBack} data-testid="wa-back"><ArrowLeft className="h-5 w-5" /></Button>
        <div className="min-w-0 flex-1"><p className="truncate font-['Outfit'] text-base font-semibold text-slate-900" data-testid="wa-name">{d.name}</p><p className="truncate text-xs text-slate-500">{d.name !== d.number ? d.number : d.known.length ? 'No name yet' : 'Not in our records'}{d.no_auto ? ', no reminders' : ''}</p></div>
        <Button asChild variant="ghost" size="icon" className="h-10 w-10 shrink-0 text-slate-600"><a href={`tel:+${phone}`} aria-label="Call"><Phone className="h-5 w-5" /></a></Button>
        <DropdownMenu><DropdownMenuTrigger asChild><Button variant="ghost" size="icon" className="h-10 w-10 shrink-0 text-slate-600" aria-label="More"><MoreVertical className="h-5 w-5" /></Button></DropdownMenuTrigger>
          <DropdownMenuContent align="end">{!lead && d.indian && can('module_leads', 'create') && <DropdownMenuItem onSelect={makeLead}>Make them a lead</DropdownMenuItem>}{send && <DropdownMenuItem onSelect={auto}>{d.no_auto ? 'Send reminders again' : 'No reminders to them'}</DropdownMenuItem>}<DropdownMenuItem asChild><a data-device="" href={`https://wa.me/${phone}`} target="_blank" rel="noreferrer">Open in the phone’s WhatsApp</a></DropdownMenuItem></DropdownMenuContent></DropdownMenu>
      </header>
      {(d.known.length > 0 || d.owed || (!lead && d.indian)) && <div className="flex gap-1.5 overflow-x-auto border-b border-slate-200 bg-white px-3 py-2">
        {d.owed && <Link to="/dashboard/credits?section=dues" className="shrink-0"><Chip tone={d.owed.late > 0 ? 'red' : 'amber'}>Owes {money(d.owed.amount)}{d.owed.late > 0 ? `, ${d.owed.late} days late` : ''}</Chip></Link>}
        {d.known.map((k) => (k.link ? <Link key={k.link} to={k.link} className="shrink-0"><Chip tone={k.kind === 'lead' ? 'green' : 'slate'}>{k.what}</Chip></Link> : <Chip key={k.what} className="shrink-0">{k.what}</Chip>))}
        {!d.known.length && d.indian && can('module_leads', 'create') && <button type="button" onClick={makeLead} className="shrink-0" data-testid="wa-make-lead"><Chip tone="green"><UserPlus className="h-3 w-3" />Make them a lead</Chip></button>}
      </div>}
      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3 sm:px-5">
        {more && <div className="mb-3 text-center"><Button variant="outline" size="sm" onClick={back}>Older messages</Button></div>}
        {!days.length && <p className="py-10 text-center text-sm text-slate-500">Nothing written yet.</p>}
        {days.map((g) => <section key={g.k} className="mb-4"><p className="mb-2 text-center text-xs text-slate-500">{g.title}</p><ul className="space-y-1.5">{g.list.map((m) => <Bubble key={m.id} m={m} />)}</ul></section>)}
        <div ref={end} />
      </div>
      {!send ? <p className="border-t border-slate-200 bg-white px-4 py-3 text-sm text-slate-500">Your role can read the chats, not answer them.</p> : d.open ? <Composer d={d} draft={draft} setDraft={setDraft} due={due} onSent={() => { load(); onChanged?.(); }} /> : <Approved d={d} draft={draft} admin={user?.role === 'admin'} onSent={() => { load(); onChanged?.(); }} />}
    </div>
  );
}
