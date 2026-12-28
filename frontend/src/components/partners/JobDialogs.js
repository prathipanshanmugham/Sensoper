/* Paying for a job (or what was held back from it), and noting how it went. */
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { partnersAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Field, StarInput, errText, inputCls, todayISO } from '../kit/PageBits';
import { AmountInput, Choice, Group, MODES, money, num } from '../accounts/bits';

const KIND = [['advance', 'Advance'], ['milestone', 'Part payment'], ['final', 'Final']];
const Foot = ({ busy, onClose, onSave, label, testid }) => <DialogFooter className="flex-row justify-end gap-2"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={onSave} data-testid={testid}>{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{label}</Button></DialogFooter>;

/** `pay`: { job, held: true } to pay what was held back. */
export function PayJobDialog({ pay, partner, onClose, onDone }) {
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  const job = pay?.job, held = !!pay?.held;
  useEffect(() => { if (job) setF({ amount: held ? String(job.retention_open) : '', type: job.actual_completion ? 'final' : job.paid > 0 ? 'milestone' : 'advance', mode: 'bank', date: todayISO(), reference: '', notes: '' }); }, [job, held]);
  if (!job) return null;
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e?.target ? e.target.value : e }));
  const save = async () => {
    if (!held && !(num(f.amount) > 0)) { toast.error('Enter the amount paid'); return; }
    setBusy(true);
    try {
      if (held) await partnersAPI.releaseRetention(job.id, { mode: f.mode, reference: f.reference, date: f.date });
      else await partnersAPI.recordPayment(partner.id, { assignment_id: job.id, amount: num(f.amount), mode: f.mode, type: f.type, reference: f.reference, notes: f.notes, date: f.date });
      toast.success('Payment saved'); onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save the payment')); } finally { setBusy(false); }
  };
  const left = !held && num(f.amount) > 0 ? Math.round((job.payable_now - num(f.amount)) * 100) / 100 : null;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92dvh] max-w-md overflow-y-auto" data-testid="pay-job">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">{held ? `Pay what was held back: ${money(job.retention_open)}` : `Pay ${partner.name}`}</DialogTitle><DialogDescription className="text-xs">{job.project_name}{held ? '' : `, ${money(job.payable_now)} can be paid now${job.retention_open > 0 ? `; ${money(job.retention_open)} stays back until commissioning` : ''}`}</DialogDescription></DialogHeader>
        <div className="space-y-4">
          {!held && <><Field label="Amount paid *" hint={left == null ? undefined : left > 0.99 ? `${money(left)} will still be due` : left < -1 ? `That is ${money(-left)} more than can be paid now` : 'Pays all that is due now'}><AmountInput value={f.amount} onChange={set('amount')} testid="payment-amount-input" autoFocus /></Field><Group label="What is it?"><Choice options={KIND} value={f.type} onChange={set('type')} testid="payment-type" label="What is it" /></Group></>}
          <Group label="Paid by"><Choice options={MODES.filter(([k]) => k !== 'card')} value={f.mode} onChange={set('mode')} testid="payment-mode" label="Paid by" /></Group>
          <div className="grid grid-cols-2 gap-3"><Field label="Paid on"><input type="date" max={todayISO()} value={f.date} onChange={set('date')} className={inputCls} /></Field><Field label="Reference"><input value={f.reference} onChange={set('reference')} placeholder="UTR or cheque no." className={inputCls} /></Field></div>
          <p className="text-xs text-slate-500">It comes off cash in hand or the bank in Accounts.</p>
        </div>
        <Foot busy={busy} onClose={onClose} onSave={save} label="Save payment" testid="payment-submit-btn" />
      </DialogContent>
    </Dialog>
  );
}

export function JobDialog({ job, onClose, onDone }) {
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (job) setF({ status: ['assigned', 'in_progress', 'completed', 'cancelled'].includes(job.status) ? job.status : 'completed', actual_completion: job.actual_completion || '', quality_rating: job.quality_rating || 0, quality_notes: job.quality_notes || '', delay_reason: job.delay_reason || '' }); }, [job]);
  if (!job) return null;
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e?.target ? e.target.value : e }));
  const done = f.status === 'completed', settled = ['payment_pending', 'closed'].includes(job.status);
  const save = async () => {
    setBusy(true);
    try {
      await partnersAPI.updateAssignment(job.id, { ...(settled && done ? {} : { status: f.status }), ...(done ? { actual_completion: f.actual_completion || todayISO(), ...(f.quality_rating ? { quality_rating: f.quality_rating } : {}) } : {}), quality_notes: f.quality_notes, delay_reason: f.delay_reason });
      toast.success('Saved'); onDone(); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const late = done && job.expected_completion && (f.actual_completion || todayISO()) > job.expected_completion;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92dvh] max-w-md overflow-y-auto" data-testid="update-job">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">How is it going?</DialogTitle><DialogDescription className="text-xs">{job.project_name}</DialogDescription></DialogHeader>
        <div className="space-y-4">
          <Group label="The work is"><Choice options={[['assigned', 'Not started'], ['in_progress', 'Going on'], ['completed', 'Finished'], ['cancelled', 'Called off']]} value={f.status} onChange={set('status')} testid="job-status" label="The work is" /></Group>
          {done && <><Field label="Finished on"><input type="date" max={todayISO()} value={f.actual_completion || todayISO()} onChange={set('actual_completion')} className={inputCls} data-testid="job-finished" /></Field><StarInput label="How good was the work?" value={f.quality_rating} onChange={set('quality_rating')} testid="job-rating" /></>}
          {late && <Field label="Why was it late?"><input value={f.delay_reason} onChange={set('delay_reason')} className={inputCls} /></Field>}
          <Field label="Note"><input value={f.quality_notes} onChange={set('quality_notes')} className={inputCls} /></Field>
        </div>
        <Foot busy={busy} onClose={onClose} onSave={save} label="Save" testid="job-save" />
      </DialogContent>
    </Dialog>
  );
}
