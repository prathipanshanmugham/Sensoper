/* Service visits: the ones planned, the ones that fall due, and the reminders to send to customers. */
import { useCallback, useEffect, useState } from 'react';
import { CalendarCheck2 } from 'lucide-react';
import { toast } from 'sonner';
import { amcAPI } from '../../utils/api';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import { Card, Empty, Loading, box, errText, fmtDate } from '../kit/PageBits';
import { money } from '../accounts/bits';
import { PlanVisitDialog, VisitDoneDialog } from './AmcDialogs';
import { VisitRow, cancelVisit } from './ContractSheet';

export default function VisitsTab({ canEdit, manager, onOpen, onChanged }) {
  const [d, setD] = useState(null);
  const [days, setDays] = useState('30');
  const [plan, setPlan] = useState(null);          // { contract, visit?, day? }
  const [done, setDone] = useState(null);
  const load = useCallback(async () => {
    const [s, b, o] = await Promise.allSettled([amcAPI.schedule(), manager ? amcAPI.batching(Number(days)) : Promise.resolve({ data: null }), amcAPI.outbox(true)]);
    if (s.status === 'rejected') toast.error(errText(s.reason, 'Could not load the visits'));
    setD({ planned: s.value?.data || [], due: b.value?.data || null, send: o.value?.data?.rows || [] });
  }, [manager, days]);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['amc'], load);
  const changed = () => { load(); onChanged?.(); };
  if (!d) return <Loading />;
  const areas = (d.due?.clusters || []).map((g) => ({ ...g, contracts: g.contracts.filter((c) => !c.already_scheduled) })).filter((g) => g.contracts.length);
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2" data-testid="amc-visits-tab">
      <Card title="Planned" className="!px-0 !pb-0 [&>div:first-child]:px-4" testid="amc-schedule-card">
        {d.planned.length ? <ul className="divide-y divide-slate-100">{d.planned.map((v) => <VisitRow key={v.id} v={v} showCustomer can={canEdit} onOpen={() => onOpen(v.contract_id)} onDone={setDone} onMove={(x) => setPlan({ contract: { id: x.contract_id, customer_name: x.customer_name }, visit: x })} onCancel={manager ? (x) => cancelVisit(x, changed) : undefined} />)}</ul> : <div className="px-4 pb-4"><Empty icon={CalendarCheck2} title="No visit is planned" text="Plan one from the list of visits due, or from a contract." /></div>}
      </Card>
      <div className="space-y-4">
        {manager && <Card title="Due, not planned yet" action={<select value={days} onChange={(e) => setDays(e.target.value)} aria-label="Due within" className={box('h-10 w-auto pr-8')} data-testid="amc-batching-days">{['14', '30', '60', '90'].map((x) => <option key={x} value={x}>Next {x} days</option>)}</select>} testid="amc-batching-card">
          {areas.length ? <div className="space-y-4">{areas.map((g) => <div key={g.cluster}><p className="text-sm font-medium text-slate-900">{g.cluster}{g.contracts.length > 1 && <span className="font-normal text-slate-600">, {g.contracts.length} in one trip{g.saving > 0 ? ` saves ${money(g.saving)}` : ''}</span>}</p><ul className="mt-1 divide-y divide-slate-100">{g.contracts.map((c) => <li key={c.contract_id} className="flex items-center justify-between gap-3 py-2"><button type="button" onClick={() => onOpen(c.contract_id)} className="min-w-0 text-left text-sm text-slate-800 hover:underline">{c.customer_name}<span className="block text-xs text-slate-500">Due {fmtDate(c.due_date)}{c.distance_km != null ? `, ${Math.round(c.distance_km)} km away` : ''}</span></button><Button variant="outline" className="h-10 shrink-0" onClick={() => setPlan({ contract: { id: c.contract_id, customer_name: c.customer_name }, day: g.suggested_date })} data-testid={`amc-cluster-contract-${c.contract_id}`}>Plan</Button></li>)}</ul></div>)}</div> : <p className="text-sm text-slate-500" data-testid="amc-batching-empty">Nothing falls due in the next {days} days.</p>}
        </Card>}
        {d.send.length > 0 && <Card title="Tell the customer" sub="Reminders waiting to be sent" testid="amc-outbox-card"><ul className="divide-y divide-slate-100">{d.send.map((n) => <li key={n.id} className="py-3 first:pt-1" data-testid={`amc-outbox-${n.id}`}><p className="text-sm font-medium text-slate-900">{n.customer_name}<span className="block text-xs font-normal text-slate-500">{n.phone ? `Send on ${fmtDate(n.notify_at)}` : 'No phone number on the contract'}</span></p><div className="mt-2 flex flex-wrap gap-2">{n.whatsapp_url && <a href={n.whatsapp_url} target="_blank" rel="noreferrer" className="inline-flex h-10 items-center rounded-md bg-emerald-600 px-3 text-sm font-medium text-white hover:bg-emerald-700" data-testid={`amc-outbox-wa-${n.id}`}>WhatsApp</a>}{n.sms_url && <a href={n.sms_url} className="inline-flex h-10 items-center rounded-md border border-slate-300 px-3 text-sm">SMS</a>}<Button variant="ghost" className="h-10" onClick={() => amcAPI.outboxSent(n.id).then(load).catch((e) => toast.error(errText(e, 'Could not save')))} data-testid={`amc-outbox-sent-${n.id}`}>Mark as sent</Button></div></li>)}</ul></Card>}
      </div>
      <PlanVisitDialog contract={plan?.contract} visit={plan?.visit} day={plan?.day} onClose={() => setPlan(null)} onDone={changed} />
      <VisitDoneDialog visit={done} onClose={() => setDone(null)} onDone={changed} />
    </div>
  );
}
