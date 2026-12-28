/* On a finished project: has the customer asked for a maintenance contract? Then they show up under Maintenance, Offers. */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { amcAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Card, errText, fmtDate } from '../kit/PageBits';

export default function AmcInterest({ projectId, interest, onChanged }) {
  const [busy, setBusy] = useState(false);
  const yes = !!interest?.interested;
  const set = async (interested) => {
    setBusy(true);
    try { await amcAPI.setInterest(projectId, { interested, notes: '' }); toast.success(interested ? 'Added to the maintenance offers' : 'Taken off the maintenance offers'); onChanged?.(); }
    catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <Card title="Maintenance contract" testid="amc-interest-card">
      <div className="flex flex-wrap items-center justify-between gap-3"><p className="min-w-[12rem] flex-1 text-sm text-slate-700">{yes ? <>The customer asked for one{interest.set_by ? `, noted by ${interest.set_by} on ${fmtDate(interest.set_at)}` : ''}. <Link to="/dashboard/amc?tab=offers" className="text-emerald-700 underline">Open the offers</Link></> : 'Has the customer asked for a yearly maintenance contract?'}</p>
        {yes ? <Button variant="outline" className="h-10" disabled={busy} onClick={() => set(false)} data-testid="amc-interest-off">Not any more</Button> : <Button variant="outline" className="h-10" disabled={busy} onClick={() => set(true)} data-testid="amc-interest-on">Yes, they asked</Button>}</div>
    </Card>
  );
}
