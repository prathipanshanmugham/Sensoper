import { useState, useEffect, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { purchaseOrdersAPI, inventoryAPI, inboundApprovalsAPI, locationsAPI, procurementAPI } from '../utils/api';
import PurchaseRequests from '../components/procurement/PurchaseRequests';
import VendorPicker, { useVendorChoices } from '../components/procurement/VendorPicker';
import { PillTabs, errText } from '../components/kit/PageBits';
import { StorageLocationPicker } from '../components/StorageLocationPicker';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '../components/ui/button';
import { Input } from '../components/ui/input';
import { Label } from '../components/ui/label';
import { Card, CardContent, CardHeader, CardTitle } from '../components/ui/card';
import { Badge } from '../components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../components/ui/select';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter, DialogDescription } from '../components/ui/dialog';
import { Loader2, Plus, Truck, CheckCircle2, ClipboardCheck, Package, X, Save, Trash2, Pencil, Undo2, AlertTriangle } from 'lucide-react';
import { toast } from 'sonner';
import HardDeleteButton from '../components/HardDeleteButton';
import Can from '../components/Can';
import { useLiveRefresh } from '../lib/liveSync';

import { confirmAction } from '../components/kit/confirm';
const STATUS_COLORS = { pending: 'bg-amber-100 text-amber-700', approved: 'bg-blue-100 text-blue-700', arrived: 'bg-violet-100 text-violet-700', qc_done: 'bg-teal-100 text-teal-700', completed: 'bg-emerald-100 text-emerald-700' };
const BLANK_PO = { vendor_id: '', supplier_name: '', supplier_contact: '', items: [{ name: '', qty: '', unit_price: '', inventory_item_id: '', sku_code: '' }], expected_delivery: '', notes: '', location_id: '', po_number: '', skip_reason: '' };
const STATUS_LABELS = { pending: 'Pending Approval', approved: 'Approved', arrived: 'Material Arrived', qc_done: 'QC Passed', completed: 'Completed', rejected: 'Rejected' };

