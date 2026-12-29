/* Users: who can sign in, as what, and switching a login off when someone leaves. */
import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Plus, UserRound, Users } from 'lucide-react';
import { toast } from 'sonner';
import { employeeScoresAPI, locationsAPI, usersAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Chip, Empty, Field, Loading, PageHeader, StarInput, box, errText, fmtDate, inputCls, todayISO } from '../components/kit/PageBits';
import { FormDialog, FormSheet } from '../components/kit/FormDialog';
import { confirmAction } from '../components/kit/confirm';
import { Choice, Group } from '../components/accounts/bits';
import { Facts } from '../components/project/bits';

const ROLES = [['staff', 'Staff'], ['manager', 'Manager'], ['admin', 'Admin']];
const CAN = { admin: 'Sees and changes everything, in every branch.', manager: 'Runs projects, stock, sales and approvals. What exactly is set under Permissions.', staff: 'Site visits, daily work and their own things. What exactly is set under Permissions.' };
const BLANK = { name: '', email: '', phone: '', role: 'staff', password: '', branches: [], report: true };
const role = (r) => (ROLES.find(([k]) => k === r) || [r, r])[1];
/** A password to hand over: easy to read out, changed by the person at their first sign-in. */
const makePassword = () => { const w = ['solar', 'panel', 'roof', 'bright', 'green', 'power', 'meter', 'cable'], n = new Uint32Array(3); crypto.getRandomValues(n); return `${w[n[0] % w.length]}-${w[n[1] % w.length]}-${1000 + (n[2] % 9000)}`; };

