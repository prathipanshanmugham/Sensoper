/* Notes on a project: one standing note, and dated updates that are kept for good. Both work at any status. */
import { useState } from 'react';
import { Loader2, Pencil } from 'lucide-react';
import { toast } from 'sonner';
import { projectsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Card, box, errText } from '../kit/PageBits';

export default function NotesCard({ project, onChanged }) {
  const [text, setText] = useState(null);          // the standing note while it is being edited
  const [add, setAdd] = useState('');
  const [busy, setBusy] = useState(false);
  const run = async (fn, done) => { setBusy(true); try { await fn(); done(); onChanged(); } catch (e) { toast.error(errText(e, 'Could not save the note')); } finally { setBusy(false); } };
  const history = [...(project.notes_history || [])].reverse();
  const old = !project.notes && project.additional?.shadow_analysis_notes;
  return (
    <Card title="Notes" testid="project-notes-card" action={text === null && <Button variant="ghost" size="sm" className="h-8 text-slate-600" onClick={() => setText(project.notes || old || '')} data-testid="edit-notes-btn"><Pencil className="mr-1.5 h-3.5 w-3.5" />Edit</Button>}>
      {text === null ? <p className={`whitespace-pre-wrap text-sm ${project.notes || old ? 'text-slate-800' : 'text-slate-500'}`} data-testid="notes-display">{project.notes || old || 'Nothing noted yet.'}</p> : (
        <div className="space-y-2"><textarea autoFocus rows={4} value={text} onChange={(e) => setText(e.target.value)} className={box('h-auto min-h-[96px] py-2')} aria-label="Note" data-testid="notes-edit-textarea" />
          <div className="flex justify-end gap-2"><Button variant="ghost" size="sm" onClick={() => setText(null)}>Cancel</Button><Button size="sm" disabled={busy} onClick={() => run(() => projectsAPI.updateNotes(project.id, text), () => setText(null))} data-testid="notes-save-btn">{busy && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}Save</Button></div></div>
      )}
      <form className="mt-4 flex gap-2 border-t border-slate-100 pt-4" onSubmit={(e) => { e.preventDefault(); if (add.trim()) run(() => projectsAPI.appendNote(project.id, add.trim()), () => setAdd('')); }}>
        <input value={add} onChange={(e) => setAdd(e.target.value)} placeholder="Add an update with today’s date" aria-label="Add an update" className={box('min-w-0 flex-1')} data-testid="notes-append-textarea" /><Button type="submit" variant="outline" className="h-11" disabled={busy || !add.trim()} data-testid="notes-append-btn">Add</Button>
      </form>
      {history.length > 0 && <ul className="mt-3 divide-y divide-slate-100" data-testid="notes-history-list">{history.map((h) => <li key={h.id || h.timestamp} className="py-2"><p className="whitespace-pre-wrap text-sm text-slate-800">{h.text}</p><p className="text-xs text-slate-500">{h.author_name || 'Someone'}, {new Date(h.timestamp).toLocaleString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' })}</p></li>)}</ul>}
    </Card>
  );
}
