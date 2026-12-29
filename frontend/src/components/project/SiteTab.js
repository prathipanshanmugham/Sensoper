/* The customer, the site and the system, as entered in the site visit. Only what was filled in is shown. */
import { useEffect, useState } from 'react';
import { Loader2, LocateFixed, Ruler } from 'lucide-react';
import { toast } from 'sonner';
import { formTabsAPI, projectsAPI, siteGeoAPI } from '../../utils/api';
import { getPosition, mapsLink } from '../../lib/geo';
import { Button } from '../ui/button';
import { Card, box, errText, fmtDate } from '../kit/PageBits';
import { useBranches } from '../accounts/bits';
import { Facts, withUnit } from './bits';

const cap = (v) => (v ? String(v).replace(/[_-]/g, ' ').replace(/^./, (c) => c.toUpperCase()) : null);
export const SYSTEM = { 'on-grid': 'On-grid', 'off-grid': 'Off-grid', hybrid: 'Hybrid', 'solar-pump': 'Solar pump' };

/** Standing at the site: save this phone's GPS on the project. */
function Pin({ id, onSaved }) {
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { const pos = await getPosition(); await siteGeoAPI.pin(id, pos); toast.success(`Location saved${pos.accuracy ? `, exact to ${pos.accuracy} m` : ''}`); onSaved(); }
    catch (e) { toast.error(e.response ? errText(e, 'Could not save the location') : e.message); } finally { setBusy(false); }
  };
  return <Button variant="outline" size="sm" className="h-9 shrink-0" onClick={go} disabled={busy} data-testid="pin-location-btn">{busy ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <LocateFixed className="mr-1.5 h-4 w-4" />}{busy ? 'Finding you…' : 'I’m at the site'}</Button>;
}

/** The branch whose job this is: its sales and its cost count there. Managers can hand it to another one. */
function BranchOf({ id, branch, may, onSaved }) {
  const list = useBranches(), [busy, setBusy] = useState(false), now = list.find((b) => b.id === branch);
  const change = async (e) => { setBusy(true); try { await projectsAPI.update(id, { location_id: e.target.value }); toast.success('Moved to that branch'); onSaved(); } catch (x) { toast.error(errText(x, 'Could not change it')); } finally { setBusy(false); } };
  if (!may || list.length < 2) return now?.short || null;
  return <select value={branch || ''} disabled={busy} onChange={change} aria-label="Branch" className={box('-my-1 h-9 w-auto pr-8')} data-testid="project-branch">{!now && <option value="">{branch ? 'Another branch' : 'None yet'}</option>}{list.map((b) => <option key={b.id} value={b.id}>{b.short}</option>)}</select>;
}

const said = (v, kind) => (v === true ? 'Yes' : v === false ? (kind === 'checkbox' ? 'No' : null) : Array.isArray(v) ? v.join(', ') : v && typeof v === 'object' ? null : kind === 'date' && v ? fmtDate(v) : v);

/** What was answered in the company's own steps and extra questions. A question that was taken off the form since still shows. */
function Answers({ answers }) {
  const [steps, setSteps] = useState([]);
  const mine = Object.entries(answers || {}).filter(([k, v]) => k !== 'proposed_solution' && v && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).length);
  const any = mine.length > 0;
  useEffect(() => { if (any) formTabsAPI.getAll({ all: true }).then((r) => setSteps(r.data || [])).catch(() => {}); }, [any]);
  return mine.map(([slug, given]) => {
    const step = steps.find((s) => s.slug === slug), fields = step?.fields || [], left = Object.keys(given).filter((k) => !fields.some((f) => f.name === k));
    const rows = [...fields.map((f) => [f.label, said(given[f.name], f.type)]), ...left.map((k) => [cap(k), said(given[k])])];
    if (!rows.some((r) => r[1] != null && r[1] !== '')) return null;
    return <Card key={slug} title={!step ? cap(slug) : step.system ? `${step.name}: more questions` : step.name} testid={`answers-${slug}`}><Facts rows={rows} /></Card>;
  });
}