function UserForm({ open, user, branches, onClose, onDone }) {
  const [f, setF] = useState(BLANK);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setF(user ? { name: user.name || '', email: user.email || '', phone: user.phone || '', role: user.role, password: '', branches: user.location_ids || [], report: user.daily_report_required } : { ...BLANK, password: makePassword() }); }, [open, user]);
  const set = (k) => (e) => { const v = e?.target ? (e.target.type === 'checkbox' ? e.target.checked : e.target.value) : e; setF((x) => ({ ...x, [k]: v, ...(k === 'role' && !user ? { report: v !== 'admin' } : {}) })); };
  const save = async () => {
    if (!f.name.trim() || !f.email.trim()) { toast.error('Enter the name and the email'); return; }
    if (!user && f.password.length < 8) { toast.error('The password needs 8 characters or more'); return; }
    setBusy(true);
    try {
      const body = { name: f.name.trim(), email: f.email.trim(), phone: f.phone.trim(), role: f.role, daily_report_required: f.report, location_ids: f.branches, ...(f.password ? { password: f.password } : {}) };
      const r = await (user ? usersAPI.update(user.id, body) : usersAPI.create(body));
      toast.success(user ? 'Saved' : `${body.name} can sign in now. Pass on the password.`); onDone(r.data.id || user?.id); onClose();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  return (
    <FormSheet open={open} onClose={onClose} title={user ? `Change ${user.name}` : 'New user'} busy={busy} onSave={save} testid="user">
      <Field label="Name *"><input value={f.name} onChange={set('name')} className={inputCls} data-testid="user-name" /></Field>
      <div className="grid gap-3 sm:grid-cols-2"><Field label="Email, for signing in *"><input type="email" autoCapitalize="none" value={f.email} onChange={set('email')} className={inputCls} data-testid="user-email" /></Field><Field label="Phone"><input inputMode="tel" value={f.phone} onChange={set('phone')} className={inputCls} data-testid="user-phone" /></Field></div>
      <Group label="Signs in as" hint={CAN[f.role]}><Choice options={ROLES} value={f.role} onChange={set('role')} testid="user-role" label="Signs in as" /></Group>
      {branches.length > 0 && f.role !== 'admin' && <Group label="Branches" hint={f.branches.length ? 'They see only these, and what every branch shares.' : 'None chosen: they see every branch.'}><div className="flex flex-wrap gap-2">{branches.map((b) => { const on = f.branches.includes(b.id); return <button key={b.id} type="button" aria-pressed={on} onClick={() => setF((x) => ({ ...x, branches: on ? x.branches.filter((i) => i !== b.id) : [...x.branches, b.id] }))} className={`h-10 rounded-md border px-3 text-sm ${on ? 'border-emerald-600 bg-emerald-50 font-medium text-emerald-900' : 'border-slate-300 bg-white text-slate-700'}`}>{b.name}</button>; })}</div></Group>}
      {!user && <Field label="First password *" hint="Write it down for them. They are asked to choose their own."><input value={f.password} onChange={set('password')} autoComplete="off" className={inputCls} data-testid="user-password" /></Field>}
      <label className="flex min-h-[44px] items-center gap-3 text-sm text-slate-900"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={f.report} onChange={set('report')} data-testid="user-daily-report" />Has to send a daily report</label>
    </FormSheet>
  );
}

function NewPassword({ user, onClose, onDone }) {
  const [v, setV] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (user) setV(makePassword()); }, [user]);
  const save = async () => { setBusy(true); try { await usersAPI.update(user.id, { password: v }); toast.success('Saved. Pass it on to them.'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  return <FormDialog open={!!user} onClose={onClose} title="New password" text={user?.name} busy={busy} onSave={save} testid="user-pw"><Field label="Password" hint="8 characters or more. They are asked to choose their own after signing in."><input value={v} onChange={(e) => setV(e.target.value)} autoComplete="off" className={inputCls} data-testid="user-new-password" /></Field></FormDialog>;
}

function Mark({ user, onClose, onDone }) {
  const [f, setF] = useState({ period: todayISO().slice(0, 7), score: 0, notes: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (user) setF({ period: todayISO().slice(0, 7), score: 0, notes: '' }); }, [user]);
  const save = async () => { if (!f.score) { toast.error('Tap the stars'); return; } setBusy(true); try { await employeeScoresAPI.create({ user_id: user.id, period: f.period, score: f.score, notes: f.notes.trim() }); toast.success('Saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  return <FormDialog open={!!user} onClose={onClose} title={`How did ${user?.name || ''} do?`} text="One mark a month. It shows in the staff report." busy={busy} onSave={save} testid="score"><Field label="Month"><input type="month" max={todayISO().slice(0, 7)} value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} className={inputCls} data-testid="score-period-input" /></Field><Group label="Mark"><StarInput label="Mark" value={f.score} onChange={(score) => setF((x) => ({ ...x, score }))} testid="score-stars" /></Group><Field label="Note"><textarea rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} className={box('h-auto py-2')} data-testid="score-notes-input" /></Field></FormDialog>;
}

export default function UserManagement() {
  const { user: me } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [rows, setRows] = useState(null);
  const [branches, setBranches] = useState([]);
  const [scores, setScores] = useState([]);
  const [dlg, setDlg] = useState('');          // new | edit | password | mark
  const [find, setFind] = useState('');
  const load = useCallback(() => usersAPI.getAll().then((r) => setRows(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the users')); setRows((x) => x || []); }), []);
  useEffect(() => { load(); locationsAPI.list().then((r) => setBranches(r.data || [])).catch(() => {}); }, [load]);
  useLiveRefresh(['users', 'hr'], load);
  const openId = sp.get('user') || '', go = (id) => setSp(id ? { user: id } : {}, { replace: true });
  const loadScores = useCallback(() => (openId ? employeeScoresAPI.list({ user_id: openId }).then((r) => setScores(r.data || [])).catch(() => setScores([])) : setScores([])), [openId]);
  useEffect(() => { loadScores(); }, [loadScores]);
  if (!rows) return <Loading />;
  const u = rows.find((x) => x.id === openId), mine = u?.id === me?.id, q = find.trim().toLowerCase(), shown = rows.filter((x) => !q || `${x.name} ${x.email} ${x.phone || ''} ${x.designation || ''}`.toLowerCase().includes(q)), on = shown.filter((x) => x.active), off = shown.filter((x) => !x.active);
  const branch = (ids) => (ids?.length ? ids.map((i) => branches.find((b) => b.id === i)?.name).filter(Boolean).join(', ') : 'Every branch');
  const change = async (body, ok) => { try { await usersAPI.update(u.id, body); toast.success(ok); load(); } catch (e) { toast.error(errText(e, 'Could not save')); } };
  const switchOff = async () => { if (await confirmAction({ title: `Switch off ${u.name}’s login?`, message: 'They are signed out and can’t come back in. Everything they entered stays.', confirmLabel: 'Switch it off', tone: 'danger' })) change({ active: false }, 'Switched off'); };
  const remove = async () => { if (!await confirmAction({ title: `Delete ${u.name}?`, message: 'Only for a login made by mistake.', confirmLabel: 'Delete', tone: 'danger' })) return; try { await usersAPI.delete(u.id); toast.success('Deleted'); go(''); load(); } catch (e) { toast.error(errText(e, 'Could not delete it'), { duration: 8000 }); } };
  const list = (people) => <ul className="divide-y divide-slate-100">{people.map((x) => <li key={x.id}><button type="button" onClick={() => go(x.id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`user-card-${x.id}`}><span className="min-w-0 flex-1"><span className={`block truncate text-sm font-medium ${x.active ? 'text-slate-900' : 'text-slate-500'}`}>{x.name}{x.id === me?.id ? ' (you)' : ''}</span><span className="block truncate text-xs text-slate-500">{[x.designation, x.email].filter(Boolean).join(', ')}</span></span><Chip tone={!x.active ? 'slate' : x.role === 'admin' ? 'violet' : x.role === 'manager' ? 'blue' : 'slate'}>{x.active ? role(x.role) : 'Off'}</Chip></button></li>)}</ul>;
  return (
    <div className="mx-auto max-w-3xl space-y-4 px-4 py-5" data-testid="users-page">
      <PageHeader icon={Users} title="Users"><Button className="h-11 flex-1 bg-emerald-600 text-white hover:bg-emerald-700 sm:flex-none" onClick={() => setDlg('new')} data-testid="add-user-btn"><Plus className="mr-1.5 h-4 w-4" />New user</Button></PageHeader>
      {rows.length > 6 && <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Name, email or phone" aria-label="Find a user" className={inputCls} data-testid="user-search" />}
      {on.length > 0 ? <Card className="!p-0" testid="users-list">{list(on)}</Card> : <Empty icon={UserRound} title="Nobody found" />}
      {off.length > 0 && <Card title="Switched off" className="!px-0 !pb-0 [&>div:first-child]:px-4">{list(off)}</Card>}
      <p className="text-xs text-slate-500">What managers and staff may open is set under <Link to="/dashboard/permissions" className="font-medium text-emerald-700 underline">Permissions</Link>. When someone resigns, enter it under <Link to="/dashboard/hr?tab=exits" className="font-medium text-emerald-700 underline">HR, Exits</Link>: the login then ends with the last day.</p>
      {u && <Sheet open onOpenChange={(o) => !o && go('')}><SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="user-sheet">
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="flex flex-wrap items-center gap-2 pr-6 font-['Outfit']">{u.name}<Chip tone={u.active ? 'green' : 'slate'}>{u.active ? role(u.role) : 'Switched off'}</Chip></SheetTitle><SheetDescription className="text-xs">{u.email}</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {u.access_until && u.active && <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">On notice. The login ends after {fmtDate(u.access_until)}.</p>}
          <Facts rows={[['Phone', u.phone && <a className="text-emerald-700 underline" href={`tel:${u.phone}`}>{u.phone}</a>], ['Work', u.designation], ['Branches', u.role === 'admin' ? 'Every branch' : branch(u.location_ids)], ['Last signed in', u.last_login_at ? fmtDate(u.last_login_at) : 'Never'], ['Two-step sign-in', u.two_step ? 'On' : 'Off'], ['Password', u.must_reset_password && 'Still the one you gave'], ['Daily report', u.daily_report_required ? 'Has to send one' : 'Not needed'], ['Left on', u.left_on && fmtDate(u.left_on)], ['Added on', u.created_at && fmtDate(u.created_at)]]} />
          {scores.length > 0 && <section><p className="text-sm font-semibold text-slate-900">Monthly marks</p><ul className="mt-1 divide-y divide-slate-100 text-sm">{scores.slice(0, 12).map((s) => <li key={s.id} className="flex justify-between gap-3 py-2"><span className="text-slate-700">{fmtDate(`${s.period}-01`, { month: 'long', year: 'numeric' })}{s.notes ? <span className="block text-xs text-slate-500">{s.notes}</span> : null}</span><span className="shrink-0 font-medium">{s.score} of 5</span></li>)}</ul></section>}
          <div className="flex flex-wrap gap-x-5 text-sm font-medium">
            {u.active && <button type="button" className="min-h-[44px] text-emerald-700 underline" onClick={() => setDlg('password')} data-testid="user-password-btn">New password</button>}
            {u.active && !mine && <button type="button" className="min-h-[44px] text-emerald-700 underline" onClick={() => setDlg('mark')} data-testid="user-score-btn">Mark for the month</button>}
            {!mine && (u.active ? <button type="button" className="min-h-[44px] text-rose-700 underline" onClick={switchOff} data-testid="user-off">Switch off the login</button> : <button type="button" className="min-h-[44px] text-emerald-700 underline" onClick={() => change({ active: true }, 'Switched on')} data-testid="user-on">Switch it on again</button>)}
            {!mine && <button type="button" className="min-h-[44px] text-slate-600 underline" onClick={remove} data-testid="user-delete">Made by mistake</button>}
          </div>
        </div>
        <div className="border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"><Button variant="outline" className="h-11 w-full" onClick={() => setDlg('edit')} data-testid="user-edit">Change</Button></div>
      </SheetContent></Sheet>}
      <UserForm open={dlg === 'new' || dlg === 'edit'} user={dlg === 'edit' ? u : null} branches={branches} onClose={() => setDlg('')} onDone={(id) => { load(); if (id) go(id); }} />
      <NewPassword user={dlg === 'password' ? u : null} onClose={() => setDlg('')} onDone={load} />
      <Mark user={dlg === 'mark' ? u : null} onClose={() => setDlg('')} onDone={loadScores} />
    </div>
  );
}
