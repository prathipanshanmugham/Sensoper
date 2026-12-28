/* Everyone who works here: what they do, who they report to, their usual shift. */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { Loader2, Pencil } from 'lucide-react';
import { hrAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../ui/select';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Chip, Empty, Field, errText, fmtDate, inputCls } from '../kit/PageBits';
import { Pick } from './hrBits';

function PersonDialog({ person, people, shifts, settings, onOpenChange, onSaved }) {
  const [f, setF] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (person) setF({ designation: person.designation || '', department: person.department || '', reports_to: person.reports_to || '', joining_date: person.joining_date || '', employee_code: person.employee_code || '', default_shift_id: person.default_shift_id || '' }); }, [person]);
  if (!person || !f) return null;
  const save = async () => {
    setSaving(true);
    try { await hrAPI.updatePerson(person.id, { ...f, joining_date: f.joining_date || '', reports_to: f.reports_to || null, default_shift_id: f.default_shift_id || null }); toast.success('Saved'); onSaved(); onOpenChange(false); }
    catch (e) { toast.error(errText(e, 'Could not save')); } finally { setSaving(false); }
  };
  return (
    <Dialog open={!!person} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md" data-testid="hr-person-dialog">
        <DialogHeader><DialogTitle>{person.name}</DialogTitle><DialogDescription>{person.email}, {person.role}</DialogDescription></DialogHeader>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Designation" className="col-span-2"><Input value={f.designation} onChange={(e) => setF({ ...f, designation: e.target.value })} placeholder="Site engineer, Technician…" className="h-11" data-testid="hr-person-designation" /></Field>
          <Field label="Department" className="col-span-2"><Pick value={f.department} onChange={(v) => setF({ ...f, department: v })} options={(settings?.departments || []).map((d) => [d, d])} placeholder="Not set" testid="hr-person-dept" /></Field>
          <Field label="Reports to" className="col-span-2" hint="This draws the org chart"><Pick value={f.reports_to} onChange={(v) => setF({ ...f, reports_to: v })} options={people.filter((p) => p.id !== person.id).map((p) => [p.id, `${p.name}${p.designation ? `, ${p.designation}` : ''}`])} placeholder="Nobody (top of the chart)" testid="hr-person-boss" /></Field>
          <Field label="Joined on"><input type="date" value={f.joining_date} onChange={(e) => setF({ ...f, joining_date: e.target.value })} className={inputCls} /></Field>
          <Field label="Employee code"><Input value={f.employee_code} onChange={(e) => setF({ ...f, employee_code: e.target.value })} className="h-11" /></Field>
          <Field label="Usual shift" className="col-span-2"><Pick value={f.default_shift_id} onChange={(v) => setF({ ...f, default_shift_id: v })} options={shifts.map((s) => [s.id, `${s.name}, ${s.start}–${s.end}`])} placeholder="No fixed shift" testid="hr-person-shift" /></Field>
        </div>
        <DialogFooter><Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={saving} className="bg-emerald-600 text-white" data-testid="hr-person-save">{saving ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Save'}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function People({ people, shifts, settings, canEdit, reload }) {
  const [q, setQ] = useState('');
  const [dept, setDept] = useState('all');
  const [edit, setEdit] = useState(null);
  const shown = people.filter((p) => (dept === 'all' || (p.department || 'Not set') === dept) && (!q || `${p.name} ${p.designation || ''} ${p.employee_code || ''}`.toLowerCase().includes(q.toLowerCase())));
  const depts = [...new Set(people.map((p) => p.department || 'Not set'))];
  return (
    <div className="space-y-3" data-testid="hr-people">
      <div className="flex flex-wrap gap-2">
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a person" className="h-10 w-full bg-white sm:w-64" />
        <div className="w-52"><Select value={dept} onValueChange={setDept}><SelectTrigger className="h-10 bg-white" aria-label="Department"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="all">All departments</SelectItem>{depts.map((d) => <SelectItem key={d} value={d}>{d}</SelectItem>)}</SelectContent></Select></div>
        <Link to="/dashboard/org-structure" className="ml-auto inline-flex h-10 items-center text-sm font-medium text-emerald-700 hover:underline">See the org chart</Link>
      </div>
      {shown.length === 0 && <Empty title="Nobody matches" />}
      <ul className="space-y-2 sm:hidden" data-testid="hr-people-cards">{shown.map((p) => (
        <li key={p.id} className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <p className="font-medium text-slate-900">{p.name}{p.status === 'on_notice' && <Chip tone="amber" className="ml-1">notice, {fmtDate(p.last_working_day, { day: 'numeric', month: 'short' })}</Chip>}</p>
              <p className="text-xs text-slate-600">{[p.designation, p.department].filter(Boolean).join(', ') || <span className="text-slate-400">Designation not set</span>}</p>
              <p className="mt-1 text-[11px] text-slate-500">{[p.employee_code, p.role, p.reports_to_name && `reports to ${p.reports_to_name}`, p.default_shift && `shift ${p.default_shift}`].filter(Boolean).join(', ')}</p>
            </div>
            {canEdit && <Button size="sm" variant="outline" className="h-9 shrink-0 gap-1 text-xs" onClick={() => setEdit(p)}><Pencil className="h-3.5 w-3.5" />Edit</Button>}
          </div>
        </li>))}</ul>
      <div className="hidden overflow-x-auto rounded-xl border border-slate-200 bg-white sm:block">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="bg-slate-50 text-xs text-slate-500"><tr>{['Name', 'Designation', 'Department', 'Reports to', 'Joined', 'Shift', ''].map((h) => <th key={h} className="p-2 text-left font-medium">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">{shown.map((p) => (
            <tr key={p.id} data-testid={`hr-person-${p.id}`}>
              <td className="p-2"><span className="font-medium text-slate-900">{p.name}</span>{p.status === 'on_notice' && <Chip tone="amber" className="ml-1">notice, {fmtDate(p.last_working_day, { day: 'numeric', month: 'short' })}</Chip>}<span className="block text-[11px] text-slate-500">{p.employee_code ? `${p.employee_code}, ` : ''}{p.role}</span></td>
              <td className="p-2">{p.designation || <span className="text-slate-400">—</span>}</td><td className="p-2">{p.department || <span className="text-slate-400">—</span>}</td>
              <td className="p-2">{p.reports_to_name || <span className="text-slate-400">—</span>}</td><td className="p-2 text-xs">{p.joining_date ? fmtDate(p.joining_date) : '—'}</td>
              <td className="p-2 text-xs">{p.default_shift || '—'}</td>
              <td className="p-2 text-right">{canEdit && <Button size="sm" variant="ghost" className="h-8 gap-1 text-xs" onClick={() => setEdit(p)} data-testid={`hr-person-edit-${p.id}`}><Pencil className="h-3.5 w-3.5" />Edit</Button>}</td>
            </tr>))}</tbody>
        </table>
      </div>
      <PersonDialog person={edit} people={people} shifts={shifts} settings={settings} onOpenChange={(o) => !o && setEdit(null)} onSaved={reload} />
    </div>
  );
}
