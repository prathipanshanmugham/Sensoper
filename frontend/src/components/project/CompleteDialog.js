/* Handover: the photos folder, the day it was commissioned and the inverter login, then the project is finished. */
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { projectsAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Field, box, errText, inputCls, todayISO } from '../kit/PageBits';

export default function CompleteDialog({ project, open, onClose, onDone }) {
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setF({ link: project.completion_drive_link || project.drive_folder_link || '', day: project.commissioning_date || todayISO(), url: '', username: '', password: '', notes: '', feedback: '' }); }, [open, project]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const save = async () => {
    if (!/^https?:\/\//.test((f.link || '').trim())) { toast.error('Paste the Google Drive link of the finished photos'); return; }
    setBusy(true);
    try {
      await projectsAPI.complete(project.id, { completion_drive_link: f.link.trim(), commissioning_date: f.day || undefined, inverter_login: { url: f.url, username: f.username, password: f.password, notes: f.notes }, customer_feedback: f.feedback });
      toast.success('Finished. Record what the customer paid, if it isn’t entered yet.'); onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not finish it')); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92dvh] max-w-lg overflow-y-auto" data-testid="complete-dialog">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">Hand over the project</DialogTitle><DialogDescription className="text-xs">After this the price can’t change unless the project is opened again.</DialogDescription></DialogHeader>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Finished photos and videos (Google Drive link) *" className="col-span-2"><input value={f.link || ''} onChange={set('link')} placeholder="https://drive.google.com/…" className={inputCls} data-testid="completion-drive-link-input" /></Field>
          <Field label="Commissioned on"><input type="date" max={todayISO()} value={f.day || ''} onChange={set('day')} className={inputCls} data-testid="commissioned-on" /></Field>
          <div />
          <p className="col-span-2 pt-1 text-sm font-medium text-slate-900">Inverter app login</p>
          <Field label="App or website"><input value={f.url || ''} onChange={set('url')} className={inputCls} /></Field>
          <Field label="Username"><input value={f.username || ''} onChange={set('username')} className={inputCls} autoComplete="off" /></Field>
          <Field label="Password" hint="Every look at it is logged"><input value={f.password || ''} onChange={set('password')} className={inputCls} autoComplete="off" /></Field>
          <Field label="Note"><input value={f.notes || ''} onChange={set('notes')} className={inputCls} /></Field>
          <Field label="What the customer said" className="col-span-2"><textarea value={f.feedback || ''} onChange={set('feedback')} className={box('h-auto min-h-[64px] py-2')} /></Field>
        </div>
        <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Go back</Button><Button className="h-11" onClick={save} disabled={busy} data-testid="confirm-complete-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Mark as finished</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
