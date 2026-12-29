/* One project. The top answers what people come for: who, where it stands, the price, what is paid and the next step. The rest is
 * in tabs: Overview, Site & system, Work, Photos & papers. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Copy, ExternalLink, Loader2, MessageCircle, MoreVertical, NotebookPen, Pencil, Phone, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { companyAPI, projectsAPI, termsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { savedHereRecently, useLiveRefresh } from '../lib/liveSync';
import { Button } from '../components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../components/ui/dropdown-menu';
import { Card, PillTabs, errText, fmtDate } from '../components/kit/PageBits';
import { askReason, confirmAction } from '../components/kit/confirm';
import { StatusChip } from '../components/project/bits';
import NextStep from '../components/project/NextStep';
import PriceCard from '../components/project/PriceCard';
import PaymentsCard, { usePayments } from '../components/project/PaymentsCard';
import InvoiceCard from '../components/project/InvoiceCard';
import CompleteDialog from '../components/project/CompleteDialog';
import DocumentsMenu from '../components/project/DocumentsMenu';
import NotesCard from '../components/project/NotesCard';
import HandoverCard from '../components/project/HandoverCard';
import SiteTab, { SYSTEM } from '../components/project/SiteTab';
import ProjectProfitCard from '../components/ProjectProfitCard';
import ActualCostCard from '../components/project/ActualCostCard';
import MaterialUseCard from '../components/project/MaterialUseCard';
import SerialsCard from '../components/serials/SerialsCard';
import PaperworkCard from '../components/project/PaperworkCard';
import MaterialCheckCard, { SentCard } from '../components/project/MaterialCard';
import ProjectPartnerCard from '../components/ProjectPartnerCard';
import ProjectTeamsCard from '../components/ProjectTeamsCard';
import ProjectTermsCard from '../components/ProjectTermsCard';
import AdhocLinesCard from '../components/AdhocLinesCard';
import CustomerDashboardCard from '../components/CustomerDashboardCard';
import SitePhotoChecklist from '../components/SitePhotoChecklist';
import KitPriceExplainerModal from '../components/KitPriceExplainerModal';
import AmcInterest from '../components/project/AmcInterest';

const TABS = [['overview', 'Overview'], ['site', 'Site & system'], ['work', 'Work'], ['papers', 'Photos & papers']];
const quiet = (p, d = null) => p.then((r) => r.data).catch(() => d);

export default function ProjectDetails() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [sp, setSp] = useSearchParams();
  const { user, isAdmin, isManager, can } = useAuth();
  const [project, setProject] = useState(null);
  const [papers, setPapers] = useState({});            // company, quotation terms, invoice terms
  const [stale, setStale] = useState(false);
  const [completing, setCompleting] = useState(false);
  const [explain, setExplain] = useState(false);
  const [m, reloadMoney] = usePayments(id);
  const boss = isAdmin || isManager;

  const load = useCallback(async () => {
    try { const r = await projectsAPI.getOne(id); setProject({ ...r.data, id }); setStale(false); return r.data; }
    catch (e) { toast.error(errText(e, 'That project was not found')); navigate('/dashboard/projects'); return null; }
  }, [id, navigate]);
  useEffect(() => { setProject(null); load(); }, [load]);
  const { terms_id: tid, invoice_terms_id: itid, location_id: branch } = project || {};
  const loaded = !!project;
  useEffect(() => {        // the project's own terms, else the active ones; an invoice prints only terms written for invoices
    if (!loaded) return;
    (async () => {
      const terms = (tid && await quiet(termsAPI.getById(tid))) || await quiet(termsAPI.getActive('en', 'quotation'));
      const [company, invoice] = await Promise.all([quiet(companyAPI.getActive(branch)), (itid ? quiet(termsAPI.getById(itid)) : Promise.resolve(null)).then((x) => x || quiet(termsAPI.getActive(terms?.language || 'en', 'invoice')))]);
      setPapers({ company, terms, invoice });
    })();
  }, [loaded, tid, itid, branch]);
  // our own saves reload quietly; someone else's change shows a line, so nothing being typed here is lost
  const now = useRef(null); now.current = project;
  useLiveRefresh(['projects', 'approvals', 'site-diaries'], async () => {
    if (!now.current) return;
    const d = await quiet(projectsAPI.getOne(id));
    if (!d || ((d.updated_at || '') === (now.current.updated_at || '') && d.status === now.current.status)) return;
    if (savedHereRecently()) load(); else setStale(true);
  });

  if (!project) return <div className="flex justify-center py-24"><Loader2 className="h-7 w-7 animate-spin text-emerald-600" /></div>;
  const p = project, won = ['approved', 'completed'].includes(p.status), mine = p.created_by === user?.id;
  const tab = TABS.some(([k]) => k === sp.get('tab')) ? sp.get('tab') : 'overview';
  const goto = (k) => { const n = new URLSearchParams(sp); if (k === 'overview') n.delete('tab'); else n.set('tab', k); setSp(n, { replace: true }); };
  const mayEdit = p.status !== 'completed' && (boss || (mine && ['draft', 'rejected'].includes(p.status)));
  const phone = String(p.customer?.phone || '').replace(/\D/g, '').slice(-10);
  const run = async (fn, ok, after = load) => { try { const r = await fn(); toast.success(ok || r?.data?.message); after(); } catch (e) { toast.error(errText(e, 'That didn’t work')); } };
  const rename = async () => { const v = await askReason({ title: 'Change the project number', label: 'New number', placeholder: p.reference_number, confirmLabel: 'Save', tone: 'default' }); if (v) run(() => projectsAPI.updateReference(id, v), 'Project number saved'); };
  const askDelete = async () => { const reason = await askReason({ title: 'Ask to delete this project?', message: 'An admin decides.', confirmLabel: 'Send the request' }); if (reason) run(() => projectsAPI.requestDeletion(id, reason), 'Request sent'); };
  const remove = async () => { if (await confirmAction({ title: `Delete ${p.customer?.name}’s project?`, message: `${p.reference_number} leaves every list and report. This can’t be undone.`, confirmLabel: 'Delete', tone: 'danger' })) run(() => projectsAPI.forceDelete(id), 'Deleted', () => navigate('/dashboard/projects')); };
  const st = p.custom_fields?.proposed_solution?.system_type || p.solar_system?.system_type, kw = p.cost_estimation?.system_size_kw;
  const changed = () => { load(); reloadMoney(); };
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="project-page">
      <Link to="/dashboard/projects" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800" data-testid="back-btn"><ArrowLeft className="h-4 w-4" />Projects</Link>
      {stale && <div className="flex flex-wrap items-center gap-3 rounded-lg border border-sky-200 bg-sky-50 px-4 py-2.5 text-sm text-sky-950" role="status" data-testid="project-stale-banner"><span className="flex-1">Someone else just changed this project.</span><Button size="sm" variant="outline" className="h-8" onClick={load} data-testid="project-stale-reload">Show the latest</Button></div>}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="flex flex-wrap items-center gap-x-3 gap-y-1 font-['Outfit'] text-2xl font-semibold tracking-tight text-slate-900"><span className="break-words">{p.customer?.name}</span><StatusChip status={p.status} /></h1>
          <p className="mt-1 text-sm text-slate-500">{[p.reference_number, kw ? `${kw} kW ${SYSTEM[st]?.toLowerCase() || ''}`.trim() : SYSTEM[st], p.location?.district || p.location?.address, `${fmtDate(p.project_date || p.created_at)}${p.created_by_name ? ` by ${p.created_by_name}` : ''}`].filter(Boolean).join(', ')}</p>
        </div>
        <div className="flex flex-wrap gap-2" data-testid="project-actions">
          {phone.length === 10 && <><Button asChild variant="outline" size="icon" className="h-10 w-10"><a href={`tel:+91${phone}`} aria-label="Call the customer"><Phone className="h-4 w-4" /></a></Button><Button asChild variant="outline" size="icon" className="h-10 w-10"><a href={`https://wa.me/91${phone}`} target="_blank" rel="noreferrer" aria-label="WhatsApp the customer"><MessageCircle className="h-4 w-4" /></a></Button></>}
          {mayEdit && <Button asChild variant="outline" className="h-10"><Link to={`/dashboard/projects/${id}/edit`} aria-label="Edit" className="!px-3 sm:!px-4" data-testid="edit-project-btn"><Pencil className="h-4 w-4 sm:mr-1.5" /><span className="hidden sm:inline">Edit</span></Link></Button>}
          <DocumentsMenu project={p} received={m?.customer_paid} companyProfile={papers.company} terms={papers.terms} onExplain={() => setExplain(true)} />
          {(can('can_approve_quotation') || can('can_delete_project') || (mine && p.status === 'draft')) && <DropdownMenu>
            <DropdownMenuTrigger asChild><Button variant="outline" size="icon" className="h-10 w-10" aria-label="More" data-testid="project-more"><MoreVertical className="h-4 w-4" /></Button></DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {can('can_approve_quotation') && <DropdownMenuItem onSelect={rename} data-testid="edit-ref-btn"><Pencil className="mr-2 h-4 w-4" />Change the project number</DropdownMenuItem>}
              {can('can_delete_project') ? <DropdownMenuItem onSelect={remove} className="text-rose-700" data-testid="force-delete-btn"><Trash2 className="mr-2 h-4 w-4" />Delete the project</DropdownMenuItem>
                : mine && p.status === 'draft' && !p.deletion_request && <DropdownMenuItem onSelect={askDelete} className="text-rose-700" data-testid="request-deletion-btn"><Trash2 className="mr-2 h-4 w-4" />Ask to delete it</DropdownMenuItem>}
            </DropdownMenuContent>
          </DropdownMenu>}
        </div>
      </div>
      {p.deletion_request && <div className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-950" data-testid="deletion-banner"><span className="flex-1">{p.deletion_request.requested_by_name || 'Someone'} asked to delete this project: {p.deletion_request.reason}</span>{boss && <Button asChild size="sm" variant="outline" className="h-8"><Link to="/dashboard/approvals">Decide</Link></Button>}</div>}
      <PillTabs tabs={TABS} value={tab} onChange={goto} label="Project" testid="project-tab" />

      {tab === 'overview' && <div className="grid items-start gap-4 lg:grid-cols-5">
        <div className="space-y-4 lg:col-span-3">
          <NextStep project={p} onChanged={changed} onComplete={() => setCompleting(true)} />
          <PaymentsCard project={p} m={m} reload={reloadMoney} onChanged={load} />
          <NotesCard project={p} onChanged={load} />
        </div>
        <div className="space-y-4 lg:col-span-2">
          <PriceCard project={p} onSaved={load} />
          {boss && (p.price - (p.net_cost ?? p.price)) > 0 && p.status !== 'rejected' && <p className="px-1 text-xs text-slate-500">Subsidy goes to <select value={p.subsidy_paid_to || 'customer'} onChange={(e) => run(() => projectsAPI.update(id, { subsidy_paid_to: e.target.value }), 'Saved', changed)} aria-label="Who gets the subsidy" className="rounded border border-slate-300 bg-white px-1.5 py-1 text-xs" data-testid="subsidy-to"><option value="customer">the customer (PM Surya Ghar)</option><option value="company">us (some pump schemes)</option></select></p>}
          {won && can('can_make_invoice') && <InvoiceCard project={p} companyProfile={papers.company} terms={papers.invoice} onChanged={changed} />}
          {won && <ActualCostCard project={p} />}
          <ProjectProfitCard project={p} won={won} />
        </div>
      </div>}

      {tab === 'site' && <SiteTab project={p} mayPin={boss || mine} mayMove={boss} onSaved={load} />}

      {tab === 'work' && <div className="space-y-4">
        {p.status !== 'draft' && p.status !== 'rejected' && <Button asChild variant="outline" className="h-10"><Link to={`/dashboard/site-diary?project=${id}`} data-testid="open-site-diary-btn"><NotebookPen className="mr-1.5 h-4 w-4" />Open the site diary</Link></Button>}
        <HandoverCard project={p} />
        {won && <SentCard projectId={id} done={p.status === 'completed'} />}
        {won && <MaterialUseCard projectId={id} />}
        {won && <SerialsCard place="project" id={id} project={p} />}
        {won && <PaperworkCard projectId={id} />}
        <ProjectTeamsCard projectId={id} canManage={boss} />
        {boss && <ProjectPartnerCard projectId={id} canManage={boss} />}
        {p.status === 'completed' && <MaterialCheckCard projectId={id} />}
        {p.status === 'completed' && <AmcInterest projectId={id} interest={p.amc_interest} onChanged={load} />}
        <AdhocLinesCard projectId={id} canManage={boss} onChanged={load} />
      </div>}

      {tab === 'papers' && <div className="space-y-4">
        <div data-testid="project-site-photos"><SitePhotoChecklist projectId={id} customerName={p.customer?.name} canEdit={boss || mine} compact /></div>
        {p.drive_folder_link && <Card title="Google Drive folder" sub={p.drive_folder_name}><div className="flex flex-wrap gap-2"><Button asChild variant="outline" className="h-10"><a href={p.drive_folder_link} target="_blank" rel="noreferrer" data-testid="open-drive-folder-btn"><ExternalLink className="mr-1.5 h-4 w-4" />Open the folder</a></Button><Button variant="ghost" className="h-10" onClick={() => navigator.clipboard.writeText(p.drive_folder_link).then(() => toast.success('Link copied')).catch(() => toast.error('Could not copy the link'))}><Copy className="mr-1.5 h-4 w-4" />Copy the link</Button></div></Card>}
        <CustomerDashboardCard project={p} />
        {boss && <ProjectTermsCard projectId={id} project={p} canManage={boss} onSaved={load} />}
      </div>}

      <CompleteDialog project={p} open={completing} onClose={() => setCompleting(false)} onDone={changed} />
      <KitPriceExplainerModal project={p} open={explain} onClose={() => setExplain(false)} />
    </div>
  );
}
