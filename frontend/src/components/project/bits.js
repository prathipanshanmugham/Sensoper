/* Small pieces of the project page. */
import { Chip } from '../kit/PageBits';

export const STATUS = { draft: ['Draft', 'slate'], submitted: ['Waiting for approval', 'amber'], approved: ['Approved', 'green'], rejected: ['Sent back', 'red'], completed: ['Finished', 'blue'], deletion_requested: ['Asked to delete', 'red'] };
export const statusLabel = (s) => (STATUS[s] || [String(s || '').replace(/_/g, ' ')])[0];
export const StatusChip = ({ status, testid = 'status-badge' }) => <Chip tone={(STATUS[status] || ['', 'slate'])[1]} testid={testid}>{statusLabel(status)}</Chip>;

/** Label and value rows; rows with nothing to say are left out. */
export function Facts({ rows, columns = false }) {
  const shown = rows.filter((r) => r && r[1] !== null && r[1] !== undefined && r[1] !== false && r[1] !== '' && r[1] !== '-');
  if (!shown.length) return <p className="text-sm text-slate-500">Nothing entered yet.</p>;
  return (
    <dl className={columns ? 'grid gap-x-8 sm:grid-cols-2' : ''}>
      {shown.map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-100 py-2 text-sm"><dt className="shrink-0 text-slate-500">{k}</dt><dd className="min-w-0 whitespace-pre-line break-words text-right text-slate-900">{v}</dd></div>)}
    </dl>
  );
}
export const withUnit = (v, unit) => (v === null || v === undefined || v === '' || Number(v) === 0 ? null : `${v} ${unit}`);
