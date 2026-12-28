/* The kinds of kit: on-grid, hybrid, solar camera … */
import { useState } from 'react';
import { toast } from 'sonner';
import { kitCategoriesAPI } from '../../utils/api';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '../ui/dialog';
import { box, errText } from '../kit/PageBits';

export default function KitKinds({ open, kinds, onClose, onChanged }) {
  const [name, setName] = useState('');
  const [edit, setEdit] = useState(null);          // {id, label}
  const run = async (call, ok) => { try { await call(); toast.success(ok); onChanged(); return true; } catch (e) { toast.error(errText(e, 'Could not save')); return false; } };
  const add = async () => { if (name.trim() && await run(() => kitCategoriesAPI.create({ label: name.trim() }), 'Added')) setName(''); };
  const rename = async () => { if (edit.label.trim() && await run(() => kitCategoriesAPI.update(edit.id, { label: edit.label.trim() }), 'Saved')) setEdit(null); };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}><DialogContent className="flex max-h-[88dvh] max-w-md flex-col gap-0 p-0" data-testid="kit-categories-dialog">
      <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="font-['Outfit']">Kinds of kit</DialogTitle><DialogDescription className="text-xs">Add a line of products you sell as a set, such as street lights.</DialogDescription></DialogHeader>
      <div className="flex gap-2 px-5 pt-4"><input value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && add()} placeholder="Solar street light" aria-label="New kind" className={box()} data-testid="kit-cat-new-label" /><Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" disabled={!name.trim()} onClick={add} data-testid="kit-cat-add">Add</Button></div>
      <ul className="min-h-0 flex-1 divide-y divide-slate-100 overflow-y-auto px-5 py-2" data-testid="kit-cat-list">{kinds.map((c) => <li key={c.id} className="flex min-h-[52px] items-center gap-2 py-1.5 text-sm">
        {edit?.id === c.id ? <><input autoFocus value={edit.label} onChange={(e) => setEdit({ ...edit, label: e.target.value })} onKeyDown={(e) => e.key === 'Enter' && rename()} aria-label="Name" className={box()} /><Button variant="outline" className="h-11" onClick={rename}>Save</Button></> : <>
          <span className={`min-w-0 flex-1 ${c.active ? 'text-slate-900' : 'text-slate-400'}`}>{c.label}<span className="block text-xs text-slate-500">{c.active ? `${c.kit_count} ${c.kit_count === 1 ? 'kit' : 'kits'}` : 'Off'}</span></span>
          <button type="button" className="min-h-[44px] px-1 font-medium text-emerald-700 underline" onClick={() => setEdit({ id: c.id, label: c.label })}>Rename</button>
          {!c.builtin && <button type="button" className="min-h-[44px] px-1 font-medium text-slate-600 underline" onClick={() => run(() => kitCategoriesAPI.update(c.id, { active: !c.active }), c.active ? 'Switched off' : 'Switched on')} data-testid={`kit-cat-toggle-${c.slug}`}>{c.active ? 'Switch off' : 'Switch on'}</button>}</>}
      </li>)}</ul>
    </DialogContent></Dialog>
  );
}
