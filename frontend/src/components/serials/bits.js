/* Small pieces for serial numbers. */
import { Chip, fmtDate } from '../kit/PageBits';

export const KINDS = [['panel', 'Panels'], ['inverter', 'Inverters'], ['battery', 'Batteries']];
export const TONE = { store: 'blue', project: 'green', sale: 'green', brand: 'slate', replaced: 'slate', gone: 'red' };
const D = { day: 'numeric', month: 'short', year: 'numeric' };
export const DcrChip = ({ dcr }) => (dcr == null ? null : <Chip tone={dcr ? 'green' : 'violet'}>{dcr ? 'DCR' : 'NDCR'}</Chip>);
export const warrantyText = (w) => (!w?.until ? '' : w.left_days < 0 ? `Warranty ended ${fmtDate(w.until, D)}` : `Warranty until ${fmtDate(w.until, D)}`);
/** The same split as the server: one number per word, comma or line. */
export const readNumbers = (text) => { const seen = new Set(), out = []; String(text || '').split(/[\s,;|]+/).forEach((w) => { const s = w.trim().toUpperCase(), k = s.replace(/[^A-Z0-9]/g, ''); if (k && !seen.has(k)) { seen.add(k); out.push(s); } }); return out; };
/** "WS0098", 4 → WS0098, WS0099, WS0100, WS0101 */
export function runFrom(first, count) {
  const m = String(first || '').trim().toUpperCase().match(/^(.*?)(\d+)([^\d]*)$/);
  if (!m || !(count > 0)) return [];
  const width = m[2].length, start = window.BigInt(m[2]);
  return Array.from({ length: Math.min(count, 2000) }, (_, i) => `${m[1]}${(start + window.BigInt(i)).toString().padStart(width, '0')}${m[3]}`);
}