export default function SiteTab({ project: p, mayPin, mayMove, onSaved }) {
  const loc = p.location || {}, m = p.mounting || {}, el = p.electrical || {}, ad = p.additional || {}, sm = p.site_measurements || {}, ps = p.custom_fields?.proposed_solution || {};
  const st = ps.system_type || p.solar_system?.system_type, kw = p.cost_estimation?.system_size_kw || ps.system_size_kw;
  const roof = sm.roof || {}, turn = sm.orientation || {}, shade = sm.shadow || {}, e2 = sm.electrical || {}, load = sm.load || {}, inv = sm.inverter || {}, acc = sm.access || {};
  const kind = st === 'solar-pump' ? [['Pump', withUnit(ps.pump_hp, 'HP')], ['Pump type', cap(ps.pump_type)], ['Total head', withUnit(ps.pump_head_m, 'm')], ['Discharge', withUnit(ps.pump_discharge_lph, 'litres an hour')], ['Controller', cap(ps.pump_controller_type)], ['Water source', cap(ps.pump_water_source)]]
    : st === 'on-grid' ? [['Metering', ps.net_metering === false ? 'Gross' : ps.net_metering ? 'Net' : null], ['Export limit', withUnit(ps.export_limit_kw, 'kW')]]
      : st === 'off-grid' ? [['Charge controller', cap(ps.charge_controller_type)], ['Depth of discharge', withUnit(ps.battery_dod_pct, '%')], ['Days without sun', withUnit(ps.autonomy_days, 'days')]]
        : st === 'hybrid' ? [['Battery type', cap(ps.battery_chemistry)], ['Charges from the grid', ps.grid_charge_enabled === false ? 'No' : ps.grid_charge_enabled ? 'Yes' : null], ['Depth of discharge', withUnit(ps.battery_dod_pct, '%')]] : [];
  const measured = [['Roof', [roof.length && roof.width ? `${roof.length} × ${roof.width} ft` : null, withUnit(roof.area, 'sq ft'), cap(roof.type)].filter(Boolean).join(', ')], ['Building height', withUnit(roof.height, 'ft')], ['Faces', cap(turn.direction)], ['Slope', withUnit(turn.tilt_angle, '°')],
    ['Shadow', shade.present ? [shade.sources?.join(', ') || 'Yes', shade.obstruction_height && `${shade.obstruction_height} ft high`, shade.distance && `${shade.distance} ft away`].filter(Boolean).join(', ') : null], ['In the way', (sm.obstructions || []).map((o) => `${o.name}${o.notes ? ` (${o.notes})` : ''}`).join(', ')],
    ['Meter', e2.meter_location], ['To the DB', withUnit(e2.db_distance, 'ft')], ['Cable', withUnit(e2.cable_length, 'ft')], ['Inverter goes', inv.location], ['Wall space', inv.wall_space], ['Earthing', [cap(inv.earthing_available), withUnit(inv.earthing_distance, 'ft away')].filter(Boolean).join(', ')],
    ['Way up', cap(acc.type)], ['Working space', cap(acc.working_space)], ['Access notes', acc.notes]];
  const hasMeasured = measured.some((r) => r[1]);
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card title="Customer"><Facts rows={[['Name', p.customer?.name], ['Phone', p.customer?.phone && <a className="text-emerald-700 hover:underline" href={`tel:${p.customer.phone}`}>{p.customer.phone}</a>], ['Email', p.customer?.email], ['GSTIN', p.customer?.gstin], ['Address', p.customer?.address]]} /></Card>
      <Card title="Site" action={mayPin && <Pin id={p.id} onSaved={onSaved} />}><Facts rows={[['Address', loc.address], ['District', loc.district], ['PIN code', loc.pincode], ['Branch', (mayMove || p.location_id) && <BranchOf id={p.id} branch={p.location_id} may={mayMove} onSaved={onSaved} />], ['On the map', loc.latitude && loc.longitude && <a className="text-emerald-700 hover:underline" href={mapsLink(loc.latitude, loc.longitude)} target="_blank" rel="noreferrer">Open in Maps</a>], ['Roof', cap(m.roof_type)], ['Structure', cap(m.structure_type)], ['Tilt', withUnit(m.tilt_angle, '°')], ['Difficulty', cap(ad.installation_complexity)]]} /></Card>
      <Card title="System"><Facts rows={[['Type', SYSTEM[st] || cap(st)], ['Size', withUnit(kw, 'kW')], ['Panels', withUnit(ps.panel_count, 'nos')], ['Battery', p.solar_system?.battery_required ? 'Yes' : null], ...kind]} /></Card>
      <Card title="Electricity"><Facts rows={[['Service', cap(el.service_type)], ['Phase', cap(el.connection_phase)], ['Sanctioned load', withUnit(el.sanction_load_kw, 'kW')], ['Connected load', withUnit(el.connected_load_kw ?? load.connected_load, 'kW')], ['Uses', withUnit(el.monthly_consumption_units ?? load.monthly_units, 'units a month')], ['Tariff', el.eb_tariff ? `₹${el.eb_tariff} a unit` : null], ['Roof to DB', withUnit(ad.cable_length_meters, 'm')], ['Inverter to panels', withUnit(ad.inverter_to_panel_distance, 'm')]]} /></Card>
      <Answers answers={p.custom_fields} />
      {hasMeasured && <Card className="lg:col-span-2" title={<span className="flex items-center gap-1.5"><Ruler className="h-4 w-4 text-slate-500" />Measured at the site</span>} testid="site-measurements-card"><Facts columns rows={measured} /></Card>}
    </div>
  );
}
