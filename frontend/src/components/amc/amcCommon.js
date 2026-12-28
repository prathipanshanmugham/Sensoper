/* Shared by the maintenance pages: the company they go out under, the kinds of system, and how a contract is described. */
import { useCallback, useEffect, useState } from 'react';
import { amcAPI } from '../../utils/api';

export const inr = (v) => `₹${Math.round(Number(v) || 0).toLocaleString('en-IN')}`;

/** The company profile on maintenance quotations and reports (chosen in the settings). */
export function useAmcBrand() {
  const [brand, setBrand] = useState(null);
  const load = useCallback(() => amcAPI.brand().then((r) => setBrand(r.data)).catch(() => setBrand({ company_name: 'Sensoper Controls & Renewables' })), []);
  useEffect(() => { load(); }, [load]);
  return { brand, reload: load };
}

/** Kinds of system on contracts and quotations ("Something else" asks what it is). */
export const SYSTEM_TYPE_OPTIONS = [['on-grid', 'On-grid'], ['off-grid', 'Off-grid'], ['hybrid', 'Hybrid'], ['solar-pump', 'Solar pump'], ['others', 'Something else']];
export const systemLabel = (row) => {
  if (!row) return '';
  if (row.system_type === 'others') return row.system_type_other || 'Other system';
  return (SYSTEM_TYPE_OPTIONS.find(([v]) => v === row.system_type) || [null, row.system_type || ''])[1];
};
export const plantOf = (c) => [c.system_capacity_kw ? `${c.system_capacity_kw} kW` : null, c.pump_hp ? `${c.pump_hp} HP` : null, systemLabel(c)].filter(Boolean).join(' ');

export const COVER = [['comprehensive', 'Service and parts'], ['non-comprehensive', 'Service, parts charged'], ['labour-only', 'Labour only']];
export const BILLING = [['annual', 'Once a year'], ['half-yearly', 'Every six months'], ['quarterly', 'Every three months'], ['monthly', 'Every month']];
const TONE = { active: 'green', upcoming: 'blue', expired: 'red', renewed: 'slate', cancelled: 'slate' };
/** The chip of a contract: what it is today, and how soon it ends. */
export const stateOf = (c) => {
  if (c.status === 'active' && !c.renewed && c.days_left != null && c.days_left <= 60) return [c.days_left === 0 ? 'Ends today' : `Ends in ${c.days_left} ${c.days_left === 1 ? 'day' : 'days'}`, 'amber'];
  return [c.status === 'active' ? 'Running' : c.status_label || c.status, TONE[c.status] || 'slate'];
};
