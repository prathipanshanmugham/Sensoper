/* Purchase orders on screen: the words for each step and the sums of a line. The server works the same sums out in buying.py. */
import { Chip } from '../kit/PageBits';

export const STEP = { pending: ['Waiting for approval', 'amber'], approved: ['Ordered', 'blue'], arrived: ['Arrived, not checked', 'violet'], qc_done: ['Checked, not in stock', 'violet'], part_received: ['Part received', 'amber'], completed: ['Received', 'green'], rejected: ['Not approved', 'slate'], cancelled: ['Cancelled', 'slate'] };
export const stepLabel = (s) => (STEP[s] || [s])[0];
export const StepChip = ({ po }) => <Chip tone={(STEP[po.status] || ['', 'slate'])[1]} testid={`po-status-${po.id}`}>{po.closed_short ? 'Closed short' : stepLabel(po.status)}</Chip>;
export const OPEN = ['pending', 'approved', 'arrived', 'qc_done', 'part_received'];
export const TO_RECEIVE = ['approved', 'arrived', 'qc_done', 'part_received'];

const n = (v) => { const x = parseFloat(v); return Number.isFinite(x) ? x : 0; };
/** One of a line: before GST and with it. A price typed with GST is split; without a rate the two are the same. */
export function unitPrice(line) {
  const p = n(line.unit_price), g = line.gst_pct === '' || line.gst_pct == null ? null : n(line.gst_pct);
  if (g == null) return { net: p, gross: p, known: false };
  return line.price_includes_gst ? { net: p / (1 + g / 100), gross: p, known: true } : { net: p, gross: p * (1 + g / 100), known: true };
}
export function orderTotals(lines) {
  return lines.reduce((t, l) => { const u = unitPrice(l), q = n(l.qty); return { net: t.net + u.net * q, total: t.total + u.gross * q, noRate: t.noRate + (!u.known && q * u.net > 0 ? 1 : 0) }; }, { net: 0, total: 0, noRate: 0 });
}
