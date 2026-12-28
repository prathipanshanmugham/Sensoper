/* Terms on the papers we give customers: quotations, GST invoices, maintenance offers and material quotations. One set of each kind is in
 * use; a quotation keeps the ones it was given with, so changing the wording later makes the next version. */
import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, FileText, Pencil, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { termsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Chip, Empty, errText, Field, fmtDate, inputCls, Loading, PageHeader, PillTabs } from '../components/kit/PageBits';
import { FormSheet } from '../components/kit/FormDialog';
import { Choice, Group } from '../components/accounts/bits';
import { confirmAction } from '../components/kit/confirm';
import { parseTermsHtml, termsToHtml } from '../utils/termsParser';

const KINDS = [['quotation', 'Quotations'], ['invoice', 'GST invoices'], ['amc', 'Maintenance offers'], ['material', 'Material quotations']];
const LANG = [['en', 'English'], ['ta', 'Tamil']];
const kindOf = (t) => t.category || 'quotation';
const name = (k) => (KINDS.find(([x]) => x === k) || [0, k])[1];
const START = ['This quotation is valid for 30 days from its date.', 'Half of the price is paid in advance to confirm the order.', 'The balance is due when the installation is finished.', 'Installation takes 7 to 14 working days after the material is delivered.',
  '5 years of warranty on our installation work.', 'Panels and inverter carry the manufacturer’s warranty.', 'Extra civil work is charged separately.', 'Net-metering application fees are not included.'];

export default function TermsConditions() {
  const { can, isAdmin } = useAuth();
  const [all, setAll] = useState(null);
  const [kind, setKind] = useState('quotation');
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const mayAdd = can('module_terms', 'create'), mayEdit = can('module_terms', 'edit');

  const load = useCallback(() => termsAPI.getAll().then((r) => setAll(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the terms')); setAll([]); }), []);
  useEffect(() => { load(); }, [load]);

  const act = async (fn, done) => {
    setBusy(true);
    try { const r = await fn(); toast.success(done || r.data?.message || 'Saved'); await load(); return true; } catch (e) { toast.error(errText(e, 'Could not save')); return false; } finally { setBusy(false); }
  };
  const save = async () => {
    const lines = form.text.split('\n').map((l) => l.trim()).filter(Boolean);
    if (!form.title.trim()) { toast.error('Give the terms a name'); return; }
    if (!lines.length) { toast.error('Write at least one line'); return; }
    const body = { title: form.title.trim(), language: form.language, category: form.category };
    // wording that wasn't touched stays exactly as stored
    if (form.text !== form.before) body.content = termsToHtml(lines);
    if (await act(() => (form.id ? termsAPI.update(form.id, body) : termsAPI.create({ ...body, content: termsToHtml(lines) })))) { setKind(form.category); setForm(null); setOpen(null); }
  };
  const edit = (t) => { const text = parseTermsHtml(t.content).join('\n'); setForm({ id: t.id, title: t.title, language: t.language || 'en', category: kindOf(t), text, before: text }); };
  const add = () => setForm({ title: '', language: 'en', category: kind, text: kind === 'quotation' ? START.join('\n') : '', before: null });
  const remove = async (t) => { if (await confirmAction({ title: `Delete “${t.title}”?`, confirmLabel: 'Delete', tone: 'danger' }) && await act(() => termsAPI.delete(t.id), 'Deleted')) setOpen(null); };

  if (!all) return <Loading />;
  const rows = all.filter((t) => kindOf(t) === kind).sort((a, b) => Number(b.is_active) - Number(a.is_active) || b.version - a.version);
  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4 sm:p-6" data-testid="terms-page">
      <PageHeader icon={FileText} title="Terms & conditions" sub="Printed at the end of quotations and invoices. A quotation keeps the terms it was given with.">
        {mayAdd && <Button className="h-11 w-full gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700 sm:w-auto" onClick={add} data-testid="add-terms-btn"><Plus className="h-4 w-4" />New terms</Button>}
      </PageHeader>
      <PillTabs testid="terms-kind" value={kind} onChange={setKind} tabs={KINDS} />
      {!rows.some((t) => t.is_active) && <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950" data-testid="terms-none-in-use">{rows.length ? 'None of these is in use yet, so a short standard text is printed. Open one and choose “Use these”.' : 'A short standard text is printed until you write your own.'}</p>}
      {rows.length === 0 ? <Empty icon={FileText} title="No terms here yet" /> : (
        <Card className="!p-0"><ul className="divide-y divide-slate-100">
          {rows.map((t) => (
            <li key={t.id}><button type="button" onClick={() => setOpen(t)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`terms-row-${t.id}`}>
              <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{t.title}</span>
                <span className="block text-xs text-slate-500">Version {t.version}, {parseTermsHtml(t.content).length} lines{t.created_by_name ? `, by ${t.created_by_name}` : ''} on {fmtDate(t.created_at)}</span></span>
              <span className="flex shrink-0 flex-col items-end gap-1">{t.is_active && <Chip tone="green" testid={`terms-active-badge-${t.id}`}>In use</Chip>}{t.language === 'ta' && <Chip>Tamil</Chip>}</span>
            </button></li>
          ))}
        </ul></Card>
      )}

      {open && !form && (
        <Sheet open onOpenChange={(o) => !o && setOpen(null)}>
          <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="terms-sheet">
            <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="pr-6 font-['Outfit']">{open.title}</SheetTitle><SheetDescription>{name(kindOf(open))}, version {open.version}{open.is_active ? ', in use' : ''}</SheetDescription></SheetHeader>
            <ol className="min-h-0 flex-1 list-decimal space-y-2 overflow-y-auto py-4 pl-10 pr-5 text-sm text-slate-800">{parseTermsHtml(open.content).map((l, i) => <li key={i}>{l}</li>)}</ol>
            <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
              {isAdmin && !open.is_active && <Button variant="ghost" className="h-11 gap-1.5 text-rose-700 hover:bg-rose-50" disabled={busy} onClick={() => remove(open)} data-testid="terms-delete"><Trash2 className="h-4 w-4" />Delete</Button>}
              <span className="flex-1" />
              {mayEdit && <Button variant="outline" className="h-11 gap-1.5" onClick={() => edit(open)} data-testid="terms-edit"><Pencil className="h-4 w-4" />Edit</Button>}
              {mayEdit && !open.is_active && <Button className="h-11 gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={async () => { if (await act(() => termsAPI.update(open.id, { is_active: true }), 'These terms are in use now')) setOpen(null); }} data-testid="terms-use"><CheckCircle2 className="h-4 w-4" />Use these</Button>}
            </div>
          </SheetContent>
        </Sheet>
      )}
      {form && (
        <FormSheet open wide onClose={() => setForm(null)} title={form.id ? 'Change these terms' : 'New terms'} busy={busy} onSave={save} testid="terms-form">
          <Field label="Name"><input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} className={inputCls} placeholder="Standard terms" data-testid="terms-title" /></Field>
          <Field label="Printed on"><select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} className={inputCls} data-testid="terms-kind-select">{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Group label="Language"><Choice options={LANG} value={form.language} onChange={(v) => setForm({ ...form, language: v })} testid="terms-language" /></Group>
          <Field label="The terms" hint="One on each line. They are numbered when printed."><textarea rows={14} value={form.text} onChange={(e) => setForm({ ...form, text: e.target.value })} className={`${inputCls} h-auto py-2 leading-relaxed`} data-testid="terms-text" /></Field>
        </FormSheet>
      )}
    </div>
  );
}
