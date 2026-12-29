/* Which terms are printed on this project's quotation and GST invoice. They are fixed when the project is sent for approval and when the
 * invoice is made; here they can be changed by hand. */
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { projectsAPI, termsAPI } from '../utils/api';
import { Card, errText, Field, inputCls } from './kit/PageBits';

export default function ProjectTermsCard({ projectId, project, canManage, onSaved }) {
  const [lists, setLists] = useState({ quotation: [], invoice: [] });
  const [saving, setSaving] = useState('');
  useEffect(() => {
    Promise.all([termsAPI.getAll('quotation'), termsAPI.getAll('invoice')]).then(([q, i]) => setLists({ quotation: q.data || [], invoice: i.data || [] })).catch((e) => console.warn('terms list failed', e));
  }, []);
  const save = async (field, value) => {
    setSaving(field);
    try { await projectsAPI.update(projectId, { [field]: value }); toast.success('The next PDF you download carries these terms'); onSaved?.(); }
    catch (e) { toast.error(errText(e, 'Could not save the terms')); } finally { setSaving(''); }
  };
  const pick = (field, label, rows, testid) => (
    <Field label={label}>
      <select value={project[field] || ''} disabled={!canManage || !!saving} onChange={(e) => save(field, e.target.value)} className={inputCls} data-testid={testid}>
        <option value="">The ones in use</option>
        {rows.map((t) => <option key={t.id} value={t.id}>{t.title}, version {t.version}{t.language === 'ta' ? ', Tamil' : ''}{t.is_active ? ' (in use)' : ''}</option>)}
      </select>
    </Field>
  );
  return (
    <Card title="Terms on the papers" testid="project-terms-card">
      <div className="grid gap-3 sm:grid-cols-2">
        {pick('terms_id', 'Quotation', lists.quotation, 'project-terms-select')}
        {pick('invoice_terms_id', 'GST invoice', lists.invoice, 'project-invoice-terms-select')}
      </div>
    </Card>
  );
}
