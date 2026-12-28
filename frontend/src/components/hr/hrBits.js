/* Words and the picker the HR tabs share. */
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../ui/select';

export const STAGES = [['applied', 'Applied'], ['screening', 'Screening'], ['interview', 'Interview'], ['offer', 'Offer made'], ['hired', 'Hired'], ['rejected', 'Not selected'], ['withdrawn', 'Withdrew']];
export const STAGE_TONE = { applied: 'slate', screening: 'blue', interview: 'violet', offer: 'amber', hired: 'green', rejected: 'red', withdrawn: 'slate' };
export const EXIT_TYPES = [['resignation', 'Resignation'], ['termination', 'Termination'], ['end_of_contract', 'End of contract'], ['retirement', 'Retirement']];
export const REASONS = [['leave', 'On leave'], ['sick', 'Sick'], ['training', 'Training'], ['field_work', 'Away on field work'], ['other', 'Other']];
export const SOURCES = [['referral', 'Referral'], ['walk_in', 'Walk-in'], ['job_portal', 'Job portal'], ['social', 'Social media'], ['agency', 'Agency'], ['other', 'Other']];
export const label = (list, k) => (list.find(([v]) => v === k) || [k, k])[1];
export const NONE = '__none__';

export function Pick({ value, onChange, options, placeholder, testid, labelText }) {
  return (
    <Select value={value || NONE} onValueChange={(v) => onChange(v === NONE ? '' : v)}>
      <SelectTrigger className="h-11" data-testid={testid} aria-label={labelText}><SelectValue placeholder={placeholder} /></SelectTrigger>
      <SelectContent className="max-h-72"><SelectItem value={NONE}>{placeholder || 'None'}</SelectItem>{options.map(([v, l]) => <SelectItem key={v} value={v}>{l}</SelectItem>)}</SelectContent>
    </Select>
  );
}
