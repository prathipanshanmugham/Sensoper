/* Accounts → Money in / Money out: every rupee of the period once, whichever page it was entered on. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ExternalLink, MoreVertical, Pencil, Search, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { accountsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../ui/dropdown-menu';
import { Card, Chip, Empty, Loading, errText, fmtDate, box } from '../kit/PageBits';
import { askReason, confirmAction } from '../kit/confirm';
import { Shares, money, usePeriod } from './bits';
import { SpendDialog } from './MoneyDialogs';

const ENTRY = ['operational_expense', 'marketing_expense', 'vendor_payment', 'gst_payment', 'other_payment'];
const VOID = ['sale', 'project', 'credit', 'amc'];

export default function Movements({ side, refresh, onChanged }) {
  const { can } = useAuth();
  const [params, picker] = usePeriod('month', `money-${side}-period`);
  const [d, setD] = useState(null);
  const [find, setFind] = useState('');
  const [kind, setKind] = useState('');
  const [edit, setEdit] = useState(null);
  const isIn = side === 'in';
  const load = useCallback(() => (isIn ? accountsAPI.moneyIn(params) : accountsAPI.moneyOut(params)).then((r) => setD(r.data)).catch((e) => toast.error(errText(e, 'Could not load'))), [isIn, params]);
  useEffect(() => { load(); }, [load, refresh]);
  useEffect(() => { setKind(''); setFind(''); setD(null); }, [side]);
  const rows = useMemo(() => {
    const q = find.trim().toLowerCase();
    return (d?.rows || []).filter((r) => (!kind || r.kind === kind) && (!q || `${r.what} ${r.ref || ''} ${r.project || ''} ${r.by || ''} ${r.reference || ''} ${r.amount}`.toLowerCase().includes(q)));
  }, [d, find, kind]);
  const changed = () => { load(); onChanged?.(); };
  const open = async (r) => {
    try { const e = (await accountsAPI.list({ entry_type: r.kind, date_from: r.day, date_to: r.day })).data.find((x) => x.id === r.id); if (e) setEdit(e); else toast.error('That entry was not found. Reload the page.'); }
    catch (e) { toast.error(errText(e)); }
  };
  const remove = async (r) => {
    try {
      if (VOID.includes(r.kind)) {
        const reason = await askReason({ title: `Remove this ${money(r.amount)} payment?`, message: `From ${r.what}. It stays on record, crossed out, and the amount is due again.`, confirmLabel: 'Remove', placeholder: 'Entered twice, wrong customer…' });
        if (!reason) return;
        toast.success((await accountsAPI.voidReceipt({ kind: r.kind, id: r.id, item: r.item, reason })).data.message);
      } else {
        if (!(await confirmAction({ title: `Delete this ${money(r.amount)} entry?`, message: r.what, confirmLabel: 'Delete', tone: 'danger' }))) return;
        await accountsAPI.delete(r.id); toast.success('Deleted');
      }
      changed();
    } catch (e) { toast.error(errText(e, 'Could not remove it')); }
  };
  if (!d) return <div className="space-y-3"><div className="flex justify-end">{picker}</div><Loading /></div>;
  const notes = isIn ? d.total - d.income : d.total - d.costs;
  return (
    <div className="space-y-4" data-testid={`money-${side}`}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="font-['Outfit'] text-3xl font-semibold tabular-nums tracking-tight text-slate-900" data-testid={`money-${side}-total`}>{money(d.total)}</p>
          <p className="text-xs text-slate-500">{isIn ? 'received' : 'paid out'}{d.rows.length > 0 && ` in ${d.rows.length} ${d.rows.length === 1 ? 'payment' : 'payments'}`}{notes > 0.5 ? `. ${money(notes)} of it is ${isIn ? 'borrowed or put in, not earned' : 'not a running cost (stock, loans, GST)'}` : ''}</p>
        </div>
        {picker}
      </div>
      {d.rows.length === 0 ? <Empty title={isIn ? 'No money received in this period' : 'Nothing paid out in this period'} text="Choose another period, or enter it with the button above." /> : (
        <div className="grid gap-3 lg:grid-cols-3">
          <div className="space-y-3 lg:order-2">
            <Card title={isIn ? 'Where it came from' : 'What it was for'} className={d.by_kind.length < 2 ? 'hidden lg:block' : ''}><Shares rows={d.by_kind} color={isIn ? '#257de0' : '#f47230'} /></Card>
            <Card title="How it was paid" className={d.by_mode.length < 2 ? 'hidden lg:block' : ''}><Shares rows={d.by_mode} color="#94a3b8" /></Card>
          </div>
          <Card className="lg:col-span-2">
            <div className="flex flex-wrap gap-2 pb-2">
              <div className="relative min-w-[10rem] flex-1"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a name, amount or number" className={box('pl-9')} data-testid={`money-${side}-search`} /></div>
              {d.by_kind.length > 1 && <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind" className={box('w-auto pr-8')}><option value="">Everything</option>{d.by_kind.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}</select>}
            </div>
            <ul className="divide-y divide-slate-100">
              {rows.map((r) => {
                const mayEdit = ENTRY.includes(r.kind) && can('module_credits', 'edit'), mayDrop = (ENTRY.includes(r.kind) || VOID.includes(r.kind) || r.kind === 'other_in') && can('module_credits', 'delete');
                const page = r.link && !r.link.startsWith('/dashboard/credits?section=') ? r.link : null;
                return (
                  <li key={`${r.kind}-${r.id}-${r.item ?? ''}`} className="flex items-center gap-2 py-2.5" data-testid={`move-${r.id}`}>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-slate-900">{r.what}</p>
                      <p className="text-xs text-slate-500">{fmtDate(r.day, { day: 'numeric', month: 'short', year: '2-digit' })}, {r.project ? `for ${r.project}` : r.kind_label}{r.ref ? ` ${r.ref}` : ''}{r.reference ? `, ref. ${r.reference}` : ''}{r.by ? `, ${r.by}` : ''}</p>
                    </div>
                    <div className="shrink-0 text-right"><p className={`text-sm font-semibold tabular-nums ${isIn ? 'text-emerald-700' : 'text-slate-900'}`}>{money(r.amount)}</p>{r.mode === 'other' ? <Chip tone="amber">Not noted</Chip> : <p className="text-xs text-slate-500">{r.mode_label}</p>}</div>
                    {(mayEdit || mayDrop || page) ? (
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild><Button variant="ghost" size="icon" className="h-9 w-8 shrink-0 text-slate-400" aria-label={`More for ${r.what}`} data-testid={`move-menu-${r.id}`}><MoreVertical className="h-4 w-4" /></Button></DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          {page && <DropdownMenuItem asChild><Link to={page}><ExternalLink className="mr-2 h-4 w-4" />Open</Link></DropdownMenuItem>}
                          {mayEdit && <DropdownMenuItem onClick={() => open(r)}><Pencil className="mr-2 h-4 w-4" />Change</DropdownMenuItem>}
                          {mayDrop && <DropdownMenuItem onClick={() => remove(r)} className="text-rose-700"><Trash2 className="mr-2 h-4 w-4" />{VOID.includes(r.kind) ? 'Remove payment' : 'Delete'}</DropdownMenuItem>}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    ) : <span className="w-8 shrink-0" />}
                  </li>
                );
              })}
              {!rows.length && <li className="py-6 text-center text-sm text-slate-500">Nothing matches.</li>}
            </ul>
          </Card>
        </div>
      )}
      <SpendDialog open={!!edit} entry={edit} onClose={() => setEdit(null)} onDone={changed} />
    </div>
  );
}
