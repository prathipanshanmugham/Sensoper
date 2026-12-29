/* My login & security: change your password, add a second step at sign-in and, for admins, how safe everybody's login is. */
import { useCallback, useEffect, useState } from 'react';
import { ChevronRight, KeyRound, ShieldCheck, ShieldOff } from 'lucide-react';
import { toast } from 'sonner';
import { useAuth } from '../contexts/AuthContext';
import { authAPI, securityAPI } from '../utils/api';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Chip, errText, Field, fmtDate, inputCls, Loading, PageHeader } from '../components/kit/PageBits';
import { FormDialog } from '../components/kit/FormDialog';
import { Facts } from '../components/project/bits';
import { confirmAction } from '../components/kit/confirm';

const days = (n) => (n == null ? 'Not known' : n === 0 ? 'Today' : `${n} day${n === 1 ? '' : 's'} ago`);

function MyLogin({ onChanged }) {
  const [s, setS] = useState(null);
  const [pw, setPw] = useState(null);
  const [setup, setSetup] = useState(null);
  const [off, setOff] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => authAPI.twoFaStatus().then((r) => setS(r.data)).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  const act = async (fn, done, close) => {
    setBusy(true);
    try { const r = await fn(); if (done) toast.success(done === true ? r.data.message : done); close?.(r.data); load(); onChanged?.(); } catch (e) { toast.error(errText(e, 'That didn’t work. Try again.')); } finally { setBusy(false); }
  };
  const change = () => {
    if (pw.next.length < 8) { toast.error('The new password needs at least 8 characters'); return; }
    if (pw.next !== pw.again) { toast.error('The two new passwords are not the same'); return; }
    act(() => authAPI.changePassword(pw.now, pw.next), true, () => setPw(null));
  };
  if (!s) return <Loading />;
  return (
    <Card title="Your login" testid="my-security-card">
      {s.must_reset_password && <p className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950" data-testid="must-reset-banner">Please choose your own password now.</p>}
      <ul className="divide-y divide-slate-100">
        <li className="flex items-center gap-3 py-3"><span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">Password</span><span className={`block text-xs ${s.password_age_days > s.rotation_days ? 'text-amber-800' : 'text-slate-500'}`} data-testid="my-password-age">Changed {days(s.password_age_days).toLowerCase()}{s.password_age_days > s.rotation_days ? ', time for a new one' : ''}</span></span>
          <Button variant="outline" className="h-11 shrink-0" onClick={() => setPw({ now: '', next: '', again: '' })} data-testid="pw-open">Change</Button></li>
        <li className="flex items-center gap-3 py-3"><span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">Second step at sign-in</span><span className="block text-xs text-slate-500" data-testid="my-2fa-status">{s.enabled ? `On. ${s.backup_codes_left} backup code${s.backup_codes_left === 1 ? '' : 's'} left.` : 'Off. With it on, a code from your phone is asked too, so a stolen password alone opens nothing.'}</span></span>
          {s.enabled ? <Button variant="ghost" className="h-11 shrink-0 text-rose-700 hover:bg-rose-50" onClick={() => setOff({ password: '', code: '' })} data-testid="2fa-disable-btn">Switch off</Button>
            : <Button className="h-11 shrink-0 bg-emerald-600 text-white hover:bg-emerald-700" disabled={busy} onClick={() => act(authAPI.twoFaSetup, null, (d) => setSetup({ ...d, code: '' }))} data-testid="2fa-setup-btn">Switch on</Button>}</li>
      </ul>
      {pw && (
        <FormDialog open onClose={() => setPw(null)} title="Change your password" text="Other phones and computers have to sign in again." save="Change it" busy={busy} onSave={change} testid="pw-dialog">
          <Field label="Current password"><input type="password" autoComplete="current-password" value={pw.now} onChange={(e) => setPw({ ...pw, now: e.target.value })} className={inputCls} data-testid="pw-current" /></Field>
          <Field label="New password" hint="At least 8 characters."><input type="password" autoComplete="new-password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} className={inputCls} data-testid="pw-new" /></Field>
          <Field label="New password again"><input type="password" autoComplete="new-password" value={pw.again} onChange={(e) => setPw({ ...pw, again: e.target.value })} className={inputCls} data-testid="pw-again" /></Field>
        </FormDialog>
      )}
      {setup && (
        <FormDialog open onClose={() => setSetup(null)} title="Switch on the second step" save="Switch on" busy={busy} testid="2fa-setup-panel" onSave={() => act(() => authAPI.twoFaEnable(setup.code), 'The second step is on', () => setSetup(null))}>
          <p className="text-sm text-slate-800">1. Open an authenticator app, such as Google Authenticator, and scan this picture.</p>
          <img src={setup.qr_code} alt="Scan this with your authenticator app" className="mx-auto h-44 w-44" data-testid="2fa-qr" />
          <p className="break-all text-xs text-slate-500">On this phone? Copy this key into the app instead: <code className="font-mono text-slate-800" data-testid="2fa-manual-key">{setup.manual_key}</code></p>
          <div><p className="text-sm text-slate-800">2. Write these backup codes down. Each works once, if you lose the phone. They are not shown again.</p>
            <pre className="mt-2 grid grid-cols-2 gap-x-4 rounded-lg bg-slate-50 p-3 font-mono text-sm text-slate-900" data-testid="2fa-backup-codes">{setup.backup_codes.map((c) => <span key={c}>{c}</span>)}</pre></div>
          <Field label="3. Type the 6 digits the app shows now"><input inputMode="numeric" autoComplete="one-time-code" value={setup.code} onChange={(e) => setSetup({ ...setup, code: e.target.value })} className={inputCls} data-testid="2fa-enable-code" /></Field>
        </FormDialog>
      )}
      {off && (
        <FormDialog open danger onClose={() => setOff(null)} title="Switch off the second step?" save="Switch off" busy={busy} testid="2fa-disable-dialog" onSave={() => act(() => authAPI.twoFaDisable(off.password, off.code), 'The second step is off', () => setOff(null))}>
          <Field label="Your password"><input type="password" autoComplete="current-password" value={off.password} onChange={(e) => setOff({ ...off, password: e.target.value })} className={inputCls} data-testid="2fa-disable-password" /></Field>
          <Field label="Code from the app, or a backup code"><input value={off.code} onChange={(e) => setOff({ ...off, code: e.target.value })} className={inputCls} data-testid="2fa-disable-code" /></Field>
        </FormDialog>
      )}
    </Card>
  );
}

function EveryLogin() {
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => securityAPI.credentials().then((r) => setD(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the logins')); setD({ rows: [], config: {}, summary: {} }); }), []);
  useEffect(() => { load(); }, [load]);
  const act = async (fn, done) => { setBusy(true); try { await fn(); toast.success(done); setOpen(null); load(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  const lost = async (u) => { if (await confirmAction({ title: `Switch off the second step for ${u.name}?`, message: 'Only when they lost both the phone and the backup codes.', confirmLabel: 'Switch off', tone: 'danger' })) act(() => securityAPI.adminDisable2fa(u.id), 'Switched off'); };
  if (!d) return <Loading />;
  const s = d.summary, opts = [...new Set([30, 60, 90, 180, 365, d.config.password_rotation_days])].filter(Boolean).sort((a, b) => a - b);
  return (
    <Card title="Everybody’s logins" sub={`${s.with_2fa || 0} of ${s.users || 0} use the second step. ${s.stale_passwords ? `${s.stale_passwords} old password${s.stale_passwords === 1 ? '' : 's'}.` : 'No old passwords.'}`} testid="credentials-admin-card">
      <div className="mb-2 flex items-center justify-between gap-3 text-sm text-slate-800"><label htmlFor="pw-old-after">A password is old after</label>
        <select id="pw-old-after" value={d.config.password_rotation_days || 90} disabled={busy} onChange={(e) => act(() => securityAPI.updateConfig({ password_rotation_days: Number(e.target.value) }), 'Saved')} className={`${inputCls} w-auto`} data-testid="rotation-days-input">{opts.map((n) => <option key={n} value={n}>{n} days</option>)}</select></div>
      <ul className="-mx-3 divide-y divide-slate-100 border-t border-slate-100 sm:-mx-4">
        {d.rows.map((u) => (
          <li key={u.id}><button type="button" onClick={() => setOpen(u)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`cred-row-${u.id}`}>
            <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{u.name}</span><span className="block truncate text-xs text-slate-500">{u.last_login_at ? `Signed in ${fmtDate(u.last_login_at)}` : 'Never signed in'}</span></span>
            <span className="flex shrink-0 flex-col items-end gap-1">{u.must_reset_password ? <Chip tone="amber">New password asked</Chip> : u.password_stale && <Chip tone="amber" testid={`cred-age-${u.id}`}>Old password</Chip>}{u.totp_enabled && <Chip tone="green" testid={`cred-2fa-${u.id}`}>Second step</Chip>}</span><ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />
          </button></li>
        ))}
      </ul>
      {open && (
        <Sheet open onOpenChange={(o) => !o && setOpen(null)}><SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-md" data-testid="cred-sheet">
          <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="pr-6 font-['Outfit']">{open.name}</SheetTitle><SheetDescription>{open.email}</SheetDescription></SheetHeader>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3"><Facts rows={[['Role', open.role?.replace(/^./, (c) => c.toUpperCase())], ['Password changed', open.password_never_changed ? 'Never' : days(open.password_age_days)], ['Second step', open.totp_enabled ? `On, ${open.backup_codes_left} backup codes left` : 'Off'], ['Last signed in', open.last_login_at ? fmtDate(open.last_login_at) : 'Never']]} /></div>
          <div className="space-y-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
            {!open.must_reset_password && <Button variant="outline" className="h-11 w-full gap-1.5" disabled={busy} onClick={() => act(() => securityAPI.requireReset(open.id), `${open.name} is asked for a new password`)} data-testid="cred-require-reset"><KeyRound className="h-4 w-4" />Ask for a new password</Button>}
            {open.totp_enabled && <Button variant="ghost" className="h-11 w-full gap-1.5 text-rose-700 hover:bg-rose-50" disabled={busy} onClick={() => lost(open)} data-testid="cred-disable-2fa"><ShieldOff className="h-4 w-4" />Lost phone: switch off the second step</Button>}
          </div>
        </SheetContent></Sheet>
      )}
    </Card>
  );
}

export default function CredentialsPage() {
  const { isAdmin, refreshToken } = useAuth();
  return (
    <div className="mx-auto max-w-3xl space-y-4 p-4 sm:p-6" data-testid="credentials-page">
      <PageHeader icon={ShieldCheck} title="My login & security" sub="Your password and the second step at sign-in." />
      <MyLogin onChanged={refreshToken} />
      {isAdmin && <EveryLogin />}
    </div>
  );
}
