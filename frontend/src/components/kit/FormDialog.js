/* A small form in a box, and a longer one in a side panel: title on top, fields that scroll, Cancel and the action at the bottom. */
import { Loader2 } from 'lucide-react';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../ui/sheet';

const Actions = ({ onClose, onSave, save, busy, danger, testid, extra }) => (
  <>{extra}<Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className={`h-11 px-5 text-white ${danger ? 'bg-rose-600 hover:bg-rose-700' : 'bg-emerald-600 hover:bg-emerald-700'}`} disabled={busy} onClick={onSave} data-testid={`${testid}-save`}>{busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}{save}</Button></>
);

export function FormDialog({ open, onClose, title, text, children, save = 'Save', busy, danger, onSave, testid = 'form' }) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[92dvh] max-w-md flex-col gap-0 p-0" data-testid={testid}>
        <DialogHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><DialogTitle className="pr-6 font-['Outfit']">{title}</DialogTitle><DialogDescription className={text ? 'text-xs' : 'sr-only'}>{text || title}</DialogDescription></DialogHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">{children}</div>
        <DialogFooter className="flex-row justify-end gap-2 border-t border-slate-100 px-5 py-3"><Actions {...{ onClose, onSave, save, busy, danger, testid }} /></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function FormSheet({ open, onClose, title, children, save = 'Save', busy, onSave, testid = 'form', wide, extra }) {
  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className={`flex w-full flex-col gap-0 p-0 ${wide ? 'sm:max-w-2xl' : 'sm:max-w-lg'}`} data-testid={testid}>
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="pr-6 font-['Outfit']">{title}</SheetTitle><SheetDescription className="sr-only">{title}</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">{children}</div>
        <div className="flex items-center justify-end gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"><Actions {...{ onClose, onSave, save, busy, testid, extra }} /></div>
      </SheetContent>
    </Sheet>
  );
}
