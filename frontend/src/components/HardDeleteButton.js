/* "Delete for good": takes a record out of every list and report and undoes what it did (stock, money owed, payments).
 * A copy with the reason stays in the Activity log. Managers send a request instead; an admin decides it under Approvals. */
import { useState } from 'react';
import { Loader2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from './ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from './ui/dialog';
import { approvalsAPI, hardDeleteAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Field, errText, inputCls } from './kit/PageBits';

export default function HardDeleteButton({ type, id, label = 'Delete for good', onDeleted, testid, className = '' }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [ack, setAck] = useState(false);
  const [filed, setFiled] = useState(null);        // the server says its GST return has probably gone in
  const [busy, setBusy] = useState(false);
  const { isAdmin } = useAuth();
  const call = { sale: hardDeleteAPI.sale, purchase_order: hardDeleteAPI.purchaseOrder, delivery: hardDeleteAPI.delivery }[type];
  const close = () => { setOpen(false); setReason(''); setAck(false); setFiled(null); };
  const go = async () => {
    if (reason.trim().length < 3) { toast.error('Say why it is being deleted'); return; }
    setBusy(true);
    try {
      if (!isAdmin) {
        await approvalsAPI.create({ type: 'deletion', entity_type: type, entity_id: id, description: reason.trim(), data_payload: { gst_warning_acknowledged: ack } });
        toast.success('Sent to an admin. You can follow it under Approvals.');
      } else { await call(id, { reason: reason.trim(), gst_warning_acknowledged: ack }); toast.success('Deleted'); }
      close(); onDeleted?.();
    } catch (e) {
      if (e.response?.status === 409 && !ack) setFiled(errText(e, 'Its GST return has probably been filed already.'));
      else toast.error(errText(e, 'Could not delete it'));
    } finally { setBusy(false); }
  };
  return (
    <>
      <Button variant="ghost" onClick={() => setOpen(true)} className={`h-10 text-rose-700 ${className}`} aria-label={label || 'Delete for good'} data-testid={testid || `hard-delete-${type}-${id}`}><Trash2 className={`h-4 w-4 ${label ? 'mr-1.5' : ''}`} />{label && (isAdmin ? label : 'Ask to delete')}</Button>
      <Dialog open={open} onOpenChange={(o) => (o ? setOpen(true) : close())}>
        <DialogContent className="max-w-md" data-testid={`hard-delete-dialog-${type}`}>
          <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">{isAdmin ? 'Delete it for good?' : 'Ask an admin to delete it?'}</DialogTitle><DialogDescription className="text-sm text-slate-600">It leaves every list and report, and stock and money go back as if it was never entered. A copy with your reason stays in the Activity log.</DialogDescription></DialogHeader>
          <Field label="Why?"><input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Entered twice" className={inputCls} data-testid="hard-delete-reason" /></Field>
          {filed && <label className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950" data-testid="gst-ack-label"><input type="checkbox" className="mt-0.5 h-4 w-4 accent-amber-600" checked={ack} onChange={(e) => setAck(e.target.checked)} data-testid="gst-ack-checkbox" /><span>{filed} Delete it anyway.</span></label>}
          <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={close}>Keep it</Button><Button variant="destructive" className="h-11" onClick={go} disabled={busy || (filed && !ack)} data-testid="confirm-hard-delete-btn">{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{isAdmin ? 'Delete for good' : 'Send the request'}</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
