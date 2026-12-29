/* Notice days, departments and how late counts as late. */
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { hrAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Field, errText } from '../kit/PageBits';
import { EXIT_TYPES } from './hrBits';

export default function SettingsDialog({ open, settings, onOpenChange, onSaved }) {
  const [f, setF] = useState(null);
  useEffect(() => { if (open && settings) setF({ ...settings, departments_text: settings.departments.join('\n') }); }, [open, settings]);
  if (!f) return null;
  const save = async () => {
    try { await hrAPI.saveSettings({ notice_days: f.notice_days, grace_minutes: Number(f.grace_minutes) || 0, departments: f.departments_text.split('\n').map((x) => x.trim()).filter(Boolean) }); toast.success('HR settings saved'); onSaved(); onOpenChange(false); }
    catch (e) { toast.error(errText(e)); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] max-w-sm overflow-y-auto" data-testid="hr-settings">
        <DialogHeader><DialogTitle>HR settings</DialogTitle></DialogHeader>
        <div className="space-y-2">
          <p className="text-xs font-semibold text-slate-500">Notice period (days)</p>
          {EXIT_TYPES.map(([k, l]) => <Field key={k} label={l}><Input type="number" inputMode="numeric" value={f.notice_days[k] ?? 0} onChange={(e) => setF({ ...f, notice_days: { ...f.notice_days, [k]: Number(e.target.value) } })} className="h-11" /></Field>)}
          <Field label="Late after (minutes past shift start)"><Input type="number" inputMode="numeric" value={f.grace_minutes} onChange={(e) => setF({ ...f, grace_minutes: e.target.value })} className="h-11" /></Field>
          <Field label="Departments" hint="One per line"><textarea rows={6} value={f.departments_text} onChange={(e) => setF({ ...f, departments_text: e.target.value })} className="w-full rounded-md border border-slate-200 p-2 text-sm outline-none focus:border-emerald-400" /></Field>
        </div>
        <DialogFooter><Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} className="bg-emerald-600 text-white">Save</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
