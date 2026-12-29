/* In-app confirmation box, used instead of the browser's window.confirm (which looks like a system error,
 * blocks the page and can't be styled).
 *
 *   if (!(await confirmAction('Delete this expense entry?'))) return;
 *   await confirmAction({ title: 'Relieve Ravi now?', message: 'Their login is switched off.', confirmLabel: 'Relieve', tone: 'danger' })
 *   const why = await askReason({ title: 'Remove this payment?', confirmLabel: 'Remove' });   // the words typed, or null when they went back
 *
 *   items: [{title, day, by, link}] shows the records the question is about, each opening in a new tab.
 *
 * A plain message is split into a title (its first question or sentence) and the rest as detail; the button
 * is named after the message's first word when that word is an action ("Delete", "Archive", "Approve" …). */
import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, HelpCircle } from 'lucide-react';
import { Button } from '../ui/button';
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '../ui/alert-dialog';

const DANGER = new Set(['delete', 'remove', 'purge', 'disconnect', 'delist', 'archive', 'retire', 'relieve', 'reject', 'cancel', 'turn', 'permanently', 'revoke', 'discard', 'clear', 'reset']);
const ACTIONS = new Set([...DANGER, 'approve', 'seed', 'make', 'send', 'mark', 'close', 'restore', 'publish', 'replace', 'continue']);

const dayWords = (d) => { const t = d && new Date(`${String(d).slice(0, 10)}T00:00:00`); return t && !Number.isNaN(t.getTime()) ? t.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : ''; };

let host = null;
const waiting = [];

export function confirmAction(opts) {
  const o = typeof opts === 'string' ? { message: opts } : { ...(opts || {}) };
  return new Promise((resolve) => {
    const req = { ...o, resolve };
    if (host) host(req); else waiting.push(req);
  });
}

/** Asks for a short reason as well; resolves to what was typed, or null when they went back. */
export function askReason(opts) {
  const o = typeof opts === 'string' ? { title: opts } : { ...(opts || {}) };
  return confirmAction({ label: 'Reason', placeholder: '', tone: 'danger', ...o, input: true });
}

function describe(req) {
  let { title, message = '', confirmLabel, tone } = req;
  if (!title) {
    // split at the question only — a full stop can sit inside a name ("S. Ravi", "ABC Solar Pvt. Ltd.")
    const m = String(message).match(/^([\s\S]+?\?)(\s+|$)([\s\S]*)$/);
    if (m) { title = m[1]; message = m[3]; } else if (String(message).length <= 90) { title = message; message = ''; } else { title = 'Please confirm'; }
  }
  const first = String(title).trim().split(/\s+/)[0].toLowerCase().replace(/[^a-z]/g, '');
  if (!confirmLabel) {
    if (first === 'turn') confirmLabel = /\boff\b/i.test(title) ? 'Turn off' : 'Turn on';
    else if (first === 'permanently') confirmLabel = 'Delete for good';
    else if (first === 'are') confirmLabel = 'Yes, continue';
    else confirmLabel = ACTIONS.has(first) ? first[0].toUpperCase() + first.slice(1) : 'Continue';
  }
  if (!tone) tone = DANGER.has(first) || /delete|remove|cannot be undone|can't be undone/i.test(title) ? 'danger' : 'default';
  const cancelLabel = req.cancelLabel || (first === 'cancel' ? 'Keep it' : 'Go back');
  return { title, message, confirmLabel, tone, cancelLabel };
}

export function ConfirmHost() {
  const [queue, setQueue] = useState([]);
  const okRef = useRef(null);
  const backRef = useRef(null);
  const wordsRef = useRef(null);
  const [words, setWords] = useState('');
  useEffect(() => {
    host = (req) => setQueue((q) => [...q, req]);
    if (waiting.length) setQueue((q) => [...q, ...waiting.splice(0)]);
    return () => { host = null; };
  }, []);
  const cur = queue[0];
  const done = useCallback((answer) => {
    setQueue((q) => { if (q[0]) q[0].resolve(q[0].input && !answer ? null : answer); return q.slice(1); });
    setWords('');
  }, []);
  if (!cur) return null;
  const d = describe(cur);
  const danger = d.tone === 'danger';
  const Icon = danger ? AlertTriangle : HelpCircle;
  return (
    <AlertDialog open onOpenChange={(o) => { if (!o) done(false); }}>
      <AlertDialogContent className="max-w-md" data-testid="confirm-dialog"
        onOpenAutoFocus={(e) => { e.preventDefault(); (cur.input ? wordsRef : danger ? backRef : okRef).current?.focus(); }}>
        <AlertDialogHeader className="flex-row items-start gap-3 space-y-0 text-left">
          <span className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${danger ? 'bg-red-50 text-red-600' : 'bg-emerald-50 text-emerald-700'}`}><Icon className="h-[18px] w-[18px]" /></span>
          <div className="min-w-0 space-y-1.5">
            <AlertDialogTitle className="font-['Outfit'] text-lg leading-snug">{d.title}</AlertDialogTitle>
            {d.message
              ? <AlertDialogDescription className="whitespace-pre-line text-sm leading-relaxed text-slate-600">{d.message}</AlertDialogDescription>
              : <AlertDialogDescription className="sr-only">Confirm or go back</AlertDialogDescription>}
            {cur.items?.length > 0 && <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 text-left text-sm" data-testid="confirm-items">
              {cur.items.map((it, i) => <li key={i} className="px-3 py-2">{it.link ? <a href={it.link} target="_blank" rel="noreferrer" className="font-medium text-emerald-700 hover:underline">{it.title}</a> : <span className="font-medium text-slate-900">{it.title}</span>}<span className="block text-xs text-slate-500">{[dayWords(it.day), it.by && `entered by ${it.by}`].filter(Boolean).join(', ')}</span></li>)}
            </ul>}
          </div>
        </AlertDialogHeader>
        {cur.input && (
          <label className="block space-y-1">
            <span className="text-xs font-medium text-slate-700">{cur.label}</span>
            <input ref={wordsRef} value={words} onChange={(e) => setWords(e.target.value)} maxLength={300} placeholder={cur.placeholder}
              onKeyDown={(e) => { if (e.key === 'Enter' && words.trim()) { e.preventDefault(); done(words.trim()); } }}
              className="h-11 w-full rounded-md border border-slate-300 bg-white px-3 text-sm outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/25" data-testid="confirm-reason" />
          </label>
        )}
        <AlertDialogFooter className="gap-2 sm:gap-2">
          <Button type="button" ref={backRef} variant="outline" onClick={() => done(false)} data-testid="confirm-cancel">{d.cancelLabel}</Button>
          <Button type="button" ref={okRef} variant={danger ? 'destructive' : 'default'} disabled={cur.input && !words.trim()} onClick={() => done(cur.input ? words.trim() : true)} data-testid="confirm-ok">{d.confirmLabel}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
