/* Words for the asset register. */
export const KINDS = [['vehicle', 'Vehicle'], ['power_tool', 'Power tool'], ['hand_tool', 'Hand tool'], ['test_equipment', 'Test equipment'], ['safety', 'Safety gear'], ['it', 'Computer or phone'], ['furniture', 'Furniture'], ['other', 'Other']];
export const kindLabel = (k) => (KINDS.find(([v]) => v === k) || [k, String(k || 'Other').replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())])[1];
export const STATE = { available: ['In store', 'green'], issued: ['With someone', 'blue'], in_maintenance: ['Being serviced', 'amber'], under_repair: ['Under repair', 'amber'], lost: ['Lost', 'red'], scrapped: ['Scrapped', 'slate'], sold: ['Sold', 'slate'] };
export const CONDITIONS = [['new', 'New'], ['good', 'Good'], ['fair', 'Fair'], ['poor', 'Poor'], ['damaged', 'Damaged']];
export const PAPERS = [['insurance_expiry', 'Insurance until'], ['registration_expiry', 'Registration until'], ['fitness_certificate_expiry', 'Fitness until'], ['pollution_certificate_expiry', 'Pollution until']];
/** "runs out in 12 days", "ran out 3 days ago". */
export const paperText = (r) => { const due = ['next_calibration_date', 'next_maintenance_date'].includes(r.field), n = Math.abs(r.days_left), d = `${n} ${n === 1 ? 'day' : 'days'}`; return r.days_left < 0 ? (due ? `was due ${d} ago` : `ran out ${d} ago`) : r.days_left === 0 ? (due ? 'is due today' : 'runs out today') : due ? `is due in ${d}` : `runs out in ${d}`; };
