/* Where customers come from: one list for leads, sales and marketing spend (backend/channels.py holds the same one). */
export const CHANNELS = [
  ['google_ads', 'Google ads'], ['meta_ads', 'Facebook / Instagram ads'], ['website', 'Website'], ['whatsapp', 'WhatsApp'], ['phone', 'Phone call'], ['walk_in', 'Walk-in'], ['referral', 'Referral'],
  ['existing', 'Existing customer'], ['partner', 'Dealer / partner'], ['indiamart', 'IndiaMART'], ['justdial', 'JustDial'], ['exhibition', 'Exhibition / event'], ['field', 'Field visit'], ['hoardings', 'Hoardings'],
  ['print', 'Newspaper / print'], ['tv_radio', 'TV / radio'], ['other', 'Other'],
];
// words older records and forms used for the same channels
const SAME = { meta: 'meta_ads', facebook: 'meta_ads', instagram: 'meta_ads', google: 'google_ads', organic: 'website', website_seo: 'website', seo: 'website', online: 'website', exhibitions: 'exhibition', local_events: 'exhibition',
  field_marketing: 'field', telecalling: 'phone', call: 'phone', walkin: 'walk_in', direct: 'walk_in' };
export const channelKey = (v) => { const k = String(v || '').trim().toLowerCase().replace(/[\s-]+/g, '_'); return !k || k === 'none' ? '' : CHANNELS.some(([x]) => x === k) ? k : SAME[k] || 'other'; };
export const channelLabel = (v) => (CHANNELS.find(([k]) => k === channelKey(v)) || [null, v ? String(v) : 'Not recorded'])[1];
/** Channels money can be spent on (nobody pays for a walk-in). */
export const PAID_CHANNELS = CHANNELS.filter(([k]) => !['phone', 'walk_in', 'existing'].includes(k));
