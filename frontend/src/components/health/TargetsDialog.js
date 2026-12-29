/* What the company score is measured against: sales targets for the company and each branch, the limits, and how much each part counts. */
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { healthAPI, locationsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Field, errText, inputCls } from '../kit/PageBits';
import { num } from '../accounts/bits';

const TARGETS = [['target_margin_pct', 'Margin you want (%)'], ['minimum_acceptable_margin_pct', 'Lowest margin you accept (%)'], ['avg_ticket_target', 'Average sale you want (₹)'], ['target_conversion_pct', 'Quotations won (%)'], ['max_collection_days', 'Days to collect money'], ['max_overdue_pct', 'Dues that may be late (%)'], ['on_time_delivery_pct', 'Projects on time (%)']];
const WEIGHTS = [['sales_growth', 'Sales and growth'], ['profitability', 'Profit'], ['cash_collections', 'Collecting money'], ['operations', 'Work and stock'], ['team_compliance', 'Team']];

export default function TargetsDialog({ open, onClose, onSaved }) {
  const [f, setF] = useState(null);
  const [branches, setBranches] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    healthAPI.getConfig().then((r) => setF({ targets: { ...r.data.targets }, weights: { ...r.data.weights }, location_targets: { ...(r.data.location_targets || {}) } })).catch((e) => { toast.error(errText(e, 'Could not load the targets')); onClose(); });
    locationsAPI.list().then((r) => setBranches((r.data || []).filter((l) => l.active !== false))).catch(() => {});
  }, [open, onClose]);
  if (!open) return null;
  const set = (part, k) => (e) => setF((x) => ({ ...x, [part]: { ...x[part], [k]: e.target.value } }));
  const total = f ? WEIGHTS.reduce((t, [k]) => t + (num(f.weights[k]) || 0), 0) : 0;
  const box = (part, k, label, hint) => <Field key={k} label={label} hint={hint}><input type="number" min="0" step="any" inputMode="decimal" value={f[part][k] ?? ''} onChange={set(part, k)} className={inputCls} data-testid={`target-${k}`} /></Field>;
  const save = async () => {
    const need = [['monthly_revenue_target', 'Monthly sales target'], ...TARGETS].find(([k]) => !(num(f.targets[k]) >= 0)) || WEIGHTS.find(([k]) => !(num(f.weights[k]) >= 0));
    if (need) { toast.error(`Enter a number for “${need[1]}”`); return; }
    if (Math.round(total) !== 100) { toast.error(`The five parts should add up to 100. They are ${Math.round(total)} now.`); return; }
    const nums = (o, keys) => Object.fromEntries(keys.map((k) => [k, num(o[k])]));
    setBusy(true);
    try {
      await healthAPI.updateConfig({ targets: nums(f.targets, ['monthly_revenue_target', ...TARGETS.map(([k]) => k)]), weights: nums(f.weights, WEIGHTS.map(([k]) => k)), location_targets: Object.fromEntries(Object.entries(f.location_targets).filter(([, v]) => num(v) > 0).map(([k, v]) => [k, num(v)])) });
      toast.success('Targets saved'); onSaved(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save the targets')); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[92dvh] max-w-lg flex-col gap-0 p-0" data-testid="targets-dialog">
        <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="font-['Outfit']">Targets</DialogTitle><DialogDescription className="text-xs">Home, the CEO report and the score use these.</DialogDescription></DialogHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">{!f ? <Loader2 className="mx-auto h-5 w-5 animate-spin text-emerald-600" /> : <>
          {box('targets', 'monthly_revenue_target', 'Sales in a month, whole company (₹)')}
          {branches.length > 1 && <div><p className="mb-2 text-sm font-medium text-slate-800">A branch’s own target (₹)</p><div className="grid grid-cols-2 gap-3">{branches.map((b) => box('location_targets', b.id, b.name, 'Blank = the company’s'))}</div></div>}
          <div><p className="mb-2 text-sm font-medium text-slate-800">Limits</p><div className="grid grid-cols-2 gap-3">{TARGETS.map(([k, l]) => box('targets', k, l))}</div></div>
          <div><p className="mb-2 text-sm font-medium text-slate-800">How much each part counts (%)</p><div className="grid grid-cols-2 gap-3">{WEIGHTS.map(([k, l]) => box('weights', k, l))}</div><p className={`mt-1 text-xs ${Math.round(total) === 100 ? 'text-slate-500' : 'font-medium text-amber-800'}`}>Together {Math.round(total)}{Math.round(total) === 100 ? '' : '; it should be 100'}</p></div>
        </>}</div>
        <DialogFooter className="flex-row justify-end gap-2 border-t border-slate-100 px-5 py-3"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy || !f} onClick={save} data-testid="targets-save">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
