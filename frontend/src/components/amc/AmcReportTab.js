/* The maintenance report for a period, to read or to download. */
import { useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { toast } from 'sonner';
import { amcAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../ui/dropdown-menu';
import { Card, Loading, errText, fmtDate } from '../kit/PageBits';
import { money, usePeriod } from '../accounts/bits';
import { qty } from '../stock/ItemPicker';
import { amcReportExcel, amcReportPDF } from '../../utils/amcPdf';

const Rows = ({ title, rows, cols }) => (!rows.length ? null : (
  <Card title={title} className="!px-0 !pb-0 [&>div:first-child]:px-4"><div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-slate-200 text-xs text-slate-500">{cols.map(([h, , right]) => <th key={h} scope="col" className={`whitespace-nowrap px-4 py-2 font-medium ${right ? 'text-right' : 'text-left'}`}>{h}</th>)}</tr></thead>
    <tbody className="divide-y divide-slate-100">{rows.map((r, i) => <tr key={i}>{cols.map(([h, get, right]) => <td key={h} className={`whitespace-nowrap px-4 py-2 text-slate-800 ${right ? 'text-right tabular-nums' : ''}`}>{get(r) || '—'}</td>)}</tr>)}</tbody></table></div></Card>
));

export default function AmcReportTab() {
  const { can } = useAuth();
  const [params, picker] = usePeriod('fy', 'amc-report-period');
  const [r, setR] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { let off = false; amcAPI.report({ start: params.date_from, end: params.date_to }).then((x) => { if (!off) setR(x.data); }).catch((e) => toast.error(errText(e, 'Could not load the report'))); return () => { off = true; }; }, [params]);
  const pdf = async () => { setBusy(true); try { let cp = {}; try { cp = (await amcAPI.brand()).data || cp; } catch { /* the name is enough */ } await amcReportPDF(r, { companyProfile: cp }); } catch (e) { console.error(e); toast.error('Could not make the PDF'); } finally { setBusy(false); } };
  const s = r?.summary, d = (k) => (x) => fmtDate(x[k]);
  return (
    <div className="space-y-4" data-testid="amc-report-tab">
      <div className="flex flex-wrap items-end justify-between gap-2">{picker}{r && can('module_amc', 'export') && <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" className="h-11" disabled={busy} data-testid="amc-report-download"><Download className="mr-1.5 h-4 w-4" />Download</Button></DropdownMenuTrigger><DropdownMenuContent align="end"><DropdownMenuItem onSelect={() => amcReportExcel(r)} data-testid="amc-report-excel">Excel</DropdownMenuItem><DropdownMenuItem onSelect={pdf} data-testid="amc-report-pdf">PDF</DropdownMenuItem></DropdownMenuContent></DropdownMenu>}</div>
      {!r ? <Loading /> : <>
        <div className="grid gap-4 md:grid-cols-2">{[['In this period', [['New contracts', s.new_contracts], ['Renewed', s.renewals], ['Cancelled', s.cancelled], ['Money received', money(s.collected)], ['Visits done', s.visits_done], ['Quotations made', s.quotes_made], ['Quotations won', `${s.quotes_accepted}${s.quote_win_pct == null ? '' : ` (${s.quote_win_pct}% of those decided)`}`]]], ['Today', [['Running contracts', s.active_contracts], ['Looked after', `${qty(s.capacity_kw)} kW`], ['Worth a year, before GST', money(s.yearly_value)], ['To collect', money(s.outstanding)], ['Visits late', s.visits_overdue], ['Ending in 60 days', s.renewals_due_60d], ['Customers to offer one to', s.offers_due]]]].map(([title, rows]) => <Card key={title} title={title}><dl className="divide-y divide-slate-100 text-sm">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-3 py-2"><dt className="text-slate-600">{k}</dt><dd className="font-medium tabular-nums text-slate-900">{v}</dd></div>)}</dl></Card>)}</div>
        <Rows title="Ending in 60 days" rows={r.renewals_due} cols={[['Customer', (x) => x.customer], ['Contract', (x) => x.contract_number], ['Ends', d('end_date')], ['Yearly price', (x) => money(x.yearly_value), true]]} />
        <Rows title="Contracts" rows={r.contracts} cols={[['Customer', (x) => x.customer], ['Contract', (x) => x.contract_number], ['Plan', (x) => x.plan], ['Ends', d('end_date')], ['Now', (x) => x.status], ['Yearly price', (x) => money(x.yearly_value), true], ['Received', (x) => money(x.collected), true], ['To collect', (x) => money(x.outstanding), true]]} />
        <Rows title="Visits" rows={r.visits} cols={[['Day', d('date')], ['Customer', (x) => x.customer], ['Who went', (x) => x.technician], ['', (x) => ({ completed: 'Done', scheduled: 'Planned', overdue: 'Late' }[x.status] || x.status)]]} />
      </>}
    </div>
  );
}
