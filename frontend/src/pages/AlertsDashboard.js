/* Alerts: projects where money is being lost, is late, or work has stopped, and what to do about each. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, ChevronRight, Loader2, Settings2 } from 'lucide-react';
import { toast } from 'sonner';
import { alertsAPI, thresholdsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../components/ui/dialog';
import { Card, Empty, Field, Loading, PageHeader, PillTabs, Tile, Tiles, errText, inputCls } from '../components/kit/PageBits';
import { useLiveRefresh } from '../lib/liveSync';
import { money, num } from '../components/accounts/bits';

const GROUPS = { money: ['Payments late', ['payment_delay']], price: ['Price and margin', ['low_margin', 'underpriced_quote', 'price_incomplete', 'cost_unknown', 'material_variance']], time: ['Taking too long', ['project_delay', 'approval_delay']] };
const LIMITS = [['min_margin_pct', 'Warn when the margin is below (%)'], ['underpriced_margin_pct', 'Serious when it is below (%)'], ['payment_delay_days', 'Days a finished job may stay unpaid'], ['max_project_duration_days', 'Days an installation may take'], ['max_material_variance_pct', 'Material used beyond the estimate (%)']];
const DOT = { high: 'bg-rose-500', medium: 'bg-amber-500', low: 'bg-slate-300' };

export default function AlertsDashboard() {
  const { can } = useAuth();
  const [d, setD] = useState(null);
  const [show, setShow] = useState('all');
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => alertsAPI.getDashboard().then((r) => setD(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the alerts')); setD((x) => x || { projects: [], thresholds: {}, alerts_by_type: {} }); }), []);
  useEffect(() => { load(); }, [load]);
  useLiveRefresh(['projects', 'money', 'inventory'], load);
  if (!d) return <Loading />;
  const sum = (k, key) => GROUPS[k][1].reduce((t, x) => t + (d.alerts_by_type[x]?.[key] || 0), 0);
  const rows = d.projects.map((p) => ({ ...p, alerts: p.alerts.filter((a) => show === 'all' || GROUPS[show][1].includes(a.type)) })).filter((p) => p.alerts.length);
  const save = async () => {
    const bad = LIMITS.find(([k]) => !(num(f[k]) >= 0));
    if (bad) { toast.error(`Enter a number for “${bad[1]}”`); return; }
    setBusy(true);
    try { await thresholdsAPI.update(Object.fromEntries(LIMITS.map(([k]) => [k, num(f[k])]))); setF(null); toast.success('Limits saved'); load(); } catch (e) { toast.error(errText(e, 'Could not save the limits')); } finally { setBusy(false); }
  };
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="alerts-page">
      <PageHeader icon={AlertTriangle} title="Alerts">{can('module_alerts', 'edit') && <Button variant="outline" className="h-11" onClick={() => setF({ ...d.thresholds })} data-testid="threshold-settings-btn"><Settings2 className="mr-1.5 h-4 w-4" />Limits</Button>}</PageHeader>
      <Tiles>
        <Tile label="Payments late" value={money(Math.round(d.unpaid || 0))} sub={sum('money', 'count') ? `${sum('money', 'count')} finished ${sum('money', 'count') === 1 ? 'job' : 'jobs'}, over ${d.thresholds.payment_delay_days} days` : 'None'} onClick={() => setShow('money')} testid="alert-late" />
        <Tile label="Lost on low margins" value={money(Math.round(d.total_leakage || 0))} sub={`Short of the ${d.thresholds.min_margin_pct}% you want`} onClick={() => setShow('price')} testid="alert-margin" />
        <Tile label="Taking too long" value={sum('time', 'count')} sub={sum('time', 'count') ? 'Installations and approvals' : 'None'} onClick={() => setShow('time')} testid="alert-time" />
      </Tiles>
      <PillTabs tabs={[['all', 'All'], ...Object.entries(GROUPS).map(([k, [l]]) => [k, l])]} value={show} onChange={setShow} label="Which alerts" testid="alerts-tab" />
      {rows.length === 0 ? <Empty icon={AlertTriangle} title="Nothing needs attention" text={show === 'all' ? 'A late payment, a thin margin or a stuck installation shows up here by itself.' : undefined} /> : (
        <Card className="!p-0" testid="top-risks"><ul className="divide-y divide-slate-100">{rows.map((p) => (
          <li key={p.id}><Link to={`/dashboard/projects/${p.id}`} className="flex items-start gap-3 px-4 py-3 hover:bg-slate-50" data-testid={`view-project-${p.id}`}>
            <span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">{p.customer || 'No name'} <span className="font-normal text-slate-500">{p.ref}</span></span>
              {p.alerts.map((a, i) => <span key={i} className="mt-1.5 flex gap-2 text-sm text-slate-700"><span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${DOT[a.severity]}`} /><span>{a.message}{a.to_do && <span className="block text-xs text-slate-500">{a.to_do}</span>}</span></span>)}</span>
            <ChevronRight className="mt-1 h-4 w-4 shrink-0 text-slate-300" /></Link></li>))}</ul></Card>
      )}
      <Dialog open={!!f} onOpenChange={(o) => !o && setF(null)}>
        <DialogContent className="max-h-[92dvh] max-w-md overflow-y-auto" data-testid="threshold-settings">
          <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">When should it warn?</DialogTitle><DialogDescription className="sr-only">Limits for the alerts</DialogDescription></DialogHeader>
          <div className="space-y-3">{f && LIMITS.map(([k, l]) => <Field key={k} label={l}><input type="number" min="0" step="any" inputMode="decimal" value={f[k] ?? ''} onChange={(e) => setF((x) => ({ ...x, [k]: e.target.value }))} className={inputCls} data-testid={`limit-${k}`} /></Field>)}</div>
          <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={() => setF(null)}>Cancel</Button><Button className="h-11" disabled={busy} onClick={save} data-testid="save-thresholds-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
