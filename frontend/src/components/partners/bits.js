/* Labour and subcontractors: the words for a job's stage and what it has cost. */
import { Chip } from '../kit/PageBits';

export const JOB = { assigned: ['Given', 'blue'], in_progress: ['Working', 'amber'], completed: ['Finished, to pay', 'amber'], payment_pending: ['Finished, to pay', 'amber'], closed: ['Paid in full', 'green'], cancelled: ['Cancelled', 'slate'] };
export const JobChip = ({ job }) => <Chip tone={(JOB[job.status] || ['', 'slate'])[1]}>{(JOB[job.status] || [job.status])[0]}</Chip>;
export const STATE = { active: ['Active', 'green'], inactive: ['Not working with us', 'slate'], blacklisted: ['Don’t use again', 'red'] };
export const TYPES = [['external_subcontractor', 'Subcontractor'], ['internal_team', 'Our own team']];
export const typeLabel = (p) => (p.partner_type === 'internal_team' ? 'Our own team' : p.company_name || 'Subcontractor');
/** The rate that applies on a day: the newest one that has started. */
export const rateOn = (card, activity, day) => (card || []).filter((r) => r.activity === activity && String(r.effective_from || '') <= day).sort((a, b) => String(b.effective_from).localeCompare(String(a.effective_from)))[0] || null;
