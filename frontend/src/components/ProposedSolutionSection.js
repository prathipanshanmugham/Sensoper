import { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { Loader2 } from 'lucide-react';
import { inventoryAPI, calcAPI, pricingSlabsAPI } from '../utils/api';
import { Label } from './ui/label';
import { Button } from './ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './ui/select';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from './ui/alert-dialog';
import { computeQuick, projectResult, customItem } from '../utils/solarCalc';
import { GridSolarFlow } from './calc/GridSolarFlow';
import { PumpFlow } from './calc/PumpFlow';

/**
 * Step 4 — Proposed Solution calculator (Iteration 48 rebuild).
 * On-grid / off-grid / hybrid: pure client-side engine (utils/solarCalc.js, mirrored by backend
 * quick_calc.py) recomputes on every keystroke. Solar pump keeps its dedicated hydraulic path.
 * All state lives in the parent form's `proposed_solution`, so it survives step navigation.
 *
 * A saved quotation keeps the price it was saved with. Opening it used to work the price out again at once, with today's rates
 * (or, on a slow line, with no rates at all), and the next Save quietly changed what the customer had been told. Now it says so
 * and changes the price only when asked, or when something in the system is changed.
 */
const rupees = (v) => `₹${Math.round(Number(v) || 0).toLocaleString('en-IN')}`;
const priceOf = (q) => Math.round(Number(q?.total_incl_gst) || (Number(q?.total_cost) || 0) + (Number(q?.total_gst) || 0));
const SYSTEM_TYPES = [
  { value: 'on-grid', label: 'On-Grid (net metering)' },
  { value: 'hybrid', label: 'Hybrid (grid + battery)' },
  { value: 'off-grid', label: 'Off-Grid (battery only)' },
  { value: 'solar-pump', label: 'Solar Pump' },
];
const GRID_KEYS = ['monthly_eb_bill', 'monthly_eb_units_entered', 'tariff_per_unit_manual', 'billing_cycle', 'export_rate', 'network_charge', 'network_charge_basis', 'roof_area_sqft', 'panel_item_id', 'inverter_item_id', 'battery_item_id', 'backup_hours', 'subsidy', 'overrides', 'customer_type', 'pricing_mode', 'panel_mode', 'inverter_mode', 'panel_custom', 'inverter_custom'];
const PUMP_KEYS = ['pump_path', 'required_flow_lpm', 'static_water_level_m', 'bore_casing_diameter_mm', 'daily_operating_hours', 'controller_max_voltage', 'string_voltage_v', '_pump_result', '_pump_warnings', 'pump_hp', 'pump_head_m', 'pump_discharge_lph', 'pump_type'];
const BATTERY_KEYS = ['battery_item_id', 'backup_hours'];
const RESULT_KEYS = ['system_size_kw', 'panel_count', 'battery_count', 'monthly_eb_units', 'tariff_per_unit', 'total_cost', 'net_cost', '_derived', '_quick'];
const filled = (v) => v !== undefined && v !== null && v !== '' && !(typeof v === 'object' && Object.keys(v).length === 0);
const active = (i) => i.active !== false;

export default function ProposedSolutionSection({ value, onChange }) {
  const data = value || {};
  const [lists, setLists] = useState(null);          // panels, inverters, batteries, rates and settings: all of them, or none
  const [failed, setFailed] = useState(false);
  const { panels, inverters, batteries, config, slabDocs } = lists || { panels: [], inverters: [], batteries: [], config: null, slabDocs: [] };
  const [pendingType, setPendingType] = useState(null);
  const systemType = data.system_type || 'on-grid';
  const isPump = systemType === 'solar-pump';

  const loadLists = useCallback(async () => {
    setFailed(false);
    try {
      const [p, i, b, c, sl] = await Promise.all([...['solar_panels', 'inverters', 'batteries'].map((category) => inventoryAPI.getItems({ category })), calcAPI.getConfig(), pricingSlabsAPI.list()]);
      setLists({ panels: (p.data || []).filter(active), inverters: (i.data || []).filter(active), batteries: (b.data || []).filter(active), config: c.data, slabDocs: sl.data || [] });
    } catch { setFailed(true); }
  }, []);
  useEffect(() => { loadLists(); }, [loadLists]);

  const recompute = useMemo(() => (merged) => {
    const inputs = { ...merged, system_type: merged.system_type || 'on-grid', monthly_eb_units: merged.monthly_eb_units_entered, tariff_per_unit: merged.tariff_per_unit_manual };
    const slabDoc = slabDocs.find(d => d.category === inputs.system_type);
    // panel / inverter: from Inventory, typed in on this quote, or not part of the job (the engine skips 'none')
    const panel = merged.panel_mode === 'custom' ? customItem(merged.panel_custom, 'panel') : panels.find(p => p.id === merged.panel_item_id);
    const inverter = merged.inverter_mode === 'custom' ? customItem(merged.inverter_custom, 'inverter') : inverters.find(i => i.id === merged.inverter_item_id);
    const r = computeQuick(inputs, config, panel, inverter, batteries.find(b => b.id === merged.battery_item_id), slabDoc);
    return projectResult(merged, r);
  }, [config, panels, inverters, batteries, slabDocs]);

  const set = (patch) => { const merged = { ...data, ...patch }; setToday(null); onChange(isPump ? merged : recompute(merged)); };

  // Once the rates are here: a new quote is worked out; a saved one is only compared.
  const onChangeRef = useRef(onChange); onChangeRef.current = onChange;
  const dataRef = useRef(data); dataRef.current = data;
  const [today, setToday] = useState(null);          // the price at today's rates, when it differs from the saved one
  useEffect(() => {
    const d = dataRef.current;
    if (!lists || (d.system_type || 'on-grid') === 'solar-pump' || !GRID_KEYS.some(k => filled(d[k]))) return;
    const fresh = recompute(d);
    if (!d._quick) { onChangeRef.current(fresh); return; }
    if (Math.abs(priceOf(fresh._quick) - priceOf(d._quick)) >= 1) setToday(priceOf(fresh._quick));
  }, [lists, recompute]);
  useEffect(() => { if (today != null && Math.abs(priceOf(data._quick) - today) < 1) setToday(null); }, [data._quick, today]);

  const r = data._quick;

  const requestTypeChange = (next) => {
    if (next === systemType) return;
    const fromPump = isPump, toPump = next === 'solar-pump';
    let discard = [];
    if (fromPump !== toPump) discard = (fromPump ? PUMP_KEYS : GRID_KEYS).filter(k => filled(data[k]));
    else if (next === 'on-grid') discard = BATTERY_KEYS.filter(k => filled(data[k])).concat(filled(data.overrides?.battery_count) ? ['battery count override'] : []);
    if (discard.length) setPendingType({ next, discard }); else applyTypeChange(next);
  };
  const applyTypeChange = (next) => {
    const fromPump = isPump, toPump = next === 'solar-pump';
    const cleared = {};
    if (fromPump !== toPump) [...(fromPump ? PUMP_KEYS : GRID_KEYS), ...RESULT_KEYS].forEach(k => { cleared[k] = undefined; });
    else if (next === 'on-grid') { BATTERY_KEYS.forEach(k => { cleared[k] = undefined; }); cleared.overrides = { ...(data.overrides || {}), battery_count: undefined }; }
    const merged = { ...data, ...cleared, system_type: next };
    onChange(toPump ? merged : recompute(merged));
    setPendingType(null);
  };

  if (failed) return <div className="rounded-lg border border-slate-200 bg-white px-4 py-8 text-center" data-testid="calc-failed"><p className="text-sm text-slate-700">The price list didn’t load, so nothing can be worked out yet. The saved price is safe.</p><Button type="button" variant="outline" className="mt-3" onClick={loadLists}>Try again</Button></div>;
  if (!lists) return <div className="flex justify-center py-10" data-testid="calc-loading"><Loader2 className="h-6 w-6 animate-spin text-emerald-600" /></div>;
  return (
    <div className="space-y-4" data-testid="proposed-solution-section">
      {today != null && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950" data-testid="reprice-notice">
          <span className="min-w-[14rem] flex-1">This quotation was saved at {rupees(priceOf(data._quick))}. At today’s rates the same system is {rupees(today)}. It stays as saved unless you change something here.</span>
          <Button type="button" size="sm" variant="outline" className="h-9" onClick={() => { onChange(recompute(data)); setToday(null); }} data-testid="use-today-prices">Use today’s rates</Button>
        </div>
      )}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="space-y-1">
          <Label className="text-xs text-slate-700">System type</Label>
          <Select value={systemType} onValueChange={requestTypeChange}>
            <SelectTrigger className="h-11 bg-white text-base" data-testid="system-type-select"><SelectValue /></SelectTrigger>
            <SelectContent>{SYSTEM_TYPES.map(t => <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>)}</SelectContent>
          </Select>
        </div>
        {!isPump && (
          <div className="space-y-1">
            <Label className="text-xs text-slate-700">Customer type</Label>
            <div className="grid grid-cols-2 rounded-md border border-slate-200 bg-white p-0.5 h-11" data-testid="customer-type-toggle">
              {[['residential', 'Residential'], ['commercial', 'Commercial']].map(([v, l]) => (
                <button key={v} type="button" onClick={() => set({ customer_type: v })} data-testid={`customer-type-${v}`}
                  className={`rounded text-sm font-medium transition-colors ${(data.customer_type || 'residential') === v ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-50'}`}>{l}</button>
              ))}
            </div>
          </div>
        )}
      </div>

      {isPump ? <PumpFlow data={data} set={set} onChange={onChange} />
        : <GridSolarFlow data={data} r={r} set={set} config={config} panels={panels} inverters={inverters} batteries={batteries} />}

      <AlertDialog open={!!pendingType} onOpenChange={(o) => !o && setPendingType(null)}>
        <AlertDialogContent data-testid="system-type-switch-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Switch to {SYSTEM_TYPES.find(t => t.value === pendingType?.next)?.label}?</AlertDialogTitle>
            <AlertDialogDescription>
              These entries don't apply to the new system type and will be cleared: <span className="font-medium text-slate-800">{(pendingType?.discard || []).map(k => k.replace(/_/g, ' ')).join(', ')}</span>. Everything else is kept.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="system-type-switch-cancel">Keep current</AlertDialogCancel>
            <AlertDialogAction onClick={() => applyTypeChange(pendingType.next)} data-testid="system-type-switch-confirm">Switch &amp; clear</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
