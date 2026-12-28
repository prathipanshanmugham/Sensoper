/* Weekly site audits: what was wrong on the walk-through, who fixes it and by when. The first point starts the week's audit; a week
 * with nothing to note is closed with one tap. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle2, ClipboardList, Download, ListChecks, Plus, Undo2 } from 'lucide-react';
import { toast } from 'sonner';
import { auditsAPI, usersAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import Can from '../components/Can';
import { addDaysISO, Card, Chip, Empty, errText, Field, fmtDate, inputCls, Loading, PageHeader, PillTabs, todayISO } from '../components/kit/PageBits';
import { FormDialog, FormSheet } from '../components/kit/FormDialog';
import { Choice, Group } from '../components/accounts/bits';

const SEVERITY = [['low', 'Low'], ['medium', 'Medium'], ['high', 'High']];
const TONE = { low: 'slate', medium: 'amber', high: 'red' };
/** “Weekly Audit 2026-W42” is the week of 12 to 18 Oct 2026; an audit with a name of its own keeps it. */
const weekDays = (title) => {
  const m = /(\d{4})-W(\d{1,2})/.exec(title);
  if (!m) return title;
  const mon = new Date(+m[1], 0, 4 - ((new Date(+m[1], 0, 4).getDay() + 6) % 7) + (m[2] - 1) * 7), sun = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + 6);
  return `${mon.toLocaleDateString('en-IN', mon.getMonth() === sun.getMonth() ? { day: 'numeric' } : { day: 'numeric', month: 'short' })} to ${sun.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}`;
};
const fresh = () => ({ description: '', severity: 'medium', owner_id: '', fix_deadline: addDaysISO(todayISO(), 7) });

const weekLine = (w) => {
  if (!w) return 'This week’s walk-through hasn’t been noted yet.';
  if (!w.issues.length) return w.done ? `This week: done by ${w.auditor_name}, nothing was wrong.` : 'This week’s walk-through hasn’t been noted yet.';
  return w.done ? `This week: all ${w.issues.length} points are fixed.` : `This week: ${w.issues.length} point${w.issues.length === 1 ? '' : 's'}, ${w.issues.length - w.open} fixed.`;
};

