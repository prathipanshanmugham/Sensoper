/* Internal teams: our own installation and service crews, who is in them and how their projects go. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronRight, Pencil, Plus, Trash2, Users } from 'lucide-react';
import { toast } from 'sonner';
import { teamsAPI, usersAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Chip, Empty, errText, Field, fmtDate, inputCls, inr, Loading, PageHeader, Tile, Tiles } from '../components/kit/PageBits';
import { FormSheet } from '../components/kit/FormDialog';
import { Choice, Group } from '../components/accounts/bits';
import { StatusChip } from '../components/project/bits';
import { confirmAction } from '../components/kit/confirm';

const blank = () => ({ name: '', description: '', lead_user_id: '', member_user_ids: [], specialities: '', status: 'active' });

function TeamSheet({ id, canManage, isAdmin, onEdit, onClose, onDeleted }) {
  const [t, setT] = useState(null);
  useEffect(() => { teamsAPI.get(id).then((r) => setT(r.data)).catch((e) => { toast.error(errText(e, 'Could not open the team')); onClose(); }); }, [id, onClose]);
  const remove = async () => {
    if (!await confirmAction({ title: `Delete “${t.name}”?`, message: 'Finished projects stay as they are.', confirmLabel: 'Delete', tone: 'danger' })) return;
    try { await teamsAPI.remove(t.id); toast.success('Team deleted'); onDeleted(); } catch (e) { toast.error(errText(e, 'Could not delete the team')); }
  };
  const p = t?.performance || {};
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg" data-testid="team-detail">
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="pr-6 font-['Outfit']">{t?.name || 'Team'}</SheetTitle><SheetDescription>{t?.description || (t?.specialities || []).join(', ') || 'Our own crew'}</SheetDescription></SheetHeader>
        {!t ? <Loading /> : (
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
            <Tiles>
              <Tile label="Running" value={p.projects_active || 0} /><Tile label="Finished" value={p.projects_completed || 0} />
              <Tile label="On time" value={p.on_time_pct == null ? 'Not known' : `${p.on_time_pct}%`} /><Tile label="Days to finish" value={p.avg_days_to_complete ?? 'Not known'} sub={p.avg_days_to_complete != null ? 'on average' : ''} />
            </Tiles>
            <section><p className="mb-1 text-sm font-semibold text-slate-900">People</p>
              {!t.members.length && !t.lead ? <p className="text-sm text-slate-500">Nobody yet.</p> : (
                <ul className="divide-y divide-slate-100">{[...(t.lead ? [t.lead] : []), ...t.members.filter((m) => m.id !== t.lead_user_id)].map((m) => (
                  <li key={m.id} className="flex items-center justify-between gap-3 py-2 text-sm text-slate-800"><span className="truncate">{m.name}</span><span className="flex gap-1.5">{m.id === t.lead_user_id && <Chip tone="green">Leads the team</Chip>}{m.left && <Chip tone="amber">Has left</Chip>}</span></li>))}</ul>)}
            </section>
            <section><p className="mb-1 text-sm font-semibold text-slate-900">Projects</p>
              {!t.projects.length ? <p className="text-sm text-slate-500">None yet. Choose the team on a project’s page.</p> : (
                <ul className="divide-y divide-slate-100">{t.projects.map((x) => (
                  <li key={x.id} data-testid={`team-project-row-${x.id}`}><Link to={`/dashboard/projects/${x.id}`} className="flex items-center gap-3 py-2.5 hover:bg-slate-50"><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{x.customer_name || x.reference_number}</span>
                    <span className="block text-xs text-slate-500">{inr(x.total_cost)}{x.installation_date ? `, installation ${fmtDate(x.installation_date)}` : ''}</span></span><StatusChip status={x.status} /><ChevronRight className="h-4 w-4 shrink-0 text-slate-400" /></Link></li>))}</ul>)}
            </section>
          </div>
        )}
        {t && canManage && (
          <div className="flex items-center gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
            {isAdmin && <Button variant="ghost" className="h-11 gap-1.5 text-rose-700 hover:bg-rose-50" onClick={remove} data-testid="team-delete"><Trash2 className="h-4 w-4" />Delete</Button>}
            <span className="flex-1" /><Button className="h-11 gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => onEdit(t)} data-testid="team-edit"><Pencil className="h-4 w-4" />Edit</Button>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}

export default function TeamsPage() {
  const { isAdmin, isManager } = useAuth();
  const canManage = isAdmin || isManager;
  const [teams, setTeams] = useState(null);
  const [people, setPeople] = useState([]);
  const [form, setForm] = useState(null);
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const close = useCallback(() => setOpen(null), []);
  const load = useCallback(() => teamsAPI.list({ status: 'all' }).then((r) => setTeams(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the teams')); setTeams([]); }), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (canManage) usersAPI.directory().then((r) => setPeople(r.data || [])).catch(() => {}); }, [canManage]);

  const edit = (t) => { setOpen(null); setForm({ id: t.id, name: t.name, description: t.description || '', lead_user_id: t.lead_user_id || '', member_user_ids: t.member_user_ids || [], specialities: (t.specialities || []).join(', '), status: t.status || 'active' }); };
  const save = async () => {
    if (!form.name.trim()) { toast.error('Give the team a name'); return; }
    const { id, ...f } = form;
    const body = { ...f, name: f.name.trim(), lead_user_id: f.lead_user_id || null, specialities: f.specialities.split(',').map((s) => s.trim()).filter(Boolean) };
    setBusy(true);
    try { await (id ? teamsAPI.update(id, body) : teamsAPI.create(body)); toast.success('Team saved'); setForm(null); load(); } catch (e) { toast.error(errText(e, 'Could not save the team')); } finally { setBusy(false); }
  };
  const flip = (id) => setForm((f) => ({ ...f, member_user_ids: f.member_user_ids.includes(id) ? f.member_user_ids.filter((x) => x !== id) : [...f.member_user_ids, id] }));

  if (!teams) return <Loading />;
  const rows = [...teams].sort((a, b) => (a.status === 'inactive') - (b.status === 'inactive') || (b.performance?.projects_active || 0) - (a.performance?.projects_active || 0));
  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4 sm:p-6" data-testid="teams-page">
      <PageHeader icon={Users} title="Internal teams" sub="Our own crews. Put one or more on a project and see how their work goes.">
        {canManage && <Button className="h-11 w-full gap-1.5 bg-emerald-600 text-white hover:bg-emerald-700 sm:w-auto" onClick={() => setForm(blank())} data-testid="team-new-btn"><Plus className="h-4 w-4" />New team</Button>}
      </PageHeader>
      {rows.length === 0 ? <Empty icon={Users} title="No teams yet" text="Make one for each crew that goes out together, such as the rooftop crew or the service crew." /> : (
        <Card className="!p-0"><ul className="divide-y divide-slate-100">
          {rows.map((t) => {
            const p = t.performance || {}, n = new Set([...(t.member_user_ids || []), ...(t.lead_user_id ? [t.lead_user_id] : [])]).size;
            return (
              <li key={t.id}><button type="button" onClick={() => setOpen(t.id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50" data-testid={`team-card-${t.id}`}>
                <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-900">{t.name}</span>
                  <span className="block truncate text-xs text-slate-500">{n} {n === 1 ? 'person' : 'people'}{t.lead ? `, led by ${t.lead.name}` : ''}</span></span>
                <span className="shrink-0 text-right text-xs text-slate-500"><span className="block text-sm font-medium tabular-nums text-slate-900">{p.projects_active || 0} running</span>{p.projects_completed || 0} finished{p.on_time_pct != null ? `, ${p.on_time_pct}% on time` : ''}</span>
                {t.status === 'inactive' && <Chip>Not used</Chip>}<ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />
              </button></li>
            );
          })}
        </ul></Card>
      )}

      {open && <TeamSheet id={open} canManage={canManage} isAdmin={isAdmin} onEdit={edit} onClose={close} onDeleted={() => { setOpen(null); load(); }} />}
      {form && (
        <FormSheet open onClose={() => setForm(null)} title={form.id ? 'Change the team' : 'New team'} busy={busy} onSave={save} testid="team-form">
          <Field label="Name"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className={inputCls} placeholder="Rooftop crew" data-testid="team-name-input" /></Field>
          <Field label="What they do"><input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} className={inputCls} placeholder="Rooftop installations in Erode and Salem" /></Field>
          <Field label="Good at" hint="With a comma between them."><input value={form.specialities} onChange={(e) => setForm({ ...form, specialities: e.target.value })} className={inputCls} placeholder="Structures, wiring" /></Field>
          <Field label="Who leads the team"><select value={form.lead_user_id} onChange={(e) => setForm({ ...form, lead_user_id: e.target.value })} className={inputCls} data-testid="team-lead-select"><option value="">Nobody yet</option>{people.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>
          <Group label={`People in the team (${form.member_user_ids.length})`}>
            <ul className="max-h-72 divide-y divide-slate-100 overflow-y-auto rounded-md border border-slate-200" data-testid="team-roster">{people.map((u) => (
              <li key={u.id}><label className="flex min-h-[44px] cursor-pointer items-center gap-3 px-3 text-sm text-slate-800"><input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={form.member_user_ids.includes(u.id)} onChange={() => flip(u.id)} data-testid={`team-member-check-${u.id}`} /><span className="min-w-0 flex-1 truncate">{u.name}</span><span className="text-xs text-slate-500">{u.designation || ''}</span></label></li>))}</ul>
          </Group>
          {form.id && <Group label="In use"><Choice options={[['active', 'Yes'], ['inactive', 'No, keep it for the records']]} value={form.status} onChange={(v) => setForm({ ...form, status: v })} testid="team-status" /></Group>}
        </FormSheet>
      )}
    </div>
  );
}
