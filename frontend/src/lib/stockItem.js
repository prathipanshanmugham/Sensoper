/* Small facts about a stock item that several screens show. */
export const isPanel = (category) => /(^|_)(panel|module)s?$/i.test(String(category || '').trim().replace(/[\s-]+/g, '_'));       // solar_panels, but not panel_cleaning_system
export const place = (i) => [i.zone && `zone ${i.zone}`, i.aisle && `aisle ${i.aisle}`, i.shelf && `shelf ${i.shelf}`, i.rack && `rack ${i.rack}`, i.bin_location && `bin ${i.bin_location}`].filter(Boolean).join(', ');
/** What stops this item from being quoted properly. */
export const gaps = (i) => [!(i.unit_price > 0) && 'No cost', i.gst_percentage == null && 'no GST rate', i.margin_pct == null && 'no margin', i.margin_pct < 0 && i.unit_price > 0 && 'sells below its cost', isPanel(i.category) && !(i.specs?.wattage > 0) && 'no watts'].filter(Boolean);
export const gapText = (i) => { const t = gaps(i).join(', '); return t && t[0].toUpperCase() + t.slice(1); };
