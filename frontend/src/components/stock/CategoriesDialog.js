/* Stock categories: add one, or remove one nothing uses. */
import { useState } from 'react';
import { Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { inventoryAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '../ui/dialog';
import { box, errText } from '../kit/PageBits';
import { confirmAction } from '../kit/confirm';

export default function CategoriesDialog({ open, categories, items, onClose, onChanged }) {
  const { isAdmin } = useAuth();
  const [name, setName] = useState('');
  const add = async () => {
    const slug = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
    if (!slug) return;
    try { await inventoryAPI.createCategory({ name: name.trim(), slug, description: '' }); setName(''); onChanged(); } catch (e) { toast.error(errText(e, 'Could not add it')); }
  };
  const remove = async (c) => { if (!(await confirmAction({ title: `Remove ${c.name}?`, confirmLabel: 'Remove', tone: 'danger' }))) return; try { await inventoryAPI.deleteCategory(c.id); onChanged(); } catch (e) { toast.error(errText(e, 'Could not remove it')); } };
  const used = (c) => items.filter((i) => i.category === c.slug).length;
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92dvh] max-w-md overflow-y-auto" data-testid="categories-dialog">
        <DialogHeader className="text-left"><DialogTitle className="font-['Outfit']">Categories</DialogTitle><DialogDescription className="sr-only">Add or remove stock categories</DialogDescription></DialogHeader>
        <div className="flex gap-2"><input value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') add(); }} placeholder="New category" aria-label="New category" className={box()} data-testid="new-cat-name" /><Button className="h-11" disabled={!name.trim()} onClick={add} data-testid="create-cat-btn">Add</Button></div>
        <ul className="divide-y divide-slate-100 text-sm">{categories.map((c) => <li key={c.id} className="flex items-center gap-3 py-2"><span className="min-w-0 flex-1">{c.name}</span><span className="text-xs text-slate-500">{used(c) ? `${used(c)} ${used(c) === 1 ? 'item' : 'items'}` : 'Empty'}</span>{isAdmin && !used(c) && <Button variant="ghost" size="icon" className="h-9 w-9 text-slate-400 hover:text-rose-700" aria-label={`Remove ${c.name}`} onClick={() => remove(c)}><Trash2 className="h-4 w-4" /></Button>}</li>)}</ul>
      </DialogContent>
    </Dialog>
  );
}