export default function PurchaseInboundPage() {
  const { user, isAdmin, isManager, can } = useAuth();
  const [orders, setOrders] = useState([]);
  const [inventoryItems, setInventoryItems] = useState([]);
  const [pendingApprovals, setPendingApprovals] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [activeAction, setActiveAction] = useState(null); // {poId, type}
  const [saving, setSaving] = useState(false);
  const [filter, setFilter] = useState('all');
  const [form, setForm] = useState(BLANK_PO);
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') || 'requests';
  const setTab = (t) => setParams((p) => { const n = new URLSearchParams(p); n.set('tab', t); return n; }, { replace: true });
  const prId = params.get('pr');
  const setPrId = (id) => setParams((p) => { const n = new URLSearchParams(p); if (id) n.set('pr', id); else n.delete('pr'); return n; }, { replace: true });
  const [rules, setRules] = useState(null);
  useEffect(() => { procurementAPI.settings().then(r => setRules(r.data)).catch(() => setRules({ require_quotes: false })); }, []);
  const directNeedsReason = !!rules?.require_quotes;
  const canDirect = !rules?.require_quotes || isAdmin;
  const [vendors, , setVendors] = useVendorChoices(showCreate);
  const [nextPo, setNextPo] = useState('');
  const [poError, setPoError] = useState('');
  const [itemsError, setItemsError] = useState('');
  useEffect(() => {
    if (!showCreate) return;
    purchaseOrdersAPI.nextNumber(form.location_id || undefined).then(r => setNextPo(r.data.po_number)).catch(() => setNextPo(''));
  }, [showCreate, form.location_id]);
  const [locations, setLocations] = useState([]);
  const [actionForm, setActionForm] = useState({});
  const [editInbound, setEditInbound] = useState(null); // { po, lines }
  const [reverseTarget, setReverseTarget] = useState(null); // po
  const [actionError, setActionError] = useState('');

  const fetch = useCallback(async () => {
    try { const res = await purchaseOrdersAPI.list({ status: filter !== 'all' ? filter : undefined }); setOrders(res.data); }
    catch (err) { console.error(err); } finally { setLoading(false); }
  }, [filter]);
  useEffect(() => { fetch(); }, [fetch]);
  useEffect(() => { inventoryAPI.getItems().then(r => setInventoryItems(r.data || [])).catch(() => {}); }, []);
  useEffect(() => { locationsAPI.list().then(r => setLocations(r.data || [])).catch(() => {}); }, []);
  const fetchApprovals = useCallback(async () => {
    if (user?.role !== 'admin') return;
    try { const r = await inboundApprovalsAPI.list('pending'); setPendingApprovals(r.data || []); } catch { /* noop */ }
  }, [user]);
  useEffect(() => { fetchApprovals(); }, [fetchApprovals]);
  useLiveRefresh(['purchases', 'action-requests', 'inventory'], () => { fetch(); fetchApprovals(); });

  const handleApproveReversal = async (id) => {
    setSaving(true);
    try { await inboundApprovalsAPI.approve(id); await fetchApprovals(); await fetch(); }
    catch (err) { setActionError(errText(err, 'Could not approve')); } finally { setSaving(false); }
  };
  const handleRejectReversal = async (id) => {
    setSaving(true);
    try { await inboundApprovalsAPI.reject(id); await fetchApprovals(); }
    catch (err) { setActionError(errText(err, 'Could not reject')); } finally { setSaving(false); }
  };

  const addItem = () => setForm(p => ({...p, items: [...p.items, { name: '', qty: '', unit_price: '', inventory_item_id: '', sku_code: '' }]}));
  const removeItem = (i) => setForm(p => ({...p, items: p.items.filter((_, idx) => idx !== i)}));
  const updateItem = (i, k, v) => { setItemsError(''); setForm(p => { const items = [...p.items]; items[i] = {...items[i], [k]: v}; return {...p, items}; }); };
  const pickInventoryItem = (i, invId) => setForm(p => {
    const items = [...p.items];
    const inv = inventoryItems.find(it => it.id === invId);
    items[i] = { ...items[i], inventory_item_id: invId, name: inv?.name || items[i].name, sku_code: inv?.sku_code || '', unit_price: items[i].unit_price || inv?.unit_price || '' };
    return { ...p, items };
  });
  const handleDeletePo = async (po) => {
    if (!await confirmAction(`Delete PO for ${po.supplier_name}? This cannot be undone.`)) return;
    try { await purchaseOrdersAPI.remove(po.id); await fetch(); }
    catch (err) { toast.error(errText(err, 'Could not delete this PO')); }
  };


  const handleCreate = async () => {
    if (!form.vendor_id) { toast.error('Choose the vendor'); return; }
    // Only lines with an item name are sent; each needs a quantity above 0 (the server refuses 0 / empty quantities)
    const named = form.items.filter(i => String(i.name || '').trim());
    const fail = (m) => { setItemsError(m); toast.error(m); };
    if (!named.length) { fail('Add at least one item with its quantity'); return; }
    const noQty = named.find(i => !(parseFloat(i.qty) > 0));
    if (noQty) { fail(`Enter a quantity of more than 0 for ${noQty.name.trim()}`); return; }
    const badPrice = named.find(i => String(i.unit_price ?? '').trim() !== '' && !(parseFloat(i.unit_price) >= 0));
    if (badPrice) { fail(`The price for ${badPrice.name.trim()} can't be negative`); return; }
    setSaving(true); setPoError(''); setItemsError('');
    try {
      const items = named.map(i => ({name: i.name.trim(), qty: parseFloat(i.qty), unit_price: parseFloat(i.unit_price) || 0, inventory_item_id: i.inventory_item_id || null, sku_code: i.sku_code || null}));
      const r = await purchaseOrdersAPI.create({...form, po_number: form.po_number.trim() || null, skip_reason: form.skip_reason.trim() || null, items});
      toast.success(`PO ${r.data.po_number} created`);
      setShowCreate(false); setForm(BLANK_PO); await fetch();
    } catch (err) {
      const msg = errText(err, 'Could not create PO');
      if (err.response?.status === 409) setPoError(typeof msg === 'string' ? msg : 'PO number already used for this supplier');
      else setItemsError(msg);   // e.g. the server refusing a line — keep the reason next to the items, not only in a toast
      toast.error(typeof msg === 'string' ? msg : 'Could not create PO');
    } finally { setSaving(false); }
  };

  // Approve straight from the PO row. (It used to set the action and call handleAction in the same click, so
  // handleAction still saw the previous action — nothing happened, or an open Arrival/QC form for another PO was submitted.)
  const approvePo = async (po) => {
    setSaving(true); setActionError('');
    try { await purchaseOrdersAPI.approve(po.id); toast.success(`${po.po_number || 'PO'} approved`); setActiveAction(null); setActionForm({}); await fetch(); }
    catch (err) { toast.error(errText(err, 'Could not approve this PO')); } finally { setSaving(false); }
  };

  // The Arrival / QC / Inbound form opens above the list — bring it into view from a PO further down
  useEffect(() => {
    if (activeAction) document.querySelector('[data-testid="action-form"]')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [activeAction]);

  const handleAction = async () => {
    if (!activeAction) return;
    setSaving(true); setActionError('');
    try {
      if (activeAction.type === 'approve') await purchaseOrdersAPI.approve(activeAction.poId);
      else if (activeAction.type === 'arrival') await purchaseOrdersAPI.arrival(activeAction.poId, actionForm);
      else if (activeAction.type === 'qc') await purchaseOrdersAPI.qc(activeAction.poId, actionForm);
      else if (activeAction.type === 'inbound') await purchaseOrdersAPI.inbound(activeAction.poId, actionForm);
      setActiveAction(null); setActionForm({}); await fetch();
    } catch (err) { setActionError(errText(err, 'Action failed')); console.error(err); } finally { setSaving(false); }
  };

  const openEditInbound = (po) => {
    const lines = (po.received_items || []).map(r => ({ inventory_item_id: r.inventory_item_id, name: r.name, sku_code: r.sku_code, qty_received: r.qty_received }));
    setEditInbound({ po, lines });
    setActionError('');
  };

  const saveEditInbound = async () => {
    if (!editInbound) return;
    if (editInbound.lines.some(l => l.qty_received === '' || !(parseFloat(l.qty_received) >= 0))) { setActionError('Enter the quantity received for every line (0 or more)'); return; }
    setSaving(true); setActionError('');
    try {
      await purchaseOrdersAPI.editInbound(editInbound.po.id, { lines: editInbound.lines.map(l => ({ ...l, qty_received: parseFloat(l.qty_received) })) });
      setEditInbound(null); await fetch();
    } catch (err) { setActionError(errText(err, 'Could not save changes')); } finally { setSaving(false); }
  };

  const confirmReverse = async () => {
    if (!reverseTarget) return;
    setSaving(true); setActionError('');
    try {
      const res = await purchaseOrdersAPI.reverseInbound(reverseTarget.id);
      if (res.data.status === 'pending_approval') { setActionError(res.data.message); }
      else { setReverseTarget(null); await fetch(); }
    } catch (err) { setActionError(errText(err, 'Could not reverse this inbound')); } finally { setSaving(false); }
  };

  if (loading) return <div className="flex items-center justify-center min-h-[60vh]"><Loader2 className="h-8 w-8 animate-spin text-emerald-600" /></div>;

  return (
    <div className="py-6 px-4">
      <div className="max-w-6xl mx-auto">
        <div className="flex flex-wrap items-end justify-between gap-3 mb-4">
          <div><h1 className="text-2xl font-bold font-['Outfit'] text-slate-900" data-testid="po-title">Purchases</h1><p className="text-sm text-slate-500">Request → {rules?.min_quotes || 3} vendor quotes → choose → PO → approve → arrival → QC → stock</p></div>
          {tab === 'orders' && canDirect && <Can module="module_purchase_inbound" action="create"><Button onClick={() => setShowCreate(true)} variant={directNeedsReason ? 'outline' : 'default'} className={`gap-2 ${directNeedsReason ? '' : 'bg-emerald-600 hover:bg-emerald-700 text-white'}`} data-testid="new-po-btn"><Plus className="h-4 w-4" />{directNeedsReason ? 'PO without quotes' : 'New PO'}</Button></Can>}
        </div>
        <div className="mb-4"><PillTabs value={tab} onChange={setTab} testid="purchases-tab" tabs={[['requests', 'Purchase requests'], ['orders', 'Purchase orders']]} /></div>
        {tab === 'requests' && <PurchaseRequests openId={prId} onOpen={setPrId} />}
        {tab === 'orders' && <>

        {/* Filter */}
        <div className="flex gap-2 mb-4 overflow-x-auto">
          {['all', 'pending', 'approved', 'arrived', 'qc_done', 'completed'].map(s => (
            <button key={s} onClick={() => setFilter(s)} className={`px-3 py-1.5 text-xs rounded-full border whitespace-nowrap ${filter === s ? 'bg-emerald-100 border-emerald-300 text-emerald-800 font-medium' : 'bg-white border-slate-200 text-slate-600'}`} data-testid={`po-filter-${s}`}>{STATUS_LABELS[s] || 'All'}</button>
          ))}
        </div>

        {/* Pending reversal approvals (admin only) */}
        {pendingApprovals.length > 0 && (
          <Card className="border-amber-200 bg-amber-50/50 mb-4" data-testid="pending-inbound-approvals">
            <CardHeader className="py-3"><CardTitle className="text-sm text-amber-800">Pending Reversal Approvals ({pendingApprovals.length})</CardTitle></CardHeader>
            <CardContent className="p-4 pt-0 space-y-2">
              {pendingApprovals.map(req => (
                <div key={req.id} className="flex items-center justify-between rounded border border-amber-200 bg-white p-2.5" data-testid={`approval-req-${req.id}`}>
                  <div className="text-xs">
                    <p className="font-medium text-slate-800">{req.supplier_name} — requested by {req.requested_by_name}</p>
                    <p className="text-slate-500">{(req.received_items_snapshot || []).map(r => `${r.name}: ${r.qty_received}`).join(', ')}</p>
                  </div>
                  <div className="flex gap-1.5 shrink-0">
                    <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => handleRejectReversal(req.id)} data-testid={`reject-approval-${req.id}`}>Reject</Button>
                    <Button size="sm" className="h-7 text-xs bg-emerald-600 text-white" onClick={() => handleApproveReversal(req.id)} data-testid={`approve-approval-${req.id}`}>Approve</Button>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        )}

        {/* Create PO */}
        {showCreate && (
          <Card className="border-emerald-200 mb-4" data-testid="po-form">
            <CardHeader className="py-3"><CardTitle className="text-base">New Purchase Order</CardTitle></CardHeader>
            <CardContent className="p-4 space-y-3">
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                <div className="col-span-2 space-y-1 sm:col-span-1"><Label className="text-xs">Vendor *</Label>
                  <VendorPicker value={form.vendor_id} vendors={vendors} testid="po-vendor"
                    onAdded={(v) => setVendors((list) => [...(list || []), v])}
                    onChange={(id, v) => { setForm(p => ({ ...p, vendor_id: id, supplier_name: v.name, supplier_contact: [v.contact_person, v.phone].filter(Boolean).join(' · ') })); setPoError(''); }} />
                  {(() => { const v = (vendors || []).find(x => x.id === form.vendor_id); return v ? <p className="text-[11px] text-slate-500" data-testid="po-vendor-terms">{[v.payment_terms, v.credit_days ? `${v.credit_days} days credit` : null, v.lead_time_days ? `delivers in ${v.lead_time_days} days` : null, v.min_order_value ? `min order ₹${Number(v.min_order_value).toLocaleString('en-IN')}` : null].filter(Boolean).join(' · ') || 'No terms saved for this vendor'}</p> : null; })()}
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">PO Number <span className="text-slate-400 font-normal">(blank = auto)</span></Label>
                  <Input value={form.po_number} onChange={(e) => { setForm(p => ({...p, po_number: e.target.value})); setPoError(''); }} placeholder={nextPo ? `Auto: ${nextPo}` : 'Auto-generated'} className={`h-9 font-mono ${poError ? 'border-red-400' : ''}`} maxLength={40} data-testid="po-number-input" />
                  {poError ? <p className="text-[11px] text-red-600" data-testid="po-number-error">{poError}</p> : <p className="text-[11px] text-slate-400">{form.po_number.trim() ? 'Manual — must be unique for this supplier' : nextPo ? `Will be ${nextPo}` : ''}</p>}
                </div>
                <div className="space-y-1"><Label className="text-xs">Contact</Label><Input value={form.supplier_contact} onChange={(e) => setForm(p => ({...p, supplier_contact: e.target.value}))} className="h-9" data-testid="po-contact" /></div>
                <div className="space-y-1"><Label className="text-xs">Expected Delivery</Label><Input type="date" value={form.expected_delivery} onChange={(e) => setForm(p => ({...p, expected_delivery: e.target.value}))} className="h-9" data-testid="po-delivery" /></div>
                <div className="space-y-1">
                  <Label className="text-xs">Receiving Branch</Label>
                  <Select value={form.location_id || 'default'} onValueChange={(v) => setForm(p => ({...p, location_id: v === 'default' ? '' : v}))}>
                    <SelectTrigger className="h-9" data-testid="po-location-select"><SelectValue placeholder="Your default branch" /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="default">Your default branch</SelectItem>
                      {locations.map(l => <SelectItem key={l.id} value={l.id}>{l.name} ({l.code})</SelectItem>)}
                    </SelectContent>
                  </Select>
                </div>
              </div>
              {directNeedsReason && (
                <div className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 p-3">
                  <Label className="text-xs text-amber-900">Why buy without comparing {rules?.min_quotes || 3} quotes? *</Label>
                  <Input value={form.skip_reason} onChange={(e) => setForm(p => ({...p, skip_reason: e.target.value}))} placeholder="Emergency repair, only supplier, rate contract…" className="h-9 bg-white" data-testid="po-skip-reason" />
                  <p className="text-[11px] text-amber-800">Kept on the PO. For normal buying use Purchase requests.</p>
                </div>
              )}
              <div className="space-y-2">
                <Label className="text-xs font-semibold">Items</Label>
                {form.items.map((item, i) => (
                  <div key={`po-item-${i}`} className="grid grid-cols-5 gap-2">
                    <select className="h-9 border rounded-md px-2 text-xs bg-white" value={item.inventory_item_id || ''} onChange={(e) => pickInventoryItem(i, e.target.value)} data-testid={`po-item-link-${i}`}>
                      <option value="">Link to inventory (optional)</option>
                      {inventoryItems.map(inv => <option key={inv.id} value={inv.id}>{inv.name} ({inv.sku_code})</option>)}
                    </select>
                    <Input value={item.name} onChange={(e) => updateItem(i, 'name', e.target.value)} placeholder="Item name" className="h-9" data-testid={`po-item-name-${i}`} />
                    <Input type="number" value={item.qty} onChange={(e) => updateItem(i, 'qty', e.target.value)} placeholder="Qty" className="h-9" data-testid={`po-item-qty-${i}`} />
                    <Input type="number" value={item.unit_price} onChange={(e) => updateItem(i, 'unit_price', e.target.value)} placeholder="Price" className="h-9" data-testid={`po-item-price-${i}`} />
                    <Button variant="ghost" size="icon" className="h-9 text-red-400" onClick={() => removeItem(i)}><Trash2 className="h-4 w-4" /></Button>
                  </div>
                ))}
                {itemsError && <p className="text-xs text-red-600 flex items-center gap-1" data-testid="po-items-error"><AlertTriangle className="h-3.5 w-3.5 shrink-0" />{itemsError}</p>}
                <Button variant="outline" size="sm" onClick={addItem} className="h-8 text-xs"><Plus className="h-3.5 w-3.5 mr-1" />Add Item</Button>
                <p className="text-[10px] text-slate-400">Linking to an inventory item lets Complete Inbound match it precisely — unlinked items must be resolved before the inbound can be completed.</p>
              </div>
              <div className="flex gap-2 justify-end">
                <Button variant="outline" size="sm" onClick={() => setShowCreate(false)}><X className="h-4 w-4 mr-1" />Cancel</Button>
                <Button size="sm" onClick={handleCreate} disabled={saving || (directNeedsReason && form.skip_reason.trim().length < 5)} className="bg-emerald-600 text-white" data-testid="save-po-btn">{saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4 mr-1" />}Create PO</Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Action Form */}
        {activeAction && (
          <Card className="border-blue-200 mb-4" data-testid="action-form">
            <CardContent className="p-4 space-y-3">
              <h3 className="font-semibold text-sm capitalize">{activeAction.type === 'qc' ? 'Quality Check' : activeAction.type.replace('_', ' ')}</h3>
              {activeAction.type === 'arrival' && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="space-y-1"><Label className="text-xs">Transporter</Label><Input value={actionForm.transporter || ''} onChange={(e) => setActionForm(p => ({...p, transporter: e.target.value}))} className="h-9" data-testid="arrival-transporter" /></div>
                  <div className="space-y-1"><Label className="text-xs">Vehicle No.</Label><Input value={actionForm.vehicle || ''} onChange={(e) => setActionForm(p => ({...p, vehicle: e.target.value}))} className="h-9" data-testid="arrival-vehicle" /></div>
                  <div className="space-y-1"><Label className="text-xs">Driver Contact</Label><Input value={actionForm.driver_contact || ''} onChange={(e) => setActionForm(p => ({...p, driver_contact: e.target.value}))} className="h-9" data-testid="arrival-driver" /></div>
                  <div className="space-y-1"><Label className="text-xs">LR Number</Label><Input value={actionForm.lr_number || ''} onChange={(e) => setActionForm(p => ({...p, lr_number: e.target.value}))} className="h-9" data-testid="arrival-lr" /></div>
                </div>
              )}
              {activeAction.type === 'qc' && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  {['qty_check', 'damage_check', 'spec_match', 'overall'].map(f => (
                    <div key={f} className="space-y-1"><Label className="text-xs capitalize">{f.replace('_', ' ')}</Label>
                      <select className="w-full h-9 border rounded-md px-2 text-sm" value={actionForm[f] || 'pass'} onChange={(e) => setActionForm(p => ({...p, [f]: e.target.value}))} data-testid={`qc-${f}`}>
                        <option value="pass">Pass</option><option value="fail">Fail</option>
                      </select>
                    </div>
                  ))}
                </div>
              )}
              {activeAction.type === 'inbound' && (
                <StorageLocationPicker value={actionForm.storage_location || {}} onChange={(loc) => setActionForm(prev => ({ ...prev, storage_location: loc }))} />
              )}
              {actionError && <p className="text-xs text-rose-600 flex items-center gap-1" data-testid="action-error"><AlertTriangle className="h-3.5 w-3.5 shrink-0" />{actionError}</p>}
              <div className="flex gap-2 justify-end">
                <Button variant="outline" size="sm" onClick={() => { setActiveAction(null); setActionForm({}); setActionError(''); }}><X className="h-4 w-4 mr-1" />Cancel</Button>
                <Button size="sm" onClick={handleAction} disabled={saving} className="bg-blue-600 text-white" data-testid="submit-action-btn">{saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4 mr-1" />}Submit</Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* PO List */}
        <div className="space-y-3" data-testid="po-list">
          {orders.map(po => (
            <Card key={po.id} className="border-slate-200" data-testid={`po-${po.id}`}>
              <CardContent className="p-4">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h3 className="font-semibold text-slate-900">{po.supplier_name}</h3>
                      {po.po_number && <Badge variant="outline" className="text-[10px] font-mono" data-testid={`po-number-${po.id}`}>{po.po_number}</Badge>}
                      <Badge className={`text-[10px] ${STATUS_COLORS[po.status] || ''}`}>{STATUS_LABELS[po.status] || po.status}</Badge>
                      {po.rfq_number && <button type="button" onClick={() => { setTab('requests'); setPrId(po.rfq_id); }} className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 ring-1 ring-emerald-200" data-testid={`po-rfq-${po.id}`}>From {po.rfq_number}</button>}
                      {po.direct_po && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-900 ring-1 ring-amber-200" title={po.direct_reason}>No quotes: {po.direct_reason}</span>}
                      {po.source === 'odoo' && <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-semibold text-violet-800" data-testid={`po-odoo-${po.id}`}>Odoo</span>}
                    </div>
                    <p className="text-xs text-slate-500 mt-1">{po.items?.length || 0} items | ₹{(po.total_amount || 0).toLocaleString('en-IN')}{po.grand_total ? ` + GST = ₹${po.grand_total.toLocaleString('en-IN')}` : ''} | {new Date(po.order_date || po.created_at).toLocaleDateString('en-IN')}</p>
                    {po.source === 'odoo' && (
                      <div className="mt-2 space-y-0.5 text-xs text-slate-600" data-testid={`po-odoo-lines-${po.id}`}>
                        {(po.items || []).map((it, i) => <p key={i}>{it.name}: {it.qty_received || 0} of {it.qty} received</p>)}
                        <p className="text-violet-800">Copied from Odoo — approve, receive and pay it in Odoo; the next sync brings the change here.</p>
                      </div>
                    )}
                    {po.transport && <p className="text-xs text-slate-400 mt-1"><Truck className="inline h-3 w-3 mr-1" />{po.transport.transporter} | {po.transport.vehicle}</p>}
                    {po.qc && <p className="text-xs text-slate-400 mt-1"><ClipboardCheck className="inline h-3 w-3 mr-1" />QC: {po.qc.overall}</p>}
                    {po.storage_location && <p className="text-xs text-slate-400 mt-1"><Package className="inline h-3 w-3 mr-1" />Location: {po.storage_location}</p>}
                    {po.status === 'completed' && po.received_items?.length > 0 && (
                      <div className="mt-2 text-xs text-slate-500 space-y-0.5" data-testid={`receipt-history-${po.id}`}>
                        <p className="font-medium text-slate-600">Receipt history:</p>
                        {po.received_items.map((r, i) => <p key={i}>{r.name}: {r.qty_received} received{r.received_at ? ` on ${new Date(r.received_at).toLocaleDateString('en-IN')}` : ''}</p>)}
                      </div>
                    )}
                  </div>
                  {po.source !== 'odoo' && <div className="flex flex-wrap gap-1 shrink-0">
                    {po.status === 'pending' && can('can_approve_purchase') && <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => approvePo(po)} disabled={saving} data-testid={`approve-${po.id}`}>Approve</Button>}
                    {po.status === 'pending' && <Button size="sm" variant="outline" className="h-7 text-xs gap-1 text-rose-600 border-rose-200" onClick={() => handleDeletePo(po)} data-testid={`delete-po-${po.id}`}><Trash2 className="h-3 w-3" />Delete</Button>}
                    {po.status === 'approved' && <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => setActiveAction({ poId: po.id, type: 'arrival' })} data-testid={`arrival-${po.id}`}>Record Arrival</Button>}
                    {po.status === 'arrived' && <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => setActiveAction({ poId: po.id, type: 'qc' })} data-testid={`qc-${po.id}`}>QC Check</Button>}
                    {po.status === 'qc_done' && <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => setActiveAction({ poId: po.id, type: 'inbound' })} data-testid={`inbound-${po.id}`}>Complete Inbound</Button>}
                    {po.status === 'completed' && (
                      <>
                        <Button size="sm" variant="outline" className="h-7 text-xs gap-1" onClick={() => openEditInbound(po)} data-testid={`edit-inbound-${po.id}`}><Pencil className="h-3 w-3" />Edit</Button>
                        <Button size="sm" variant="outline" className="h-7 text-xs gap-1 text-rose-600 border-rose-200" onClick={() => { setReverseTarget(po); setActionError(''); }} data-testid={`reverse-inbound-${po.id}`}><Undo2 className="h-3 w-3" />Reverse</Button>
                      </>
                    )}
                    {(isAdmin || isManager) && <HardDeleteButton type="purchase_order" id={po.id} label="Hard Delete" onDeleted={fetch} testid={`hard-delete-po-${po.id}`} />}
                  </div>}
                </div>
              </CardContent>
            </Card>
          ))}
          {orders.length === 0 && <p className="text-sm text-slate-400 text-center py-8">No purchase orders found</p>}
        </div>
        </>}
      </div>

      {/* Edit Inbound Dialog */}
      <Dialog open={!!editInbound} onOpenChange={(v) => !v && setEditInbound(null)}>
        <DialogContent className="sm:max-w-lg" data-testid="edit-inbound-dialog">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><Pencil className="h-5 w-5 text-blue-600" />Edit Received Quantities</DialogTitle>
            <DialogDescription>Only the difference is applied to stock — safe to correct a mis-keyed quantity.</DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            {editInbound?.lines.map((l, i) => (
              <div key={l.inventory_item_id} className="flex items-center justify-between gap-3">
                <div className="text-sm min-w-0 flex-1 truncate">{l.name} <span className="text-xs text-slate-400">({l.sku_code})</span></div>
                <Input type="number" value={l.qty_received} onChange={(e) => setEditInbound(p => { const lines = [...p.lines]; lines[i] = {...lines[i], qty_received: e.target.value}; return {...p, lines}; })} className="h-9 w-28" data-testid={`edit-qty-${l.inventory_item_id}`} />
              </div>
            ))}
            {editInbound?.lines.length === 0 && <p className="text-xs text-slate-400">No linked inventory items to correct.</p>}
            {actionError && <p className="text-xs text-rose-600 flex items-center gap-1" data-testid="edit-inbound-error"><AlertTriangle className="h-3.5 w-3.5 shrink-0" />{actionError}</p>}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditInbound(null)}>Cancel</Button>
            <Button onClick={saveEditInbound} disabled={saving || !editInbound?.lines?.length} className="bg-blue-600 hover:bg-blue-700 text-white" data-testid="save-inbound-edit-btn">{saving ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Save Changes'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Reverse Inbound Confirmation */}
      <Dialog open={!!reverseTarget} onOpenChange={(v) => !v && setReverseTarget(null)}>
        <DialogContent className="sm:max-w-lg" data-testid="reverse-inbound-dialog">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-rose-700"><Undo2 className="h-5 w-5" />Reverse This Inbound?</DialogTitle>
            <DialogDescription>This subtracts exactly what was added and reopens the PO for QC. It cannot be done if any of the stock has already been issued or sold.</DialogDescription>
          </DialogHeader>
          <div className="space-y-1 text-sm">
            {(reverseTarget?.received_items || []).map((r, i) => <p key={i}>{r.name}: <strong>{r.qty_received}</strong> will be removed from stock</p>)}
            {actionError && <p className="text-xs text-rose-600 flex items-center gap-1 mt-2" data-testid="reverse-inbound-error"><AlertTriangle className="h-3.5 w-3.5 shrink-0" />{actionError}</p>}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setReverseTarget(null)}>Cancel</Button>
            <Button onClick={confirmReverse} disabled={saving} className="bg-rose-600 hover:bg-rose-700 text-white" data-testid="confirm-reverse-btn">{saving ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Reverse Inbound'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
