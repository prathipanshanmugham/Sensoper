/* Small shared pieces of the WhatsApp page. */
import { AlertCircle, Check, CheckCheck } from 'lucide-react';
import { fmtDate, todayISO } from '../kit/PageBits';

const day = (iso) => new Date(iso).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });
export const clock = (iso) => (iso ? new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' }) : '');
/** 10:45 am today, "Yesterday", else the date. */
export function when(iso) {
  if (!iso) return '';
  const d = day(iso), gap = Math.round((new Date(`${todayISO()}T00:00:00`) - new Date(`${d}T00:00:00`)) / 864e5);
  return gap <= 0 ? clock(iso) : gap === 1 ? 'Yesterday' : fmtDate(d, { day: 'numeric', month: 'short', ...(gap > 300 ? { year: '2-digit' } : {}) });
}
export function dayTitle(iso) {
  const d = day(iso), gap = Math.round((new Date(`${todayISO()}T00:00:00`) - new Date(`${d}T00:00:00`)) / 864e5);
  return gap <= 0 ? 'Today' : gap === 1 ? 'Yesterday' : fmtDate(d);
}
export const dayOf = day;
export function Ticks({ status }) {
  if (status === 'failed') return <AlertCircle className="h-3.5 w-3.5 text-rose-600" aria-label="Not sent" />;
  if (status === 'read') return <CheckCheck className="h-3.5 w-3.5 text-sky-600" aria-label="Read" />;
  if (status === 'delivered') return <CheckCheck className="h-3.5 w-3.5 text-slate-400" aria-label="Delivered" />;
  return <Check className="h-3.5 w-3.5 text-slate-400" aria-label="Sent" />;
}
/** The words of an approved message with what is filled in so far. */
export const filled = (words, params, parts = []) => String(words || '').replace(/\{\{(\d+)\}\}/g, (m, n) => params[Number(n) - 1]?.trim() || `[${parts[Number(n) - 1] || n}]`);
export const digits = (p) => String(p || '').replace(/\D/g, '');
