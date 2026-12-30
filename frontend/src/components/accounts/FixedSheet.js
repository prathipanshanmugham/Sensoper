/* One fixed cost: what it is, each due day with what was paid, and changing, stopping or taking it off the list. */
import { useCallback, useEffect, useState } from 'react';
import { MoreVertical } from 'lucide-react';
import { toast } from 'sonner';
import { fixedAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../ui/dropdown-menu';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';
import { Chip, Loading, errText, fmtDate, todayISO } from '../kit/PageBits';
import { askReason, confirmAction } from '../kit/confirm';
import { modeLabel, money } from './bits';

const D = { day: 'numeric', month: 'short' }, DY = { day: 'numeric', month: 'short', year: 'numeric' };
const STATE = { paid: ['Paid', 'green'], part: ['Part paid', 'amber'], late: ['Missed', 'red'], due: ['To pay', 'amber'], later: ['To come', 'slate'], skipped: ['Wasn’t due', 'slate'] };

export default function FixedSheet({ id, refresh, onClose, onPay, onEdit, onChanged }) {
  const { can } = useAuth();
  const [c, setC] = useState(null);
  const load = useCallback(() => (id ? fixedAPI.get(id).then((r) => setC(r.data)).catch((e) => { toast.error(errText(e, 'Could not open it')); onClose(); }) : null), [id, onClose]);
  useEffect(() => { setC(null); }, [id]);
  useEffect(() => { load(); }, [load, refresh]);
  const may = can('module_credits', 'create'), edit = can('module_credits', 'edit'), drop = can('module_credits', 'delete');
  const go = async (what) => { try { toast.success((await what()).data.message); load(); onChanged(); } catch (e) { toast.error(errText(e, 'That didn’t work')); } };
  const skip = async (d) => { const why = await askReason({ title: `Wasn’t ${c.name} due for ${d.label}?`, message: 'It is then no longer missing.', confirmLabel: 'It wasn’t due', placeholder: 'A free month, the shop was closed…', tone: 'default' }); if (why) go(() => fixedAPI.skip(id, [d.due], why)); };
  const stop = async () => {
    if (c.stopped) { go(() => fixedAPI.change(id, { ends_on: '' })); return; }
    if (await confirmAction({ title: `Stop ${c.name}?`, message: `Nothing more is due after today. What was paid stays${c.open.some((d) => d.state === 'late') ? ', and what isn’t entered yet stays on the list' : ''}.`, confirmLabel: 'Stop it' })) go(() => fixedAPI.change(id, { ends_on: todayISO() }));
  };
  const remove = async () => {
    if (!(await confirmAction({ title: `Take ${c.name} off the list?`, message: `${c.payments ? `Its ${c.payments === 1 ? 'payment stays' : `${c.payments} payments stay`} in the expenses. ` : ''}To end it and keep its history, choose Stop instead.`, confirmLabel: 'Take it off', tone: 'danger' }))) return;
    try { toast.success((await fixedAPI.remove(id)).data.message); onClose(); onChanged(); } catch (e) { toast.error(errText(e, 'Could not take it off')); }
  };
  const undo = async (e) => { if (await confirmAction({ title: `Delete this ${money(e.amount)} payment?`, message: `${e.what}, ${fmtDate(e.day, DY)}. It is taken out of the expenses, and the day is open again.`, confirmLabel: 'Delete', tone: 'danger' })) go(() => fixedAPI.undo(id, e.id)); };
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-md" data-testid="fixed-sheet">
        <SheetHeader className="text-left"><SheetTitle className="pr-6 font-['Outfit']">{c?.name || 'Fixed cost'}</SheetTitle>
          <SheetDescription className="text-xs">{c ? [`${c.varies ? 'About ' : ''}${money(c.amount)} ${c.every_label}`, c.payee && `to ${c.payee}`, c.branch ? `for ${c.branch}` : 'shared by every branch'].filter(Boolean).join(', ') : 'Loading'}</SheetDescription></SheetHeader>
        {!c ? <Loading /> : <div className="mt-4 space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            {c.stopped ? <Chip>Stopped on {fmtDate(c.ends_on, DY)}</Chip> : c.next_due && <Chip tone="blue">Next due {fmtDate(c.next_due, DY)}</Chip>}
            <Chip>{c.kind_label}</Chip>{c.paid_by && <Chip>{modeLabel(c.paid_by)}</Chip>}
          </div>
          {c.note && <p className="whitespace-pre-line rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700">{c.note}</p>}
          <dl className="grid grid-cols-2 gap-3 text-sm"><div><dt className="text-xs text-slate-500">A month</dt><dd className="font-['Outfit'] text-lg font-semibold tabular-nums">{money(c.per_month)}</dd></div><div><dt className="text-xs text-slate-500">Paid this financial year</dt><dd className="font-['Outfit'] text-lg font-semibold tabular-nums">{money(c.paid_year)}</dd></div></dl>
          {(edit || drop) && <div className="flex flex-wrap gap-2">
            {edit && <Button variant="outline" className="h-10" onClick={() => onEdit(c)} data-testid="fixed-edit">Change</Button>}
            {edit && <Button variant="outline" className="h-10" onClick={stop} data-testid="fixed-stop">{c.stopped ? 'Start again' : 'Stop'}</Button>}
            {drop && <Button variant="ghost" className="h-10 text-rose-700 hover:bg-rose-50 hover:text-rose-800" onClick={remove} data-testid="fixed-remove">Take off the list</Button>}
          </div>}
          <ul className="divide-y divide-slate-100 border-t border-slate-100" data-testid="fixed-days">
            {c.days.map((d) => { const [word, tone] = STATE[d.state], open = ['late', 'due', 'part', 'later'].includes(d.state); return (
              <li key={d.due} className="py-3" data-testid={`fixed-day-${d.due}`}>
                <div className="flex items-center gap-2"><span className="text-sm font-medium text-slate-900">{d.label}</span><Chip tone={tone}>{word}</Chip><span className="ml-auto text-sm tabular-nums text-slate-900">{money(d.paid || d.usual)}</span></div>
                <p className="mt-0.5 text-xs text-slate-500">{d.state === 'skipped' ? d.why || 'Marked as not due' : `Due on ${fmtDate(d.due, D)}`}{d.state === 'part' && `, ${money(d.left)} still to pay`}</p>
                {d.entries.map((e) => <div key={e.id} className="mt-1 flex items-center gap-2 text-xs text-slate-600"><span className="min-w-0 flex-1 truncate">{money(e.amount)} on {fmtDate(e.day, D)}{e.paid_by ? `, ${e.paid_by}` : ''}{e.by ? `, by ${e.by}` : ''}</span>
                  {may && <DropdownMenu><DropdownMenuTrigger asChild><button type="button" aria-label={`Change the payment of ${d.label}`} className="-my-1.5 rounded p-2 text-slate-400 hover:bg-slate-100 hover:text-slate-700" data-testid={`fixed-entry-${d.due}`}><MoreVertical className="h-4 w-4" /></button></DropdownMenuTrigger><DropdownMenuContent align="end"><DropdownMenuItem onSelect={() => go(() => fixedAPI.unlink(id, e.id))} data-testid="fixed-unlink">It was for something else</DropdownMenuItem>{drop && <DropdownMenuItem onSelect={() => undo(e)} className="text-rose-700" data-testid="fixed-undo">Delete the payment</DropdownMenuItem>}</DropdownMenuContent></DropdownMenu>}</div>)}
                {may && open && <div className="mt-2 flex gap-2"><Button size="sm" variant={d.state === 'later' ? 'outline' : 'default'} className={`h-9 ${d.state === 'later' ? '' : 'bg-emerald-600 text-white hover:bg-emerald-700'}`} onClick={() => onPay(c, d)} data-testid={`fixed-day-pay-${d.due}`}>{d.state === 'later' ? 'Pay it now' : 'Paid'}</Button><Button size="sm" variant="ghost" className="h-9 text-slate-600" onClick={() => skip(d)} data-testid={`fixed-day-skip-${d.due}`}>{d.state === 'part' ? 'The rest isn’t due' : 'Wasn’t due'}</Button></div>}
                {may && d.state === 'skipped' && <Button size="sm" variant="ghost" className="-ml-3 mt-1 h-9 text-slate-600" onClick={() => go(() => fixedAPI.skip(id, [d.due], '', true))} data-testid={`fixed-day-back-${d.due}`}>It was due after all</Button>}
              </li>); })}
          </ul>
          {c.earlier.length > 0 && <div><p className="text-xs font-medium text-slate-700">Paid before the first due day</p><ul className="mt-1 space-y-1 text-xs text-slate-600">{c.earlier.map((e) => <li key={e.id} className="flex justify-between gap-3"><span className="truncate">{e.what}, {fmtDate(e.day, DY)}</span><span className="tabular-nums">{money(e.amount)}</span></li>)}</ul></div>}
        </div>}
      </SheetContent>
    </Sheet>
  );
}
