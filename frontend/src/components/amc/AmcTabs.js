/* Who to offer a maintenance contract to, and the quotations already given. */
import { useCallback, useEffect, useState } from 'react';
import { BellRing, FileSignature, MoreHorizontal, Phone } from 'lucide-react';
import { toast } from 'sonner';
import { amcAPI } from '../../utils/api';
import { useLiveRefresh } from '../../lib/liveSync';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../ui/dropdown-menu';
import { Card, Chip, Empty, Field, Loading, errText, fmtDate, inputCls, todayISO } from '../kit/PageBits';
import { money } from '../accounts/bits';
import { plantOf } from './amcCommon';
import { PlanCards } from './QuoteBuilder';
import { amcQuoteMessage, generateAmcQuotePDF } from '../../utils/amcPdf';
import { openWhatsApp } from '../../lib/whatsapp';

const QUOTE = { draft: ['Not sent', 'slate'], sent: ['Sent', 'blue'], accepted: ['Accepted', 'green'], declined: ['Said no', 'red'] };

function Row({ title, chip, detail, phone, children, testid }) {
  return (
    <li className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center" data-testid={testid}>
      <span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-900">{title}{chip}</span><span className="block text-xs text-slate-500">{detail}</span></span>
      <span className="flex flex-wrap gap-2">{phone && <a href={`tel:${phone}`} aria-label={`Call ${title}`} className="inline-flex h-10 items-center rounded-md border border-slate-300 px-3 text-sm text-slate-800"><Phone className="mr-1.5 h-4 w-4" />Call</a>}{children}</span>
    </li>
  );
}

