/* The price of a project, line by line at what the customer pays, and who pays which part of it. */
import { useEffect, useState } from 'react';
import { ChevronDown, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { marginAPI } from '../../utils/api';
import { taxableOf } from '../../utils/detailedQuotationPDF';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Card, box, errText } from '../kit/PageBits';
import { AdhocTag } from '../AdhocLine';
import { money } from '../accounts/bits';

const Row = ({ label, value, strong, muted, testid }) => <div className={`flex items-baseline justify-between gap-4 py-1.5 text-sm ${strong ? 'font-semibold text-slate-900' : muted ? 'text-slate-500' : 'text-slate-700'}`}><span className="min-w-0">{label}</span><span className="shrink-0 tabular-nums" data-testid={testid}>{value}</span></div>;
const sold = (i) => i.sell_amount ?? ((i.amount ?? (i.unit_price || 0) * (i.quantity || 0)) + (i.margin_amount || 0));

function Margins({ project, onSaved }) {
  const items = project.cost_estimation?.items_breakdown || [];
  const [open, setOpen] = useState(false);
  const [v, setV] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { setV(Object.fromEntries((project.selected_items || []).map((i, n) => [n, String(i.margin_percentage ?? 0)]))); }, [project]);
  if (!items.length) return null;
  const save = async () => {
    setBusy(true);
    try { await marginAPI.update(project.id, Object.entries(v).map(([index, m]) => ({ index: Number(index), margin_percentage: parseFloat(m) || 0 }))); toast.success('Margins saved'); onSaved(); } catch (e) { toast.error(errText(e, 'Could not save the margins')); } finally { setBusy(false); }
  };
  return (
    <div className="mt-3 border-t border-slate-100 pt-3">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900" data-testid="margins-toggle"><ChevronDown className={`h-4 w-4 transition-transform ${open ? '' : '-rotate-90'}`} />Change the margins</button>
      {open && <div className="mt-2 space-y-2">{(project.selected_items || []).map((i, n) => <label key={i.line_id || n} className="flex items-center gap-3 text-sm"><span className="min-w-0 flex-1 truncate">{i.name}</span><input type="number" step="any" value={v[n] ?? ''} onChange={(e) => setV((x) => ({ ...x, [n]: e.target.value }))} className={box('h-9 w-20 text-right')} data-testid={`item-margin-${n}`} /><span className="text-slate-500">%</span></label>)}
        <Button size="sm" className="h-9" onClick={save} disabled={busy} data-testid="update-margins-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save margins</Button></div>}
    </div>
  );
}

export default function PriceCard({ project, onSaved }) {
  const { can } = useAuth();
  const ce = project.cost_estimation || {};
  const items = ce.items_breakdown || project.selected_items || [], other = ce.manual_costs || project.manual_costs || [];
  const subsidy = Math.max((project.price || 0) - (project.net_cost ?? project.price ?? 0), 0);
  if (!(project.price > 0)) return <Card title="Price" testid="price-card"><p className="text-sm text-slate-600">No price yet. Open Edit, choose the system and the materials, and save.</p></Card>;
  return (
    <Card title="Price" testid="price-card">
      <div className="divide-y divide-slate-100">
        <div className="pb-1">
          {(ce.system_cost || 0) > 0 && <Row label={`Solar system${ce.system_size_kw ? `, ${ce.system_size_kw} kW` : ''}${ce.system_package ? ' (package)' : ''}`} value={money(ce.system_cost)} testid="cost-line-system" />}
          {items.map((i, n) => <Row key={i.line_id || i.inventory_item_id || n} label={<>{i.name}{i.quantity !== 1 && ` × ${i.quantity}`} <AdhocTag item={i} /></>} value={money(sold(i))} />)}
          {other.map((c, n) => <Row key={n} label={c.description} value={money((c.amount || 0) + (c.margin_amount || 0))} />)}
        </div>
        <div className="py-1" data-testid="cost-summary-totals">
          <Row label="Before GST" value={money(taxableOf(ce))} muted testid="cost-before-gst" />
          <Row label="GST" value={money(ce.total_gst)} muted testid="cost-gst" />
          {Math.abs(ce.rounding?.adjustment || 0) >= 0.5 && <Row label="Round off" value={money(ce.rounding.adjustment)} muted />}
        </div>
        <div className="pt-2">
          <div className="flex items-baseline justify-between gap-4 font-semibold text-slate-900"><span>Price</span><span className="font-['Outfit'] text-2xl tabular-nums" data-testid="cost-total">{money(project.price)}</span></div>
          {subsidy > 0 && <p className="mt-1 text-sm text-slate-600">{project.subsidy_paid_to === 'us' || project.subsidy_paid_to === 'company'
            ? <>The government pays {money(subsidy)} of it to us as subsidy; the customer pays {money(project.net_cost)}.</>
            : <>The customer pays all of it, then gets {money(subsidy)} subsidy in their own bank account. In the end it costs them {money(project.net_cost)}.</>}</p>}
        </div>
      </div>
      {can('can_set_margin') && !ce.system_package && <Margins project={project} onSaved={onSaved} />}
    </Card>
  );
}
