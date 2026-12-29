/* Reminders that go out by themselves: which, when, in which language, and who gets one today. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, Loader2, Send } from 'lucide-react';
import { toast } from 'sonner';
import { whatsappAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Switch } from '../ui/switch';
import { Card, Chip, Empty, Loading, errText, box } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';
import { Ticks, when } from './bits';

const ABOUT = {
  due: 'To customers with a late bill. Whoever promised a day, asked for time or was called in the last days is left alone.',
  promise: 'In the morning of the day a customer said they would pay.',
  visit: 'Before a planned maintenance visit, on the days chosen with the visit.',
  renewal: '30 days and 7 days before a maintenance contract ends.',
  enquiry: 'At once, when somebody sends an enquiry on the website, with the day we will call.',
};
const sel = box('h-10 w-auto pr-8');

function Kind({ k, may, linked, onSave }) {
  const [open, setOpen] = useState(false);
  const num = (key, low, high, label) => <label className="flex items-center gap-2 text-sm text-slate-700">{label}<input type="number" min={low} max={high} defaultValue={k[key]} disabled={!may} onBlur={(e) => { const v = Number(e.target.value); if (v && v !== k[key]) onSave({ [k.key]: { [key]: v } }); }} className={box('h-9 w-16')} data-testid={`auto-${k.key}-${key}`} /></label>;
  return (
    <li className="px-4 py-3.5" data-testid={`auto-${k.key}`}>
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1"><p className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-900">{k.what}{linked && !k.approved && <Chip tone="amber">Waiting for WhatsApp’s approval</Chip>}</p><p className="mt-0.5 text-sm text-slate-500">{ABOUT[k.key]}</p></div>
        <Switch checked={k.on} disabled={!may} onCheckedChange={(on) => onSave({ [k.key]: { on } })} aria-label={k.what} data-testid={`auto-${k.key}-on`} />
      </div>
      {k.key === 'due' && <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">{num('every', 2, 60, 'Again after days')}{num('most', 1, 20, 'At most times')}</div>}
      {k.today.length > 0 && <div className="mt-2">
        <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex items-center gap-1 text-sm text-emerald-700"><ChevronDown className={`h-4 w-4 transition-transform ${open ? '' : '-rotate-90'}`} />{k.on ? `${k.today.length} today` : `${k.today.length} would get one today`}</button>
        {open && <ul className="mt-1 space-y-1 pl-5 text-sm text-slate-600">{k.today.map((x, n) => <li key={x.name + n}><span className="text-slate-900">{x.name}</span>: {x.why}</li>)}</ul>}
      </div>}
    </li>
  );
}

export default function Reminders({ onChat }) {
  const { can } = useAuth();
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const may = can('module_whatsapp', 'edit');
  const load = useCallback(() => whatsappAPI.reminders().then((r) => setD(r.data)).catch((e) => toast.error(errText(e, 'Could not load the reminders'))), []);
  useEffect(() => { load(); }, [load]);
  if (!d) return <Loading />;
  const save = async (body) => { try { setD((await whatsappAPI.setReminders(body)).data); toast.success('Saved'); } catch (e) { toast.error(errText(e, 'Could not save')); load(); } };
  const waiting = d.kinds.filter((k) => k.on).reduce((n, k) => n + k.today.length, 0);
  const go = async () => {
    if (!(await confirmAction({ title: `Send ${waiting} reminder${waiting === 1 ? '' : 's'} now?`, message: 'They would go by themselves at the hour below. Nobody gets a second one today.', confirmLabel: 'Send now' }))) return;
    setBusy(true);
    try { const r = (await whatsappAPI.sendReminders()).data; toast[r.not_sent ? 'warning' : 'success'](`${r.sent} sent${r.not_sent ? `, ${r.not_sent} not sent` : ''}`); load(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-4" data-testid="wa-reminders">
      {!d.on && <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-950">Nothing is sent until the number is linked under Connection. You can choose the reminders already.</p>}
      <Card title="What goes by itself" sub="All off until you switch them on. Nobody gets two in a day, and whoever answers STOP gets none." className="!px-0 !pb-0 [&>div:first-child]:px-4"><ul className="divide-y divide-slate-100">{d.kinds.map((k) => <Kind key={`${k.key}-${k.every}-${k.most}`} k={k} may={may} linked={d.on} onSave={(auto) => save({ auto })} />)}</ul></Card>
      <Card title="When and how">
        <div className="space-y-3 text-sm text-slate-700">
          <label className="flex flex-wrap items-center justify-between gap-2">Hour, on working days<select value={d.hour} disabled={!may} onChange={(e) => save({ hour: Number(e.target.value) })} className={sel} data-testid="auto-hour">{[8, 9, 10, 11, 12, 14, 16, 18].map((h) => <option key={h} value={h}>{h > 12 ? h - 12 : h}:00 {h >= 12 ? 'pm' : 'am'}</option>)}</select></label>
          <label className="flex flex-wrap items-center justify-between gap-2">Language of these messages<select value={d.language} disabled={!may} onChange={(e) => save({ language: e.target.value })} className={sel} data-testid="auto-language"><option value="en">English</option><option value="ta">தமிழ்</option></select></label>
          <div className="flex items-center justify-between gap-3"><span>A new number that writes becomes a lead</span><Switch checked={d.new_leads} disabled={!may} onCheckedChange={(new_leads) => save({ new_leads })} aria-label="New numbers become leads" data-testid="auto-leads" /></div>
        </div>
        <p className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-500">WhatsApp charges for each of these messages. Answers within 24 hours, and everything written on the phone, are free.</p>
      </Card>
      {may && d.on && waiting > 0 && <Button onClick={go} disabled={busy} variant="outline" className="h-11" data-testid="auto-send">{busy ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Send className="mr-1.5 h-4 w-4" />}Send today’s {waiting} now</Button>}
      {d.last_run && <Card title={`Last time: ${d.last_run.sent} sent${d.last_run.not_sent ? `, ${d.last_run.not_sent} not sent` : ''}`} sub={when(d.last_run.at)}>{d.last_run.failed.length > 0 && <ul className="space-y-1 text-sm text-slate-600">{d.last_run.failed.map((f, n) => <li key={f.name + n}><span className="text-slate-900">{f.name}</span>: {f.why}</li>)}</ul>}</Card>}
      <Card title="Sent by itself" className="!px-0 !pb-0 [&>div:first-child]:px-4">{d.sent.length ? <ul className="divide-y divide-slate-100">{d.sent.map((m, n) => <li key={m.phone + m.at + n}><button type="button" onClick={() => onChat(m.phone)} className="flex w-full items-start gap-3 px-4 py-2.5 text-left hover:bg-slate-50"><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{m.name}</span><span className="line-clamp-2 text-xs text-slate-500">{m.error || m.text}</span></span><span className="flex shrink-0 items-center gap-1 text-xs text-slate-500">{when(m.at)}<Ticks status={m.status} /></span></button></li>)}</ul> : <div className="p-4 pt-0"><Empty title="Nothing sent yet" /></div>}</Card>
      {!may && <p className="text-sm text-slate-500">Ask an admin for the right to change the reminders. <Link to="/dashboard/whatsapp" className="text-emerald-700 hover:underline">Back to the chats</Link></p>}
    </div>
  );
}