export function OffersTab({ canEdit, manager, onQuote, onContract }) {
  const [d, setD] = useState(null);
  const load = useCallback(async () => {
    const [o, f] = await Promise.allSettled([amcAPI.offers(), amcAPI.followUps()]);
    setD({ ...(o.value?.data || { rows: [] }), asked: f.value?.data?.rows || [] });
  }, []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['amc', 'projects'], load);
  const flag = async (o, action) => { try { await amcAPI.flagOffer(o.source_type, o.source_id, action); toast.success(action === 'later' ? 'You will be reminded later' : 'Taken off the list'); load(); } catch (e) { toast.error(errText(e, 'Could not save')); } };
  if (!d) return <Loading />;
  const askedIds = d.asked.map((x) => x.project_id), rows = d.rows.filter((o) => !askedIds.includes(o.source_id));
  return (
    <div className="space-y-4" data-testid="amc-offers-tab">
      {d.asked.length > 0 && <Card title="Asked for a contract" className="!px-0 !pb-0 [&>div:first-child]:px-4" testid="amc-followups-card"><ul className="divide-y divide-slate-100">{d.asked.map((p) => <Row key={p.project_id} testid={`amc-followup-${p.project_id}`} title={p.customer_name} phone={p.phone} detail={[p.system_size_kw ? `${p.system_size_kw} kW` : null, p.district, p.reference_number, p.interest?.set_by ? `noted by ${p.interest.set_by}` : null].filter(Boolean).join(', ')}>{canEdit && <Button variant="outline" className="h-10" onClick={() => onQuote({ source_type: 'project', source_id: p.project_id, customer_name: p.customer_name, phone: p.phone || '', district: p.district || '', system_capacity_kw: p.system_size_kw || '' })}>Make a quotation</Button>}{manager && <Button className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => onContract({ project_id: p.project_id })} data-testid={`amc-followup-convert-${p.project_id}`}>Make the contract</Button>}</Row>)}</ul></Card>}
      {rows.length > 0 ? <Card title="Old enough for a contract" sub={`Plants that have run ${d.offer_after_years} years, or will within ${d.offer_lead_days} days, with no contract`} className="!px-0 !pb-0 [&>div:first-child]:px-4"><ul className="divide-y divide-slate-100">{rows.map((o) => <Row key={`${o.source_type}-${o.source_id}`} testid={`amc-offer-${o.source_id}`} title={o.customer_name} phone={o.phone} chip={o.quote ? <Chip tone="blue">Quotation given</Chip> : o.state === 'due' ? <Chip tone="amber">Due</Chip> : <Chip>{`From ${fmtDate(o.due_on)}`}</Chip>} detail={[plantOf(o), `running since ${fmtDate(o.commissioned_on)}`, o.district].filter(Boolean).join(', ')}>
        {canEdit && <><Button className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => onQuote({ source_type: o.source_type, source_id: o.source_id, customer_name: o.customer_name, phone: o.phone || '', district: o.district || '', system_capacity_kw: o.system_capacity_kw, system_type: o.system_type || 'on-grid', commissioning_date: o.commissioned_on })} data-testid={`amc-offer-quote-${o.source_id}`}>Make a quotation</Button>
          <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" className="h-10 px-3" aria-label="More"><MoreHorizontal className="h-4 w-4" /></Button></DropdownMenuTrigger><DropdownMenuContent align="end"><DropdownMenuItem onSelect={() => flag(o, 'later')} data-testid={`amc-offer-later-${o.source_id}`}>Remind me later</DropdownMenuItem><DropdownMenuItem onSelect={() => flag(o, 'not_interested')} data-testid={`amc-offer-no-${o.source_id}`}>Not interested</DropdownMenuItem></DropdownMenuContent></DropdownMenu></>}</Row>)}</ul></Card>
        : !d.asked.length && <Empty icon={BellRing} title="Nobody to offer a contract to right now" text={`A customer shows up here when their plant has run ${d.offer_after_years || 3} years, or when “interested in maintenance” is ticked on a finished project.`} />}
    </div>
  );
}

export function QuotesTab({ brand, canEdit, onChanged, onOpen, reloadKey }) {
  const [rows, setRows] = useState(null);
  const [yes, setYes] = useState(null);
  const [busy, setBusy] = useState('');
  const load = useCallback(() => amcAPI.quotes().then((r) => setRows(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the quotations')); setRows([]); }), []);
  useEffect(() => { load(); }, [load, reloadKey]);
  const pdf = async (q) => {
    setBusy(q.id);
    try { let cp = { company_name: brand?.company_name }; try { cp = (await amcAPI.brand()).data || cp; } catch { /* the name is enough */ } await generateAmcQuotePDF({ quote: q, companyProfile: cp }); } catch (e) { console.error(e); toast.error('Could not make the PDF'); } finally { setBusy(''); }
  };
  const share = (q) => { const phone = String(q.phone || '').replace(/\D/g, ''); openWhatsApp(`https://wa.me/${phone.length === 10 ? `91${phone}` : phone}?text=${encodeURIComponent(amcQuoteMessage(q, brand?.company_name))}`); };
  const mark = async (q, s) => { try { await amcAPI.quoteStatus(q.id, s); toast.success(s === 'sent' ? 'Marked as sent' : 'Noted'); load(); onChanged?.(); } catch (e) { toast.error(errText(e, 'Could not save')); } };
  const accept = async () => {
    setBusy('yes');
    try { const r = await amcAPI.acceptQuote(yes.q.id, { plan_key: yes.plan, start_date: yes.start, duration_months: 12 }); toast.success(`Contract ${r.data.contract.contract_number} made`); setYes(null); load(); onChanged?.(); if (r.data.contract.id) onOpen(r.data.contract.id); }
    catch (e) { toast.error(errText(e, 'Could not make the contract')); } finally { setBusy(''); }
  };
  if (!rows) return <Loading />;
  return (
    <div data-testid="amc-quotes-tab">
      {!rows.length ? <Empty icon={FileSignature} title="No quotations yet" text="Make one with New quotation, or from the Offers tab." /> : <Card className="!p-0"><ul className="divide-y divide-slate-100">{rows.map((q) => {
        const plan = q.calc?.plans?.find((p) => p.key === (q.accepted_plan || q.recommended_plan)), open = !['accepted', 'declined'].includes(q.status), late = open && q.valid_until && q.valid_until < todayISO(), [l, tone] = late ? ['Out of date', 'amber'] : QUOTE[q.status] || [q.status, 'slate'];
        return <Row key={q.id} testid={`amc-quote-row-${q.id}`} title={q.customer_name} chip={<Chip tone={tone} testid={`amc-quote-status-${q.id}`}>{l}</Chip>} detail={[q.quote_number, fmtDate(q.created_at), plantOf(q), plan ? `${plan.name} ${money(plan.total)} a year` : null, q.status === 'accepted' ? q.contract_number : q.valid_until ? `valid until ${fmtDate(q.valid_until)}` : null].filter(Boolean).join(', ')}>
          {canEdit && open && <Button className="h-10 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setYes({ q, plan: q.recommended_plan || 'standard', start: todayISO() })} data-testid={`amc-quote-accept-${q.id}`}>Customer said yes</Button>}
          <Button variant="outline" className="h-10" disabled={busy === q.id} onClick={() => pdf(q)} data-testid={`amc-quote-pdf-${q.id}`}>PDF</Button>
          {(q.phone || (canEdit && open)) && <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" className="h-10 px-3" aria-label="More" data-testid={`amc-quote-more-${q.id}`}><MoreHorizontal className="h-4 w-4" /></Button></DropdownMenuTrigger><DropdownMenuContent align="end">{q.phone && <DropdownMenuItem onSelect={() => share(q)} data-testid={`amc-quote-wa-${q.id}`}>Send on WhatsApp</DropdownMenuItem>}{canEdit && q.status === 'draft' && <DropdownMenuItem onSelect={() => mark(q, 'sent')} data-testid={`amc-quote-sent-${q.id}`}>Mark as sent</DropdownMenuItem>}{canEdit && open && <DropdownMenuItem onSelect={() => mark(q, 'declined')} data-testid={`amc-quote-decline-${q.id}`}>Customer said no</DropdownMenuItem>}</DropdownMenuContent></DropdownMenu>}</Row>;
      })}</ul></Card>}
      <Dialog open={!!yes} onOpenChange={(o) => !o && setYes(null)}>
        <DialogContent className="max-h-[92dvh] max-w-3xl overflow-y-auto" data-testid="amc-accept-dialog">
          <DialogHeader><DialogTitle>Which plan did {yes?.q.customer_name} choose?</DialogTitle><DialogDescription>The contract gets this plan’s price, visits and services.</DialogDescription></DialogHeader>
          {yes && <><PlanCards calc={yes.q.calc} recommended={yes.q.recommended_plan} chosen={yes.plan} onChoose={(k) => setYes((a) => ({ ...a, plan: k }))} compact /><div className="max-w-xs"><Field label="Starts on"><input type="date" value={yes.start} onChange={(e) => setYes((a) => ({ ...a, start: e.target.value }))} className={inputCls} data-testid="amc-accept-start" /></Field></div></>}
          <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={() => setYes(null)}>Cancel</Button><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={accept} disabled={busy === 'yes'} data-testid="amc-accept-confirm">Make contract</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
