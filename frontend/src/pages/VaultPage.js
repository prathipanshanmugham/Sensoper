/* Company logins: passwords of the services the company uses, such as the domain, hosting or bank. Admins only; every look is noted. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { ChevronRight, Copy, ExternalLink, Eye, EyeOff, KeyRound, Pencil, Plus, Search, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { vaultAPI } from '../utils/api';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { box, Card, Chip, Empty, errText, Field, fmtDate, inputCls, Loading, PageHeader, PillTabs } from '../components/kit/PageBits';
import { FormSheet } from '../components/kit/FormDialog';
import { Facts } from '../components/project/bits';
import { confirmAction } from '../components/kit/confirm';

const KINDS = [['email', 'Email'], ['hosting', 'Hosting'], ['domain', 'Domain'], ['financial', 'Bank and money'], ['software', 'Software'], ['other', 'Other']];
const STEP = [['none', 'No second step'], ['authenticator_app', 'Authenticator app'], ['sms', 'Code by SMS'], ['backup_codes', 'Backup codes']];
const DID = { reveal: 'Looked at the password', create: 'Added', update: 'Changed the details', rotate: 'Changed the password' };
const name = (list, k) => (list.find(([x]) => x === k) || [0, k])[1];
const blank = { service_name: '', category: 'other', account_identifier: '', password: '', url: '', owner: '', associated_phone: '', two_fa_method: 'none', rotation_days: '', notes: '' };
const SHOWN_FOR = 30;

function Login({ item, onEdit, onClose, onSeen, onDeleted }) {
  const [plain, setPlain] = useState(null);
  const [log, setLog] = useState(null);
  const timer = useRef(null);
  const seen = useCallback(() => vaultAPI.accessLog(item.id).then((r) => setLog(r.data)).catch(() => setLog([])), [item.id]);
  useEffect(() => { seen(); return () => clearTimeout(timer.current); }, [seen]);
  const show = async () => {
    if (plain) { setPlain(null); return; }
    try { const r = await vaultAPI.reveal(item.id); setPlain(r.data.password); clearTimeout(timer.current); timer.current = setTimeout(() => setPlain(null), SHOWN_FOR * 1000); seen(); onSeen(); } catch (e) { toast.error(errText(e, 'Could not open the password')); }
  };
  const copy = async () => { try { await navigator.clipboard.writeText(plain); toast.success('Copied'); } catch { toast.error('Could not copy. Hold your finger on the password instead.'); } };
  const remove = async () => {
    if (!await confirmAction({ title: `Delete the login for ${item.service_name}?`, message: 'The password goes for good. The activity log keeps a line about it.', confirmLabel: 'Delete', tone: 'danger' })) return;
    try { await vaultAPI.remove(item.id); toast.success('Deleted'); onDeleted(); } catch (e) { toast.error(errText(e, 'Could not delete it')); }
  };
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="vault-sheet">
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="pr-6 font-['Outfit']">{item.service_name}</SheetTitle><SheetDescription>{item.account_identifier}</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
          <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
            <span className={`min-w-0 flex-1 select-all break-all font-mono text-sm ${plain ? 'text-slate-900' : 'tracking-widest text-slate-400'}`} data-testid="vault-password">{plain || '••••••••••'}</span>
            {plain && <Button variant="ghost" className="h-11 w-11 shrink-0 p-0" onClick={copy} aria-label="Copy the password" data-testid="vault-copy"><Copy className="h-4 w-4" /></Button>}
            <Button variant="outline" className="h-11 shrink-0 gap-1.5" onClick={show} data-testid="vault-reveal">{plain ? <><EyeOff className="h-4 w-4" />Hide</> : <><Eye className="h-4 w-4" />Show</>}</Button>
          </div>
          {plain && <p className="!mt-1.5 text-xs text-slate-500">It hides by itself after {SHOWN_FOR} seconds.</p>}
          <Facts rows={[['Kind', name(KINDS, item.category)], ['Password changed', item.last_rotated && fmtDate(item.last_rotated)], ['New password every', `${item.rotation_days} days`], ['Second step', name(STEP, item.two_fa_enabled ? item.two_fa_method : 'none')], ['Phone for codes', item.associated_phone], ['Who looks after it', item.owner],
            ['Address', item.url && <a href={item.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 break-all text-emerald-700 hover:underline">{item.url.replace(/^https?:\/\//, '')}<ExternalLink className="h-3.5 w-3.5 shrink-0" /></a>], ['Notes', item.notes]]} />
          <section><p className="mb-1 text-sm font-semibold text-slate-900">Who opened it</p>
            {!log ? <Loading /> : log.length === 0 ? <p className="text-sm text-slate-500">Nobody yet.</p> : <ul className="divide-y divide-slate-100" data-testid="vault-log">{log.slice(0, 30).map((a, i) => <li key={i} className="flex justify-between gap-3 py-2 text-sm"><span className="text-slate-800">{a.user_name}<span className="block text-xs text-slate-500">{DID[a.action] || a.action}</span></span><span className="shrink-0 text-xs text-slate-500">{new Date(a.timestamp).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}</span></li>)}</ul>}
          </section>
        </div>
        <div className="flex items-center gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
          <Button variant="ghost" className="h-11 gap-1.5 text-rose-700 hover:bg-rose-50" onClick={remove} data-testid="vault-delete"><Trash2 className="h-4 w-4" />Delete</Button><span className="flex-1" />
          <Button className="h-11 gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => onEdit(item)} data-testid="vault-edit"><Pencil className="h-4 w-4" />Edit</Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}

export default function VaultPage() {
  const [items, setItems] = useState(null);
  const [every, setEvery] = useState(90);
  const [tab, setTab] = useState('all');
  const [q, setQ] = useState('');
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => Promise.all([vaultAPI.list(), vaultAPI.dashboard()]).then(([l, d]) => { setItems(l.data); setEvery(d.data.rotation_days); }).catch((e) => { toast.error(errText(e, 'Could not load the logins')); setItems([]); }), []);
  useEffect(() => { load(); }, [load]);

  const edit = (i) => { setOpen(null); setForm({ ...blank, ...Object.fromEntries(Object.keys(blank).map((k) => [k, i[k] ?? blank[k]])), id: i.id, password: '', two_fa_method: i.two_fa_enabled ? i.two_fa_method : 'none', rotation_days: i.rotation_source === 'service' ? i.rotation_days : '' }); };
  const save = async () => {
    const { id, ...f } = form;
    if (!f.service_name.trim() || !f.account_identifier.trim()) { toast.error('Enter the service and the user name'); return; }
    if (!id && !f.password) { toast.error('Enter the password'); return; }
    const body = { ...f, two_fa_enabled: f.two_fa_method !== 'none', rotation_days: f.rotation_days ? Number(f.rotation_days) : id ? 0 : null };
    if (id && !f.password) delete body.password;
    setBusy(true);
    try { await (id ? vaultAPI.update(id, body) : vaultAPI.create(body)); toast.success('Saved'); setForm(null); load(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const setDays = async (n) => { try { await vaultAPI.setConfig(n); setEvery(n); toast.success('Saved'); load(); } catch (e) { toast.error(errText(e, 'Could not save')); } };

  if (!items) return <Loading />;
  const old = items.filter((i) => i.rotation_stale), bare = items.filter((i) => !i.two_fa_enabled), s = q.trim().toLowerCase();
  const rows = (tab === 'old' ? old : tab === 'bare' ? bare : items).filter((i) => !s || `${i.service_name} ${i.account_identifier} ${i.owner} ${name(KINDS, i.category)}`.toLowerCase().includes(s));
  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4 sm:p-6" data-testid="vault-page">
      <PageHeader icon={KeyRound} title="Company logins" sub="Passwords of the services the company uses. Only admins see them, and every look is noted.">
        <Button className="h-11 w-full gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700 sm:w-auto" onClick={() => setForm({ ...blank })} data-testid="vault-new-btn"><Plus className="h-4 w-4" />Add a login</Button>
      </PageHeader>
      {items.length === 0 ? <Empty icon={KeyRound} title="No logins yet" text="Start with the ones that would hurt most to lose: the domain, the company email and the bank." /> : (<>
        <PillTabs testid="vault-tab" value={tab} onChange={setTab} tabs={[['all', `All ${items.length}`], ['old', 'Old password', old.length], ['bare', 'No second step', bare.length]]} />
        {items.length > 8 && <div className="relative"><Search className="pointer-events-none absolute left-3 top-3.5 h-4 w-4 text-slate-400" /><input value={q} onChange={(e) => setQ(e.target.value)} className={box('pl-9')} placeholder="Find a service or user name" aria-label="Find a login" data-testid="vault-search" /></div>}
        <Card className="!p-0"><ul className="divide-y divide-slate-100" data-testid="vault-list">
          {rows.map((i) => (
            <li key={i.id}><button type="button" onClick={() => setOpen(i)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`vault-row-${i.id}`}>
              <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{i.service_name}</span><span className="block truncate text-xs text-slate-500">{i.account_identifier}{i.owner ? `, ${i.owner}` : ''}</span></span>
              <span className="flex shrink-0 flex-col items-end gap-1">{i.rotation_stale && <Chip tone="amber">Old password</Chip>}{!i.two_fa_enabled && <Chip>No second step</Chip>}</span><ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />
            </button></li>
          ))}
          {!rows.length && <li className="px-4 py-6 text-center text-sm text-slate-500">Nothing here.</li>}
        </ul></Card>
        <div className="flex items-center justify-between gap-3 px-1 text-sm text-slate-700"><label htmlFor="vault-every">A password is old after</label><select id="vault-every" value={every} onChange={(e) => setDays(Number(e.target.value))} className={`${inputCls} w-auto`} data-testid="vault-rotation-days">{[...new Set([30, 60, 90, 180, 365, every])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>{n} days</option>)}</select></div>
      </>)}

      {open && <Login key={open.id} item={open} onEdit={edit} onClose={() => setOpen(null)} onSeen={load} onDeleted={() => { setOpen(null); load(); }} />}
      {form && (
        <FormSheet open onClose={() => setForm(null)} title={form.id ? 'Change this login' : 'Add a login'} busy={busy} onSave={save} testid="vault-form">
          <Field label="Service"><input value={form.service_name} onChange={(e) => setForm({ ...form, service_name: e.target.value })} className={inputCls} placeholder="Google Workspace" data-testid="vault-service-input" /></Field>
          <Field label="Kind"><select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} className={inputCls} data-testid="vault-category-select">{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Field label="User name or email"><input value={form.account_identifier} autoComplete="off" onChange={(e) => setForm({ ...form, account_identifier: e.target.value })} className={inputCls} data-testid="vault-account-input" /></Field>
          <Field label={form.id ? 'New password' : 'Password'} hint={form.id ? 'Leave it empty to keep the one saved.' : ''}><input type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} className={inputCls} data-testid="vault-password-input" /></Field>
          <Field label="Second step at sign-in"><select value={form.two_fa_method} onChange={(e) => setForm({ ...form, two_fa_method: e.target.value })} className={inputCls} data-testid="vault-2fa-select">{STEP.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Field label="Phone that gets the codes"><input inputMode="tel" value={form.associated_phone} onChange={(e) => setForm({ ...form, associated_phone: e.target.value })} className={inputCls} /></Field>
          <Field label="Address of the sign-in page"><input value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} className={inputCls} placeholder="admin.google.com" /></Field>
          <Field label="Who looks after it"><input value={form.owner} onChange={(e) => setForm({ ...form, owner: e.target.value })} className={inputCls} /></Field>
          <Field label="New password every (days)" hint={`Empty means ${every} days, like the others.`}><input inputMode="numeric" value={form.rotation_days} onChange={(e) => setForm({ ...form, rotation_days: e.target.value.replace(/\D/g, '') })} className={inputCls} /></Field>
          <Field label="Notes"><textarea rows={3} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} className={`${inputCls} h-auto py-2`} /></Field>
        </FormSheet>
      )}
    </div>
  );
}
