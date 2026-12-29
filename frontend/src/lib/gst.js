/* Small checks while GST is typed. The rates are the usual ones for solar goods since 22 September 2025, when 12% and 28% ended; the same
 * list with its reasons is in backend/gst_check.py. They are hints: nothing is refused because of them. */
const RATES = [0, 0.25, 1.5, 3, 5, 18, 40];
const USUAL = { 8541: [[5], 'solar panels'], 8504: [[5, 18], 'inverters'], 8507: [[18], 'batteries'], 8544: [[18], 'cables'], 7308: [[18], 'steel structures'], 7610: [[18], 'aluminium structures'], 8536: [[18], 'switches and connectors'], 8537: [[18], 'ACDB and DCDB'], 8413: [[5, 18], 'pumps'], 99: [[18], 'services'] };
const CATEGORY = { solar_panels: '8541', inverters: '8504', batteries: '8507', mounting_structures: '7308', pumps: '8413', services: '9987' };
const usual = (hsn) => { const h = String(hsn || '').replace(/\D/g, ''); return USUAL[h.slice(0, 4)] || (h.startsWith('99') ? USUAL[99] : null); };
const known = (v) => v !== '' && v != null && Number.isFinite(Number(v));

/** What is wrong with a rate on its own, or ''. */
export function rateProblem(pct) {
  if (!known(pct)) return '';
  const p = Number(pct);
  if (p === 12 || p === 28) return `${p}% ended on 22 September 2025`;
  return RATES.includes(p) || (p >= 8.5 && p <= 9.2) ? '' : `${p}% isn’t a GST rate`;
}
export const suggestHsn = (category, service) => (service ? '9987' : CATEGORY[category] || '');
/** A line under the GST box of an item: what is wrong, or what is usual when nothing is typed. */
export function rateHint({ pct, hsn, category, service }) {
  const got = usual(hsn) || usual(suggestHsn(category, service)), say = got ? `${got[1][0].toUpperCase()}${got[1].slice(1)} usually have ${got[0].map((r) => `${r}%`).join(' or ')}` : '';
  const wrong = rateProblem(pct);
  if (wrong) return { bad: true, text: say ? `${wrong}. ${say}.` : `${wrong}.` };
  if (!known(pct)) return say ? { bad: false, text: `${say}.` } : null;
  return got && !got[0].includes(Number(pct)) ? { bad: true, text: `${say}. Ask the accountant if you aren’t sure.` } : null;
}
export function hsnProblem(hsn) { const h = String(hsn || '').replace(/[\s.]/g, ''); return h && (!/^\d+$/.test(h) || ![4, 6, 8].includes(h.length)) ? 'A code has 4, 6 or 8 digits' : ''; }

const CHARS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ';
/** What is wrong with a GSTIN, or ''. Its last character is worked out from the other 14, so a mistyped one shows. */
export function gstinProblem(value) {
  const g = String(value || '').toUpperCase().replace(/[\s-]/g, '');
  if (!g) return '';
  if (!/^\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]$/.test(g)) return g.length < 15 ? `${15 - g.length} character${g.length === 14 ? '' : 's'} missing` : 'That isn’t a GSTIN. It looks like 33ABCDE1234F1Z7';
  let t = 0;
  for (let i = 0; i < 14; i += 1) { const v = CHARS.indexOf(g[i]) * (i % 2 ? 2 : 1); t += Math.floor(v / 36) + (v % 36); }
  return CHARS[(36 - (t % 36)) % 36] === g[14] ? '' : 'One of its characters is wrong. Look at it again';
}
