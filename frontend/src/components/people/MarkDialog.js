/* A manager's mark for one person and one month: one to five stars with a note. */
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { employeeScoresAPI } from '../../utils/api';
import { FormDialog } from '../kit/FormDialog';
import { Field, StarInput, box, errText, inputCls, todayISO } from '../kit/PageBits';
import { Group } from '../accounts/bits';

export default function MarkDialog({ user, period, onClose, onDone }) {
  const now = todayISO().slice(0, 7);
  const [f, setF] = useState({ period: now, score: 0, notes: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (user) setF({ period: period || now, score: 0, notes: '' }); }, [user, period, now]);
  const save = async () => {
    if (!f.score) { toast.error('Tap the stars'); return; }
    setBusy(true);
    try { await employeeScoresAPI.create({ user_id: user.id, period: f.period, score: f.score, notes: f.notes.trim() }); toast.success('Saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <FormDialog open={!!user} onClose={onClose} title={`How did ${user?.name || ''} do?`} text="One mark a month. It shows in Team performance." busy={busy} onSave={save} testid="score">
      <Field label="Month"><input type="month" max={now} value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} className={inputCls} data-testid="score-period-input" /></Field>
      <Group label="Mark"><StarInput label="Mark" value={f.score} onChange={(score) => setF((x) => ({ ...x, score }))} testid="score-stars" /></Group>
      <Field label="Note"><textarea rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} className={box('h-auto py-2')} data-testid="score-notes-input" /></Field>
    </FormDialog>
  );
}