export default function WeeklyAuditPage() {
  const { can } = useAuth();
  const [audits, setAudits] = useState(null);
  const [templates, setTemplates] = useState([]);
  const [people, setPeople] = useState([]);
  const [tab, setTab] = useState('open');
  const [form, setForm] = useState(null);
  const [usual, setUsual] = useState(null);
  const [busy, setBusy] = useState(false);
  const mayAdd = can('module_audits', 'create'), mayFix = can('module_audits', 'edit');

  const load = useCallback(async () => {
    try { const [a, t] = await Promise.all([auditsAPI.list(), auditsAPI.templates()]); setAudits(a.data); setTemplates(t.data.templates); }
    catch (e) { toast.error(errText(e, 'Could not load the audits')); setAudits([]); }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (mayAdd) usersAPI.directory().then((r) => setPeople(r.data || [])).catch(() => {}); }, [mayAdd]);

  const today = todayISO();
  const points = useMemo(() => (audits || []).flatMap((a) => (a.issues || []).map((p, idx) => ({ ...p, idx, audit: a.id, week: weekDays(a.title),
    state: p.status === 'resolved' ? 'fixed' : p.fix_deadline && p.fix_deadline < today ? 'late' : 'open' }))), [audits, today]);
  const count = (k) => points.filter((p) => p.state === k).length;
  const shown = points.filter((p) => tab === 'all' || p.state === tab).sort((a, b) => (tab === 'fixed' ? String(b.resolved_at || '').localeCompare(String(a.resolved_at || '')) : String(a.fix_deadline || '9').localeCompare(String(b.fix_deadline || '9'))));
  const week = (audits || []).find((a) => a.this_week);

  const act = async (fn, done) => {
    setBusy(true);
    try { await fn(); if (done) toast.success(done); await load(); return true; } catch (e) { toast.error(errText(e, 'Could not save')); return false; } finally { setBusy(false); }
  };
  const add = async () => {
    if (!form.description.trim()) { toast.error('Write what is wrong'); return; }
    if (await act(() => auditsAPI.addPoint(form), 'Point added')) { setForm(null); setTab(form.fix_deadline < today ? 'late' : 'open'); }
  };
  const pdf = async () => {
    const [{ default: jsPDF }, { default: autoTable }, { loadUnicodeFont }] = await Promise.all([import('jspdf'), import('jspdf-autotable'), import('../utils/pdfFont')]);
    const doc = new jsPDF({ compress: true }), font = await loadUnicodeFont(doc);
    doc.setFont(font, 'bold'); doc.setFontSize(14); doc.text('Weekly audits', 14, 16);
    doc.setFont(font, 'normal'); doc.setFontSize(9); doc.text(`${fmtDate(today)}. Open ${count('open')}, late ${count('late')}, fixed ${count('fixed')}.`, 14, 22);
    autoTable(doc, { startY: 27, head: [['Point', 'How bad', 'Who fixes it', 'By', 'State', 'Week']], styles: { font, fontSize: 8 }, headStyles: { font, fillColor: [60, 130, 30] },
      body: points.map((p) => [p.description, (SEVERITY.find(([k]) => k === p.severity) || [0, ''])[1], p.owner_name || '', p.fix_deadline ? fmtDate(p.fix_deadline) : '', { open: 'Open', late: 'Late', fixed: 'Fixed' }[p.state], p.week]) });
    doc.save(`Weekly-audits-${today}.pdf`);
  };

  if (!audits) return <Loading />;
  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4 sm:p-6" data-testid="weekly-audit-page">
      <PageHeader icon={ClipboardList} title="Weekly audits" sub={weekLine(week)}>
        {mayAdd && <Button className="h-11 flex-1 gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700 sm:flex-none" onClick={() => setForm(fresh())} data-testid="audit-add"><Plus className="h-4 w-4" />Add a point</Button>}
        {mayAdd && !week?.issues?.length && !week?.done && <Button variant="outline" className="h-11 flex-1 gap-1.5 sm:flex-none" disabled={busy} onClick={() => act(auditsAPI.nothingWrong, 'This week’s audit is done')} data-testid="audit-nothing-wrong"><CheckCircle2 className="h-4 w-4" />Nothing wrong</Button>}
        {points.length > 0 && <Can module="module_audits" action="export"><Button variant="outline" className="h-11 w-11 p-0" onClick={pdf} aria-label="Download as PDF" data-testid="audit-export-pdf"><Download className="h-4 w-4" /></Button></Can>}
      </PageHeader>

      <PillTabs testid="audit-tab" value={tab} onChange={setTab} tabs={[['open', `Open ${count('open')}`], ['late', 'Late', count('late')], ['fixed', `Fixed ${count('fixed')}`], ['all', 'All']]} />

      {shown.length === 0 ? (
        <Empty icon={ListChecks} title={{ open: 'Nothing is open', late: 'Nothing is late', fixed: 'Nothing has been fixed yet', all: 'No points yet' }[tab]} text={points.length ? '' : 'Walk through the site or store once a week and note what is wrong: a missing harness, a wrong stock count, a loose cable.'} />
      ) : (
        <Card className="!p-0">
          <ul className="divide-y divide-slate-100" data-testid="audit-list">
            {shown.map((p) => (
              <li key={`${p.audit}-${p.idx}`} className="flex items-start gap-3 px-4 py-3" data-testid={`audit-point-${p.audit}-${p.idx}`}>
                <div className="min-w-0 flex-1">
                  <p className={`text-sm font-medium ${p.state === 'fixed' ? 'text-slate-500' : 'text-slate-900'}`}>{p.description}</p>
                  <p className="mt-0.5 text-xs text-slate-500">{p.state === 'fixed' ? `Fixed ${p.resolved_at ? fmtDate(p.resolved_at) : ''}${p.resolved_by ? ` by ${p.resolved_by}` : ''}` : `${p.owner_name || 'Nobody'}, by ${fmtDate(p.fix_deadline)}`}</p>
                  <div className="mt-1.5 flex flex-wrap gap-1.5"><Chip tone={TONE[p.severity] || 'slate'}>{(SEVERITY.find(([k]) => k === p.severity) || [0, p.severity])[1]}</Chip>{p.state === 'late' && <Chip tone="red">Late</Chip>}<Chip>{p.week}</Chip></div>
                </div>
                {mayFix && (p.state === 'fixed'
                  ? <Button variant="ghost" className="h-11 shrink-0 gap-1.5 px-3 text-slate-600" disabled={busy} onClick={() => act(() => auditsAPI.setPointStatus(p.audit, p.idx, 'open'), 'Open again')} data-testid={`audit-reopen-${p.audit}-${p.idx}`}><Undo2 className="h-4 w-4" />Undo</Button>
                  : <Button variant="outline" className="h-11 shrink-0 gap-1.5 border-emerald-200 px-3 text-emerald-800 hover:bg-emerald-50" disabled={busy} onClick={() => act(() => auditsAPI.setPointStatus(p.audit, p.idx, 'resolved'), 'Marked as fixed')} data-testid={`audit-resolve-${p.audit}-${p.idx}`}><CheckCircle2 className="h-4 w-4" />Fixed</Button>)}
              </li>
            ))}
          </ul>
        </Card>
      )}

      {form && (
        <FormSheet open onClose={() => setForm(null)} title="What is wrong?" save="Add the point" busy={busy} onSave={add} testid="audit-form">
          {templates.length > 0 && (
            <div className="flex flex-wrap gap-1.5" data-testid="audit-templates">
              {templates.map((t) => <button key={t} type="button" onClick={() => setForm({ ...form, description: t })} className={`rounded-full border px-3 py-2 text-xs ${form.description === t ? 'border-emerald-600 bg-emerald-50 text-emerald-900' : 'border-slate-200 text-slate-700'}`}>{t}</button>)}
              {mayFix && <button type="button" onClick={() => setUsual(templates.join('\n'))} className="rounded-full px-3 py-2 text-xs font-medium text-emerald-700 underline" data-testid="audit-usual-edit">Change this list</button>}
            </div>
          )}
          <Field label="What is wrong"><textarea rows={3} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} className={`${inputCls} h-auto py-2`} placeholder="Which place, and what you saw" data-testid="audit-description" /></Field>
          <Group label="How bad is it?"><Choice options={SEVERITY} value={form.severity} onChange={(v) => setForm({ ...form, severity: v })} testid="audit-severity" /></Group>
          <Field label="Who fixes it" hint="They get a note, and a reminder on the day."><select value={form.owner_id} onChange={(e) => setForm({ ...form, owner_id: e.target.value })} className={inputCls} data-testid="audit-owner"><option value="">Me</option>{people.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>
          <Field label="Fixed by"><input type="date" value={form.fix_deadline} onChange={(e) => setForm({ ...form, fix_deadline: e.target.value })} className={inputCls} data-testid="audit-deadline" /></Field>
        </FormSheet>
      )}
      {usual != null && (
        <FormDialog open onClose={() => setUsual(null)} title="The usual points" text="One on each line. They show as buttons when you add a point." busy={busy} testid="audit-usual"
          onSave={async () => { if (await act(() => auditsAPI.saveTemplates(usual.split('\n')), 'List saved')) setUsual(null); }}>
          <textarea rows={10} value={usual} onChange={(e) => setUsual(e.target.value)} className={`${inputCls} h-auto py-2`} aria-label="The usual points" data-testid="audit-usual-text" />
        </FormDialog>
      )}
    </div>
  );
}
