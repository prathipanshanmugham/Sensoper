/* WhatsApp buttons all over the app. When the company's number is linked and this person may write from it, they open the chat here
 * (WhatsApp page); otherwise, as before, the WhatsApp of this phone or computer. */
import { whatsappAPI } from '../utils/api';

let state = { on: false, send: false };
let go = null;
export const loadWhatsApp = () => whatsappAPI.state().then((r) => { state = r.data; return state; }).catch(() => state);
export const whatsappLinked = () => state.send;
/** The page frame hands over its navigate(), so a button anywhere can open the chat. */
export const setWhatsAppNavigate = (fn) => { go = fn; };

/** `url`: https://wa.me/919876543210?text=… Opens the chat here when it can and says so; `extra` goes along to the page (due=…). */
export function openWhatsApp(url, extra = {}, onlyHere = false) {
  let u; try { u = new URL(url); } catch { return false; }
  const phone = u.pathname.replace(/\D/g, ''), text = u.searchParams.get('text') || '';
  if (state.send && go && phone.length >= 10) { go(`/dashboard/whatsapp?${new URLSearchParams({ chat: phone, ...(text ? { text } : {}), ...extra })}`); return true; }
  if (!onlyHere) window.open(url, '_blank', 'noopener');
  return false;
}
