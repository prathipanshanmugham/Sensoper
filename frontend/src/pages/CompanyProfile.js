/* The company on every paper we print: name, tax numbers, bank account, look, and the GST invoice numbers. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Building2, Loader2, Plus, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { amcAPI, companyAPI, invoicingAPI, locationsAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { gstinProblem } from '../lib/gst';
import { Button } from '../components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet';
import { Card, Chip, Empty, Field, Loading, PageHeader, box, errText, inputCls } from '../components/kit/PageBits';
import { confirmAction } from '../components/kit/confirm';

const BANK = ['account_name', 'account_number', 'ifsc_code', 'bank_name', 'branch', 'upi_id'];
const TEXT = ['company_name', 'tagline', 'logo_url', 'address', 'phone', 'email', 'website', 'gst_number', 'pan_number', 'state', 'location_id', 'authorized_signatory', 'designation', 'founded_year', 'sales_contact_phone', 'warranty_headline'];
const panOf = (gstin) => { const g = String(gstin || '').replace(/\s/g, '').toUpperCase(); return /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(g) ? g.slice(2, 12) : ''; };
const start = (p) => ({ ...Object.fromEntries(TEXT.map((k) => [k, p?.[k] == null ? '' : String(p[k])])), primary_color: p?.primary_color || '#4ADE40', secondary_color: p?.secondary_color || '#2D9BF0', bank: Object.fromEntries(BANK.map((k) => [k, p?.bank_details?.[k] || ''])),
  certifications: (p?.certifications || []).join('\n'), financing: (p?.financing_options || []).map((o) => (o.description ? `${o.title} | ${o.description}` : o.title)).join('\n') });

function CompanyForm({ company, branches, onClose, onDone }) {
  const [f, setF] = useState(start(null));
  const [busy, setBusy] = useState('');
  const file = useRef(null);
  const open = !!company, isNew = open && !company.id;
  useEffect(() => { if (company) setF(start(company)); }, [company]);
  const set = (k) => (e) => { const v = e.target.value; setF((x) => ({ ...x, [k]: v })); };
  const setBank = (k) => (e) => { const v = e.target.value; setF((x) => ({ ...x, bank: { ...x.bank, [k]: v } })); };
  const upload = async (e) => {
    const picked = e.target.files?.[0]; e.target.value = '';
    if (!picked) return;
    setBusy('logo');
    try { const r = await companyAPI.uploadLogo(picked); setF((x) => ({ ...x, logo_url: r.data.logo_url })); } catch (err) { toast.error(errText(err, 'Could not read the picture')); } finally { setBusy(''); }
  };
  const save = async () => {
    const missing = [['company_name', 'the company’s name'], ['address', 'the address'], ['phone', 'the phone number'], ['email', 'the email']].find(([k]) => !f[k].trim());
    if (missing) { toast.error(`Enter ${missing[1]}`); return; }
    const { bank, certifications, financing, founded_year, ...rest } = f;
    const lines = (t) => t.split('\n').map((x) => x.trim()).filter(Boolean);
    const body = { ...Object.fromEntries(Object.entries(rest).map(([k, v]) => [k, v.trim()])), bank_details: bank, founded_year: parseInt(founded_year, 10) || null, certifications: lines(certifications), financing_options: lines(financing).map((l) => { const [title, ...d] = l.split('|'); return { title: title.trim(), description: d.join('|').trim() }; }) };
    setBusy('save');
    try { if (isNew) await companyAPI.create(body); else await companyAPI.update(company.id, body); toast.success('Company saved'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not save the company')); } finally { setBusy(''); }
  };
  const remove = async () => {
    if (!await confirmAction({ title: `Delete ${company.company_name}?`, message: 'Papers already made stay as they are.', confirmLabel: 'Delete', tone: 'danger' })) return;
    try { await companyAPI.delete(company.id); toast.success('Deleted'); onDone(); onClose(); } catch (e) { toast.error(errText(e, 'Could not delete it')); }
  };
  const text = (k, label, more = {}) => <Field label={label} hint={more.hint} className={more.wide ? 'col-span-2' : ''}><input value={f[k]} onChange={set(k)} className={inputCls} data-testid={`company-${k}`} {...more.input} /></Field>;
  const bank = (k, label, more = {}) => <Field label={label} className={more.wide ? 'col-span-2' : ''}><input value={f.bank[k]} onChange={setBank(k)} className={inputCls} data-testid={`company-bank-${k}`} {...more.input} /></Field>;
  const part = (title, hint, body) => <section className="space-y-3 border-t border-slate-100 pt-5 first:border-0 first:pt-0"><div><p className="text-sm font-semibold text-slate-900">{title}</p>{hint && <p className="text-xs text-slate-500">{hint}</p>}</div>{body}</section>;
  const inside = panOf(f.gst_number);
  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-xl" data-testid="company-form">
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="font-['Outfit']">{isNew ? 'New company' : company?.company_name}</SheetTitle><SheetDescription className="sr-only">Company details</SheetDescription></SheetHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {part('Name and contact', '', <div className="grid grid-cols-2 gap-3">{text('company_name', 'Company name *', { wide: true })}{text('tagline', 'Line under the name', { wide: true })}<Field label="Address *" className="col-span-2"><textarea rows={3} value={f.address} onChange={set('address')} className={box('h-auto py-2')} data-testid="company-address" /></Field>{text('phone', 'Phone *', { input: { type: 'tel' } })}{text('email', 'Email *', { input: { type: 'email' } })}{text('website', 'Website')}{text('state', 'State', { hint: 'Decides CGST + SGST or IGST' })}{branches.length > 1 && <Field label="Which branch uses it?" hint="A branch with its own GSTIN bills under its own company." className="col-span-2"><select value={f.location_id} onChange={set('location_id')} className={inputCls} data-testid="company-branch"><option value="">Every branch without its own</option>{branches.map((b) => <option key={b.id} value={b.id}>Only {b.name}</option>)}</select></Field>}</div>)}
          {part('Tax numbers', 'Printed on every GST invoice.', <div className="grid grid-cols-2 gap-3">{text('gst_number', 'GSTIN', { wide: true, input: { placeholder: '33ABCDE1234F1Z5', autoCapitalize: 'characters' } })}{text('pan_number', 'PAN', { wide: true, input: { placeholder: 'ABCDE1234F', autoCapitalize: 'characters' } })}{gstinProblem(f.gst_number) && <p className="col-span-2 -mt-1 text-sm text-amber-900" data-testid="company-gstin-hint">GSTIN: {gstinProblem(f.gst_number)}</p>}{inside && inside !== f.pan_number.trim().toUpperCase() && <p className="col-span-2 -mt-1 text-sm text-amber-900" data-testid="company-pan-hint">The PAN inside this GSTIN is {inside}. <button type="button" className="font-medium underline" onClick={() => setF((x) => ({ ...x, pan_number: inside }))}>Use it</button></p>}</div>)}
          {part('Bank account', 'Where customers pay. Printed on quotations and invoices.', <div className="grid grid-cols-2 gap-3">{bank('account_name', 'Account name', { wide: true })}{bank('account_number', 'Account number', { input: { inputMode: 'numeric' } })}{bank('ifsc_code', 'IFSC', { input: { placeholder: 'SBIN0001234', autoCapitalize: 'characters' } })}{bank('bank_name', 'Bank')}{bank('branch', 'Branch')}{bank('upi_id', 'UPI ID', { wide: true, input: { placeholder: 'name@bank' } })}</div>)}
          {part('Who signs', '', <div className="grid grid-cols-2 gap-3">{text('authorized_signatory', 'Name')}{text('designation', 'Designation')}</div>)}
          {part('Logo and colours', '', <><div className="flex flex-wrap items-center gap-3">{f.logo_url ? <img src={f.logo_url} alt="Logo" className="h-16 max-w-[180px] rounded-lg border border-slate-200 bg-white object-contain p-2" /> : <span className="flex h-16 w-24 items-center justify-center rounded-lg bg-slate-100"><Building2 className="h-6 w-6 text-slate-400" /></span>}<input ref={file} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={upload} data-testid="company-logo-file" /><Button type="button" variant="outline" className="h-10" disabled={busy === 'logo'} onClick={() => file.current?.click()}>{busy === 'logo' ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Upload className="mr-1.5 h-4 w-4" />}{f.logo_url ? 'Change' : 'Add the logo'}</Button>{f.logo_url && <button type="button" onClick={() => setF((x) => ({ ...x, logo_url: '' }))} className="text-sm text-slate-500 underline">Remove</button>}</div>
            <div className="grid grid-cols-2 gap-3">{[['primary_color', 'Main colour'], ['secondary_color', 'Second colour']].map(([k, l]) => <Field key={k} label={l}><input type="color" value={f[k]} onChange={set(k)} className="h-11 w-full cursor-pointer rounded-md border border-slate-300 bg-white p-1" data-testid={`company-${k}`} /></Field>)}</div></>)}
          {part('On solar quotations', 'Leave one empty and it isn’t printed.', <div className="grid grid-cols-2 gap-3">{text('founded_year', 'Started in (year)', { input: { type: 'number', placeholder: '2015' } })}{text('sales_contact_phone', 'Phone for questions', { input: { type: 'tel' } })}{text('warranty_headline', 'Warranty in one line', { wide: true })}<Field label="Certificates and empanelments, one per line" className="col-span-2"><textarea rows={3} value={f.certifications} onChange={set('certifications')} className={box('h-auto py-2')} /></Field><Field label="Ways to pay, one per line" hint="Name | what it means" className="col-span-2"><textarea rows={3} value={f.financing} onChange={set('financing')} placeholder="Bank loan | Up to 80% at 7% interest" className={box('h-auto py-2')} /></Field></div>)}
          {!isNew && company && !company.is_active && <button type="button" onClick={remove} className="text-sm text-slate-500 underline hover:text-rose-700" data-testid="company-delete">Delete this company</button>}
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"><Button variant="outline" className="h-11" onClick={onClose}>Cancel</Button><Button className="h-11 bg-emerald-600 px-5 text-white hover:bg-emerald-700" disabled={!!busy} onClick={save} data-testid="company-save">{busy === 'save' && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}Save</Button></div>
      </SheetContent>
    </Sheet>
  );
}

export default function CompanyProfile() {
  const { isAdmin, can } = useAuth();
  const mayEdit = isAdmin || can('module_company', 'edit');
  const [rows, setRows] = useState(null);
  const [edit, setEdit] = useState(null);
  const [inv, setInv] = useState(null);
  const [amc, setAmc] = useState(null);
  const [branches, setBranches] = useState([]);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => companyAPI.getAll().then((r) => setRows(r.data || [])).catch((e) => { toast.error(errText(e, 'Could not load the companies')); setRows([]); }), []);
  useEffect(() => { load(); if (mayEdit) invoicingAPI.getSettings().then((r) => setInv(r.data)).catch(() => {}); amcAPI.settings().then((r) => setAmc(r.data)).catch(() => {}); locationsAPI.list().then((r) => setBranches(r.data || [])).catch(() => {}); }, [load, mayEdit]);
  const use = async (c) => {
    if (!await confirmAction({ title: `Use ${c.company_name} from now on?`, message: 'New quotations, bills and invoices go out under this name, GSTIN and bank account.', confirmLabel: 'Use it' })) return;
    try { await companyAPI.update(c.id, { is_active: true }); toast.success(`Papers now go out as ${c.company_name}`); load(); } catch (e) { toast.error(errText(e, 'Could not change it')); }
  };
  const saveInv = async () => { setBusy(true); try { const r = await invoicingAPI.updateSettings({ prefix: inv.prefix, next_number: parseInt(inv.next_number, 10) || 0 }); setInv(r.data); toast.success('Saved'); } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); } };
  if (!rows) return <Loading />;
  return (
    <div className="mx-auto max-w-4xl space-y-4 px-4 py-5" data-testid="company-page">
      <PageHeader icon={Building2} title="Company profile">{can('module_company', 'create') && <Button variant="outline" className="h-11" onClick={() => setEdit({})} data-testid="add-profile-btn"><Plus className="mr-1.5 h-4 w-4" />Another company</Button>}</PageHeader>
      {rows.length === 0 && <Empty icon={Building2} title="No company yet" text="Its name, GSTIN and bank account go on every quotation and invoice.">{can('module_company', 'create') && <Button className="h-11 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => setEdit({})}>Enter the company</Button>}</Empty>}
      {rows.map((c) => { const pan = panOf(c.gst_number), wrong = pan && c.pan_number && pan !== c.pan_number.trim().toUpperCase(); return (
        <Card key={c.id} testid={`profile-card-${c.id}`}><div className="flex flex-col gap-4 sm:flex-row sm:items-start">
          {c.logo_url ? <img src={c.logo_url} alt="" className="h-16 max-w-[160px] self-start object-contain" /> : <span className="flex h-16 w-20 shrink-0 items-center justify-center rounded-lg bg-slate-100"><Building2 className="h-6 w-6 text-slate-400" /></span>}
          <div className="min-w-0 flex-1 text-sm"><p className="flex flex-wrap items-center gap-2 font-semibold text-slate-900">{c.company_name}{c.is_active && <Chip tone="green">On our papers</Chip>}{c.location_id && branches.length > 1 && <Chip>{branches.find((b) => b.id === c.location_id)?.name || 'One branch'}</Chip>}{amc?.brand_company_id === c.id && <Chip tone="blue">Maintenance papers</Chip>}</p><p className="mt-1 whitespace-pre-line text-slate-600">{c.address}</p><p className="text-slate-600">{[c.phone, c.email].filter(Boolean).join(', ')}</p><p className="mt-1 text-slate-600">{[c.gst_number ? `GSTIN ${c.gst_number}` : 'No GSTIN', c.pan_number ? `PAN ${c.pan_number}` : null].filter(Boolean).join(', ')}</p><p className="text-slate-600">{c.bank_details?.account_number ? `${c.bank_details.bank_name || 'Bank'} account ending ${String(c.bank_details.account_number).slice(-4)}` : 'No bank account'}</p>
            {wrong && <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-amber-950" data-testid="company-pan-wrong">The PAN doesn’t match the GSTIN, which has {pan} in it. It is printed on every invoice.</p>}</div>
          {mayEdit && <div className="flex gap-2 sm:flex-col"><Button variant="outline" className="h-10" onClick={() => setEdit(c)} data-testid={`edit-profile-${c.id}`}>Edit</Button>{!c.is_active && <Button variant="outline" className="h-10" onClick={() => use(c)} data-testid={`toggle-active-${c.id}`}>Use this one</Button>}</div>}</div></Card>); })}
      {inv && <Card title="GST invoice numbers" sub="For the tax invoice of a solar project. Direct sales have their own numbers." testid="invoice-settings-card"><div className="flex flex-wrap items-end gap-3"><Field label="Starts with"><input value={inv.prefix} onChange={(e) => setInv((x) => ({ ...x, prefix: e.target.value }))} disabled={!isAdmin} className={box('w-36')} data-testid="invoice-prefix-input" /></Field><Field label="Next number"><input type="number" min="1" value={inv.next_number} onChange={(e) => setInv((x) => ({ ...x, next_number: e.target.value }))} disabled={!isAdmin} className={box('w-32')} data-testid="invoice-next-number-input" /></Field>{isAdmin && <Button variant="outline" className="h-11" disabled={busy} onClick={saveInv} data-testid="save-invoice-settings-btn">Save</Button>}<p className="pb-3 text-sm text-slate-600">Next: {inv.prefix}-{String(inv.next_number || 1).padStart(4, '0')}</p></div></Card>}
      <CompanyForm company={edit} branches={branches} onClose={() => setEdit(null)} onDone={load} />
    </div>
  );
}
