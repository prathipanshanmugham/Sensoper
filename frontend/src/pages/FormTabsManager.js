/* Form builder: the steps of the New project form. The form's own steps stay where they are and can get extra questions; a company's own
 * steps can be added, moved, switched off or, while nobody has answered them, deleted. */
import { useCallback, useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, ChevronRight, ListPlus, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { formTabsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Switch } from '../components/ui/switch';
import { Card, Chip, errText, Field, inputCls, Loading, PageHeader } from '../components/kit/PageBits';
import { FormSheet } from '../components/kit/FormDialog';
import { Group } from '../components/accounts/bits';
import { confirmAction } from '../components/kit/confirm';

const KINDS = [['text', 'Short text'], ['textarea', 'Long text'], ['number', 'Number'], ['select', 'Choose from a list'], ['checkbox', 'Tick box'], ['date', 'Date']];
const ROLES = [['admin', 'Admins'], ['manager', 'Managers'], ['staff', 'Staff']];
const question = () => ({ name: '', label: '', type: 'text', required: false, placeholder: '', choices: '' });
const roles = (r) => (ROLES.every(([k]) => r?.includes(k)) ? 'everyone' : ROLES.filter(([k]) => r?.includes(k)).map(([, l]) => l.toLowerCase()).join(' and '));

function Question({ q, n, last, onChange, onMove, onRemove }) {
  const set = (patch) => onChange({ ...q, ...patch });
  return (
    <section className="space-y-3 rounded-xl border border-slate-200 p-3" data-testid={`question-${n}`}>
      <div className="flex items-center gap-1"><p className="flex-1 text-sm font-semibold text-slate-900">Question {n + 1}</p>
        <Button variant="ghost" className="h-10 w-10 p-0" disabled={n === 0} onClick={() => onMove(-1)} aria-label="Move up"><ArrowUp className="h-4 w-4" /></Button>
        <Button variant="ghost" className="h-10 w-10 p-0" disabled={last} onClick={() => onMove(1)} aria-label="Move down"><ArrowDown className="h-4 w-4" /></Button>
        <Button variant="ghost" className="h-10 w-10 p-0 text-rose-600 hover:bg-rose-50" onClick={onRemove} aria-label="Remove this question" data-testid={`question-remove-${n}`}><Trash2 className="h-4 w-4" /></Button></div>
      <Field label="Question"><input value={q.label} onChange={(e) => set({ label: e.target.value })} className={inputCls} placeholder="Which bank has the customer's loan?" data-testid={`question-label-${n}`} /></Field>
      <Field label="Kind of answer"><select value={q.type} onChange={(e) => set({ type: e.target.value })} className={inputCls} data-testid={`question-type-${n}`}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
      {q.type === 'select' && <Field label="Answers to choose from" hint="One on each line."><textarea rows={4} value={q.choices} onChange={(e) => set({ choices: e.target.value })} className={`${inputCls} h-auto py-2`} data-testid={`question-choices-${n}`} /></Field>}
      {['text', 'textarea', 'number'].includes(q.type) && <Field label="Example shown in the empty box"><input value={q.placeholder} onChange={(e) => set({ placeholder: e.target.value })} className={inputCls} placeholder="Optional" /></Field>}
      {q.type !== 'checkbox' && <label className="flex min-h-[44px] items-center justify-between gap-3 text-sm text-slate-800">Has to be answered<Switch checked={q.required} onCheckedChange={(v) => set({ required: v })} data-testid={`question-required-${n}`} /></label>}
    </section>
  );
}

export default function FormTabsManager() {
  const { can } = useAuth();
  const [steps, setSteps] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const mayAdd = can('module_form_builder', 'create'), mayEdit = can('module_form_builder', 'edit'), mayDelete = can('module_form_builder', 'delete');

  const load = useCallback(() => formTabsAPI.getAll().then((r) => setSteps(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the form')); setSteps([]); }), []);
  useEffect(() => { load(); }, [load]);
  const act = async (fn, done) => {
    setBusy(true);
    try { await fn(); if (done) toast.success(done); await load(); return true; } catch (e) { toast.error(errText(e, 'Could not save')); return false; } finally { setBusy(false); }
  };

  const edit = (s) => setForm({ id: s.id, system: s.system, name: s.name, roles: s.roles_visible || ROLES.map(([k]) => k), questions: (s.fields || []).map((f) => ({ ...question(), ...f, choices: (f.options || []).join('\n') })) });
  const change = (i, q) => setForm((f) => ({ ...f, questions: f.questions.map((x, j) => (j === i ? q : x)) }));
  const move = (i, by) => setForm((f) => { const q = [...f.questions]; [q[i], q[i + by]] = [q[i + by], q[i]]; return { ...f, questions: q }; });
  const save = async () => {
    if (!form.name.trim()) { toast.error('Give the step a name'); return; }
    if (!form.system && !form.questions.length) { toast.error('Add at least one question'); return; }
    const fields = form.questions.map(({ choices, ...q }) => ({ name: q.name, label: q.label.trim(), type: q.type, required: !!q.required, placeholder: q.placeholder || '', options: q.type === 'select' ? choices.split('\n').map((c) => c.trim()).filter(Boolean) : [] }));
    if (fields.some((f) => !f.label)) { toast.error('Write every question, or remove the empty ones'); return; }
    const body = { name: form.name.trim(), fields, roles_visible: form.roles };
    if (await act(() => (form.id ? formTabsAPI.update(form.id, body) : formTabsAPI.create(body)), 'Saved. New projects show it from now on.')) setForm(null);
  };
  const shift = (own, i, by) => { const ids = own.map((s) => s.id); [ids[i], ids[i + by]] = [ids[i + by], ids[i]]; act(() => formTabsAPI.reorder(ids)); };
  const remove = async () => {
    if (await confirmAction({ title: `Delete the step “${form.name}”?`, confirmLabel: 'Delete', tone: 'danger' }) && await act(() => formTabsAPI.delete(form.id), 'Step deleted')) setForm(null);
  };

  if (!steps) return <Loading />;
  const own = steps.filter((s) => !s.system);
  return (
    <div className="mx-auto max-w-3xl space-y-4 p-4 sm:p-6" data-testid="form-builder-page">
      <PageHeader icon={ListPlus} title="Form builder" sub="The steps of the New project form, in the order people fill them in.">
        {mayAdd && <Button className="h-11 w-full gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700 sm:w-auto" onClick={() => setForm({ name: '', roles: ROLES.map(([k]) => k), questions: [question()] })} data-testid="add-step"><Plus className="h-4 w-4" />New step</Button>}
      </PageHeader>
      <Card className="!p-0"><ul className="divide-y divide-slate-100">
        {steps.map((s) => {
          const i = own.indexOf(s), n = (s.fields || []).length;
          return (
            <li key={s.id} className="flex items-center gap-1 pr-2" data-testid={`step-${s.slug}`}>
              <button type="button" disabled={!mayEdit} onClick={() => edit(s)} className="flex min-w-0 flex-1 items-center gap-3 px-4 py-3 text-left enabled:hover:bg-slate-50">
                <span className="min-w-0 flex-1"><span className={`block truncate text-sm font-medium ${s.active === false ? 'text-slate-500' : 'text-slate-900'}`}>{s.name}</span>
                  <span className="block text-xs text-slate-500">{s.system ? (n ? `Part of the form, ${n} extra question${n === 1 ? '' : 's'}` : 'Part of the form') : `${n} question${n === 1 ? '' : 's'}, seen by ${roles(s.roles_visible)}`}</span></span>
                {s.active === false && <Chip>Off</Chip>}
                {mayEdit && <ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />}
              </button>
              {!s.system && mayEdit && own.length > 1 && <>
                <Button variant="ghost" className="h-11 w-10 p-0" disabled={busy || i === 0} onClick={() => shift(own, i, -1)} aria-label={`Move ${s.name} up`} data-testid={`step-up-${s.slug}`}><ArrowUp className="h-4 w-4" /></Button>
                <Button variant="ghost" className="h-11 w-10 p-0" disabled={busy || i === own.length - 1} onClick={() => shift(own, i, 1)} aria-label={`Move ${s.name} down`}><ArrowDown className="h-4 w-4" /></Button></>}
              {!s.system && mayEdit && <Switch checked={s.active !== false} disabled={busy} onCheckedChange={(v) => act(() => formTabsAPI.update(s.id, { active: v }), v ? 'The step is on the form' : 'The step is off the form')} aria-label={`${s.name} on the form`} data-testid={`step-active-${s.slug}`} />}
            </li>
          );
        })}
      </ul></Card>
      {!own.length && <p className="px-1 text-sm text-slate-500">Need to ask something the form doesn’t? Add a step of your own, or tap one above to add questions to it. The answers show on the project’s page.</p>}

      {form && (
        <FormSheet open wide onClose={() => setForm(null)} title={!form.id ? 'New step' : form.system ? `Extra questions in “${form.name}”` : 'Change this step'} busy={busy} onSave={save} testid="step-form"
          extra={form.id && !form.system && mayDelete && <Button variant="ghost" className="mr-auto h-11 gap-1.5 text-rose-700 hover:bg-rose-50" disabled={busy} onClick={remove} data-testid="step-delete"><Trash2 className="h-4 w-4" />Delete</Button>}>
          <Field label="Name of the step"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className={inputCls} placeholder="Bank loan" data-testid="step-name" /></Field>
          {!form.system && (
            <Group label="Who sees it"><div className="flex flex-wrap gap-1.5">{ROLES.map(([k, l]) => {
              const on = form.roles.includes(k);
              return <button key={k} type="button" aria-pressed={on} onClick={() => setForm({ ...form, roles: on ? form.roles.filter((r) => r !== k) : [...form.roles, k] })} className={`h-11 rounded-md border px-4 text-sm ${on ? 'border-emerald-600 bg-emerald-50 font-medium text-emerald-900' : 'border-slate-300 text-slate-700'}`} data-testid={`step-role-${k}`}>{l}</button>;
            })}</div></Group>
          )}
          {form.questions.map((q, i) => <Question key={i} q={q} n={i} last={i === form.questions.length - 1} onChange={(x) => change(i, x)} onMove={(by) => move(i, by)} onRemove={() => setForm({ ...form, questions: form.questions.filter((_, j) => j !== i) })} />)}
          <Button variant="outline" className="h-11 w-full gap-1.5" onClick={() => setForm({ ...form, questions: [...form.questions, question()] })} data-testid="add-question"><Plus className="h-4 w-4" />Add a question</Button>
        </FormSheet>
      )}
    </div>
  );
}
