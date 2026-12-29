/* Papers of a project: the two quotations, the share text, and our own cost sheets. */
import { ChevronDown, Download, Eye, FileSpreadsheet, FileText, Lock, Package, Share2 } from 'lucide-react';
import { toast } from 'sonner';
import { catalogueAPI, companyAPI, inventoryAPI, projectsAPI } from '../../utils/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button } from '../ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '../ui/dropdown-menu';
import { generateDetailedQuotationPDF } from '../../utils/detailedQuotationPDF';
import { generateKitQuotationPDF } from '../../utils/kitQuotationPDF';
import { generateKitExplainerPDF } from '../../utils/kitExplainerPDF';
import { priceParts } from '../../utils/priceParts';
import { money } from '../accounts/bits';
import { openWhatsApp } from '../../lib/whatsapp';

const API = process.env.REACT_APP_BACKEND_URL;
const CATEGORY = { solar_panels: 'Solar panels', inverters: 'Inverters', batteries: 'Batteries', mounting_structures: 'Mounting structures', cables_accessories: 'Cables & accessories' };
const quiet = (p, d) => p.then((r) => r.data).catch(() => d);

export default function DocumentsMenu({ project, received, companyProfile, terms, onExplain }) {
  const { user, can, isAdmin, isManager } = useAuth();
  const full = { ...project, received };
  const run = (name, fn) => async () => { const t = toast.loading(`Making the ${name}…`); try { await fn(); toast.dismiss(t); } catch (e) { console.error(e); toast.error(`Could not make the ${name}. Try again.`, { id: t }); } };
  const detailed = (layout) => run('quotation', async () => {
    const [refSummary, stats, items] = await Promise.all([project.reference_project_id ? quiet(projectsAPI.getReferenceSummary(project.reference_project_id), null) : null, quiet(companyAPI.salesStats(), null), quiet(inventoryAPI.getItems({}), [])]);
    await generateDetailedQuotationPDF({ project: full, companyProfile, terms, refSummary, stats, categoryLabels: CATEGORY, apiUrl: API, inventoryNames: Object.fromEntries(items.map((i) => [i.id, i.name])), layout });
  });
  const kit = run('kit quotation', async () => {
    const [cfg, groups, stats, items] = await Promise.all([catalogueAPI.getConfig(), catalogueAPI.addonGroups(), quiet(companyAPI.salesStats(), null), quiet(inventoryAPI.getItems({}), [])]);
    await generateKitQuotationPDF(full, companyProfile, cfg.data, groups.data, terms, { stats, apiUrl: API, inventoryNames: Object.fromEntries(items.map((i) => [i.id, i.name])) });
  });
  const explain = run('kit explainer', async () => {
    const [cfg, groups] = await Promise.all([catalogueAPI.getConfig(), catalogueAPI.addonGroups()]);
    await generateKitExplainerPDF(full, companyProfile, cfg.data, groups.data, { apiUrl: API, preparedBy: user?.name });
  });
  const excel = run('cost sheet', async () => { const { saveProjectExcel } = await import('../../utils/projectExcel'); saveProjectExcel(project, companyProfile); });
  const share = () => {
    const p = priceParts(project), phone = String(project.customer?.phone || '').replace(/\D/g, '').slice(-10);
    const lines = [`*Solar quotation ${project.reference_number || ''}*`, project.customer?.name, [project.cost_estimation?.system_size_kw && `${project.cost_estimation.system_size_kw} kW`, project.solar_system?.system_type].filter(Boolean).join(' '), `Price: ${money(p.payUs)} with GST`,
      p.subsidy > 0 && (p.subsidyToUs ? `The government pays the other ${money(p.subsidy)}` : `Subsidy of ${money(p.subsidy)} comes to your bank account, so it costs you ${money(p.net)} in the end`), '', companyProfile?.company_name || 'Sensoper Controls & Renewables'].filter((x) => x !== false && x != null && x !== '');
    openWhatsApp(`https://wa.me/${phone.length === 10 ? `91${phone}` : ''}?text=${encodeURIComponent(lines.join('\n'))}`);
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild><Button variant="outline" className="h-10 px-3 sm:px-4" data-testid="documents-menu-btn"><Download className="mr-1.5 h-4 w-4" />Documents<ChevronDown className="ml-1 h-4 w-4 opacity-60" /></Button></DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        <DropdownMenuLabel className="text-xs font-medium text-slate-500">For the customer</DropdownMenuLabel>
        <DropdownMenuItem onSelect={detailed('list')} data-testid="download-pdf-btn"><FileText className="mr-2 h-4 w-4" />Quotation, every item</DropdownMenuItem>
        <DropdownMenuItem onSelect={detailed('combined')} data-testid="download-pdf-combined-btn"><FileText className="mr-2 h-4 w-4" />Quotation, grouped</DropdownMenuItem>
        <DropdownMenuItem onSelect={kit} data-testid="download-kit-pdf-btn"><Package className="mr-2 h-4 w-4" />Kit quotation, one price</DropdownMenuItem>
        {['approved', 'completed'].includes(project.status) && <DropdownMenuItem onSelect={share} data-testid="share-whatsapp-btn"><Share2 className="mr-2 h-4 w-4" />Send the price on WhatsApp</DropdownMenuItem>}
        <DropdownMenuSeparator />
        <DropdownMenuLabel className="text-xs font-medium text-slate-500">Only for us</DropdownMenuLabel>
        {can('module_projects', 'export') && <DropdownMenuItem onSelect={excel} data-testid="download-excel-btn"><FileSpreadsheet className="mr-2 h-4 w-4" />Cost sheet (Excel)</DropdownMenuItem>}
        <DropdownMenuItem onSelect={onExplain} data-testid="explain-kit-price-btn"><Eye className="mr-2 h-4 w-4" />How the kit price is made</DropdownMenuItem>
        {(isAdmin || isManager) && can('module_projects', 'export') && <DropdownMenuItem onSelect={explain} data-testid="download-kit-explainer-btn"><Lock className="mr-2 h-4 w-4" />Kit price with cost and margin</DropdownMenuItem>}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
