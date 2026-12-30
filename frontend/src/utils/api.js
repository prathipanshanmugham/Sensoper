import axios from 'axios';
import { confirmAction } from '../components/kit/confirm';

const API_URL = process.env.REACT_APP_BACKEND_URL;

const api = axios.create({
  baseURL: `${API_URL}/api`,
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json'
  }
});

// After a successful save, let the live-refresh poller look again soon (lib/liveSync.js) so every open screen catches up.
api.interceptors.response.use((r) => {
  if (/^(post|put|patch|delete)$/i.test(r.config?.method || '') && typeof window !== 'undefined') window.dispatchEvent(new Event('sensoper:saved'));
  return r;
});

// "This looks like one that is entered already" (backend/twice.py): every form asks the same question, and the answer yes sends
// the same request again with `anyway` (or with the Odoo order it is).
api.interceptors.response.use(undefined, async (error) => {
  const d = error.response?.data, config = error.config;
  if (d?.code !== 'looks_repeated' || !config || config.askedAlready) throw error;
  const yes = await confirmAction({ title: d.title, items: d.same, confirmLabel: d.save, cancelLabel: 'Don’t save' });
  if (!yes) { d.detail = 'Not saved. It is entered already.'; throw error; }
  let body = config.data;
  if (typeof body === 'string') { try { body = JSON.parse(body); } catch { throw error; } }
  return api.request({ ...config, askedAlready: true, data: { ...body, ...d.send } });
});

// What a project really cost (backend/project_costs.py)
export const projectCostsAPI = {
  actual: (id) => api.get(`/projects/${id}/actual-cost`),
  site: (id) => api.get(`/projects/${id}/site-costs`),
  settings: (data) => api.put('/project-costs/settings', data)
};

// Odoo against what is entered here (backend/odoo_match.py)
export const odooMatchAPI = {
  look: (params) => api.get('/odoo-match', { params }),
  decide: (data) => api.post('/odoo-match/decide', data),
  addDue: (bill) => api.post('/odoo-match/add-due', { bill }),
  recordPayment: (payment, here) => api.post('/odoo-match/record-payment', { payment, here }),
  settings: (data) => api.put('/odoo-match/settings', data)
};

export const syncAPI = { version: () => api.get('/sync/version') };

// Auth API
export const authAPI = {
  changePassword: (current_password, new_password) => api.post('/auth/change-password', { current_password, new_password }),
  twoFaStatus: () => api.get('/auth/2fa/status'),
  twoFaSetup: () => api.post('/auth/2fa/setup'),
  twoFaEnable: (code) => api.post('/auth/2fa/enable', { code }),
  twoFaDisable: (password, code) => api.post('/auth/2fa/disable', { password, code })
};

// Iter 53 — admin credentials management
export const securityAPI = {
  credentials: () => api.get('/security/credentials'),
  updateConfig: (data) => api.put('/security/config', data),
  requireReset: (userId) => api.post(`/security/credentials/${userId}/require-reset`),
  adminDisable2fa: (userId) => api.post(`/security/credentials/${userId}/disable-2fa`)
};

// Iter 53 — unified approvals inbox
export const inboxAPI = {
  list: (source) => api.get('/approvals/inbox', { params: source && source !== 'all' ? { source } : {} }),
  history: () => api.get('/approvals/inbox/history'),
  approve: (source, id, data = {}) => api.post(`/approvals/inbox/${source}/${id}/approve`, data),
  reject: (source, id, reason) => api.post(`/approvals/inbox/${source}/${id}/reject`, { reason })
};

// Projects API
export const projectsAPI = {
  materialUse: (id) => api.get(`/projects/${id}/material-use`),            // each material: quoted against taken
  getAll: (status = null) => api.get('/projects', { params: status ? { status } : {} }),
  getOne: (id) => api.get(`/projects/${id}`),
  inverterPassword: (id) => api.get(`/projects/${id}/inverter-password`),
  create: (data) => api.post('/projects', data),
  update: (id, data) => api.put(`/projects/${id}`, data),
  submit: (id) => api.post(`/projects/${id}/submit`),
  approve: (id, data = {}) => api.post(`/projects/${id}/approve`, data),           // data.anyway: approve although a price or GST rate is missing (admins)
  reject: (id, reason) => api.post(`/projects/${id}/reject`, { reason }),
  complete: (id, payload) => api.post(`/projects/${id}/complete`, payload),
  requestDeletion: (id, reason) => api.post(`/projects/${id}/request-deletion`, { reason }),
  forceDelete: (id) => api.delete(`/projects/${id}/force`),
  updateReference: (id, refNumber) => api.put(`/projects/${id}/reference`, { reference_number: refNumber }),
  updateStatus: (id, status, extra = {}) => api.put(`/projects/${id}/status`, { status, ...extra }),
  updateNotes: (id, notes) => api.put(`/projects/${id}`, { notes }),
  appendNote: (id, text) => api.post(`/projects/${id}/notes`, { text }),
  getReferenceCandidates: (q) => api.get('/projects/reference-candidates', { params: q ? { q } : {} }),
  getReferenceSummary: (id) => api.get(`/projects/${id}/reference-summary`),
  galleryUrl: (id) => `${API_URL}/api/projects/${id}/gallery`
};

// Users API (Admin only)
export const usersAPI = {
  getAll: () => api.get('/users'),
  directory: () => api.get('/users/directory'),
  create: (userData) => api.post('/users', userData),
  update: (id, userData) => api.put(`/users/${id}`, userData),
  delete: (id) => api.delete(`/users/${id}`)
};

// Pricing API removed - costs come from inventory items

// Dashboard API
export const dashboardAPI = {
  getMonthlyTarget: (params = {}) => api.get('/dashboard/monthly-target', { params }),
  getStats: () => api.get('/dashboard/stats')
};

// Reports API
export const reportsAPI = {
  get: (type, params = {}) => api.get(`/reports/${type}`, { params })
};

// Pricelist API (Iter 51)
export const pricelistAPI = {
  list: (params = {}) => api.get('/pricelist', { params }),
  update: (id, data) => api.put(`/pricelist/items/${id}`, data),
  bulk: (data) => api.post('/pricelist/bulk', data),
  history: (id) => api.get(`/pricelist/items/${id}/history`),
  recentHistory: (limit = 50) => api.get('/pricelist/history', { params: { limit } }),
  normalisePreview: () => api.get('/pricelist/normalise-categories'),
  normaliseApply: () => api.post('/pricelist/normalise-categories'),
  setCategory: (id, category) => api.post(`/pricelist/items/${id}/category`, { category })
};

// Daily Updates API
// Daily report (one per person per day) and site diary (one per project per day)
export const dailyReportsAPI = {
  projects: () => api.get('/daily-reports/projects'),
  mine: (date) => api.get('/daily-reports/me', { params: { date } }),
  saveMine: (date, data) => api.put('/daily-reports/me', data, { params: { date } }),
  list: (params = {}) => api.get('/daily-reports', { params }),
  team: (date) => api.get('/daily-reports/team', { params: { date } }),
  get: (id) => api.get(`/daily-reports/${id}`),
  review: (id, comment = '') => api.put(`/daily-reports/${id}/review`, { comment })
};

export const siteDiaryAPI = {
  list: (params = {}) => api.get('/site-diaries', { params }),
  get: (projectId, date) => api.get(`/site-diaries/${projectId}/${date}`),
  save: (projectId, date, data) => api.put(`/site-diaries/${projectId}/${date}`, data),
  book: (projectId, params = {}) => api.get(`/site-diaries/project/${projectId}`, { params })
};

// Payments API
export const paymentsAPI = {
  create: (data) => api.post('/payments', data),
  getByProject: (projectId) => api.get(`/payments/project/${projectId}`),
  summary: (projectId) => api.get(`/payments/project/${projectId}/summary`),
  void: (id, reason) => api.post(`/payments/${id}/void`, { reason })
};

// Alerts & Risk
export const alertsAPI = {
  getDashboard: () => api.get('/alerts/dashboard')
};

// Thresholds
export const thresholdsAPI = {
  update: (data) => api.put('/settings/thresholds', data)
};

// Catalogue (Iter 44 Phase 1) — product-level pricing across panels / inverters / batteries / pumps / structure / services / fuels
export const catalogueAPI = {
  list: (cat, active_only = false) => api.get(`/catalogue/products/${cat}`, { params: { active_only } }),
  create: (cat, data) => api.post(`/catalogue/products/${cat}`, data),
  update: (cat, pid, data) => api.put(`/catalogue/products/${cat}/${pid}`, data),
  delete: (cat, pid) => api.delete(`/catalogue/products/${cat}/${pid}`),
  importCsv: (cat, file) => { const fd = new FormData(); fd.append('file', file); return api.post(`/catalogue/products/${cat}/import`, fd, { headers: { 'Content-Type': undefined } }); },
  getConfig: () => api.get('/catalogue/config'),
  updateConfig: (data) => api.put('/catalogue/config', data),
  addonGroups: () => api.get('/catalogue/addon-groups')
};

// Customer Credits
export const creditsAPI = {
  create: (data) => api.post('/credits', data),
  list: (params = {}) => api.get('/credits', { params }),
  getPayments: (id) => api.get(`/credits/${id}/payments`),
  update: (id, data) => api.put(`/credits/${id}`, data),
  writeOff: (id, reason) => api.post(`/credits/${id}/write-off`, { reason }),
  moveToProject: (id, project_id) => api.post(`/credits/${id}/move-to-project`, { project_id }),
  delete: (id) => api.delete(`/credits/${id}`),
  setRate: (id, monthly_pct) => api.put(`/credits/${id}/interest-rate`, { monthly_pct }),
  setCustomerRate: (customer_name, monthly_pct) => api.put('/credits/customer-rates', { customer_name, monthly_pct })
};

// Iter 54 — geo reference (vendor state/district dropdowns)
export const geoAPI = {
  states: () => api.get('/geo/states'),
  districts: (state) => api.get('/geo/districts', { params: state ? { state } : {} })
};

// Iter 54 — Credential Vault (admin only)
export const vaultAPI = {
  list: (params = {}) => api.get('/vault', { params }),
  dashboard: () => api.get('/vault/dashboard'),
  create: (data) => api.post('/vault', data),
  update: (id, data) => api.put(`/vault/${id}`, data),
  remove: (id) => api.delete(`/vault/${id}`),
  reveal: (id) => api.post(`/vault/${id}/reveal`),
  accessLog: (id) => api.get(`/vault/${id}/access-log`),
  setConfig: (rotation_days) => api.put('/vault/config', { rotation_days })
};

// Purchase Orders
export const purchaseOrdersAPI = {
  create: (data) => api.post('/purchase-orders', data),
  nextNumber: (location_id) => api.get('/purchase-orders/next-number', { params: location_id ? { location_id } : {} }),
  list: (params = {}) => api.get('/purchase-orders', { params }),
  update: (id, data) => api.put(`/purchase-orders/${id}`, data),
  approve: (id) => api.put(`/purchase-orders/${id}/approve`),
  reject: (id, reason) => api.put(`/purchase-orders/${id}/reject`, { reason }),
  cancel: (id, reason) => api.put(`/purchase-orders/${id}/cancel`, { reason }),
  close: (id, reason) => api.put(`/purchase-orders/${id}/close`, { reason }),       // the rest isn't coming
  sameAs: (id, odoo_id, same = true) => api.put(`/purchase-orders/${id}/same-as`, { odoo_id, same }),
  arrival: (id, data) => api.put(`/purchase-orders/${id}/arrival`, data),
  qc: (id, data) => api.put(`/purchase-orders/${id}/qc`, data),
  inbound: (id, data) => api.put(`/purchase-orders/${id}/inbound`, data),
  editInbound: (id, data) => api.put(`/purchase-orders/${id}/inbound/edit`, data),
  reverseInbound: (id) => api.delete(`/purchase-orders/${id}/inbound`),
  remove: (id) => api.delete(`/purchase-orders/${id}`)
};

// Generic action-request queue (delivery cancel / asset archive / sale cancel — location-scoped)
export const actionRequestsAPI = {
  list: (params = {}) => api.get('/action-requests', { params }),
  approve: (id) => api.post(`/action-requests/${id}/approve`),
  reject: (id) => api.post(`/action-requests/${id}/reject`)
};

// GST Tax Invoice + Profit Calculator (Iter 44 Batch A)
export const invoicingAPI = {
  getSettings: () => api.get('/invoice-settings'),
  updateSettings: (data) => api.put('/invoice-settings', data),
  getInvoice: (projectId) => api.get(`/projects/${projectId}/invoice`),
  generateInvoice: (projectId, data = {}) => api.post(`/projects/${projectId}/invoice`, data),
  cancelInvoice: (projectId, reason) => api.post(`/projects/${projectId}/invoice/cancel`, { reason }),
  getProfit: (projectId) => api.get(`/projects/${projectId}/profit`)
};

// Inbound reversal approval queue (managers without delete rights → admin)
export const inboundApprovalsAPI = {
  list: (status = null) => api.get('/inbound-action-requests', { params: status ? { status } : {} }),
  approve: (id) => api.post(`/inbound-action-requests/${id}/approve`),
  reject: (id) => api.post(`/inbound-action-requests/${id}/reject`)
};

// Deliveries
export const deliveriesAPI = {
  create: (data) => api.post('/deliveries', data),
  list: (params = {}) => api.get('/deliveries', { params }),
  forProject: (id) => api.get(`/deliveries/for-project/${id}`),      // the customer, and what still has to go
  complete: (id) => api.put(`/deliveries/${id}/complete`),
  edit: (id, data) => api.put(`/deliveries/${id}`, data),
  cancel: (id) => api.delete(`/deliveries/${id}`)
};

// Brand Returns
// Serial numbers of panels, inverters and batteries (backend/serials.py)
export const serialsAPI = {
  list: (params) => api.get('/serials', { params }),
  missing: () => api.get('/serials/missing'),
  at: (place, ref) => api.get(`/serials/at/${place}/${ref}`),
  enter: (data) => api.post('/serials', data),               // { serials, place, ref, item_id | name + kind, dcr }
  skip: (place, ref) => api.post('/serials/skip', { place, ref }),
  get: (id) => api.get(`/serials/${id}`),
  change: (id, data) => api.put(`/serials/${id}`, data),
  claim: (id, data) => api.post(`/serials/${id}/claim`, data),
  remove: (id) => api.delete(`/serials/${id}`)
};

export const returnsAPI = {
  create: (data) => api.post('/returns', data),
  list: (params = {}) => api.get('/returns', { params }),
  complete: (id, data = {}) => api.put(`/returns/${id}/complete`, data),   // { outcome, amount, mode, notes }
  remove: (id, reason) => api.delete(`/returns/${id}`, { data: { reason } })
};

export const kitCategoriesAPI = {
  list: (params = {}) => api.get('/kit-categories', { params }),
  create: (data) => api.post('/kit-categories', data),
  update: (id, data) => api.put(`/kit-categories/${id}`, data)
};

export const locationReviewAPI = {
  list: () => api.get('/projects/location-review'),
  autoResolve: () => api.post('/projects/location-review/auto-resolve'),
  fix: (id, data) => api.put(`/projects/${id}/location-fix`, data)
};

export const pricingSlabsAPI = {
  list: (params = {}) => api.get('/pricing-slabs', { params }),
  create: (data) => api.post('/pricing-slabs', data),
  update: (id, data) => api.put(`/pricing-slabs/${id}`, data),
  remove: (id) => api.delete(`/pricing-slabs/${id}`)
};

// Audits
export const auditsAPI = {
  list: (params = {}) => api.get('/audits', { params }),
  addPoint: (data) => api.post('/audits/points', data),
  nothingWrong: () => api.post('/audits/this-week/nothing-wrong'),
  setPointStatus: (id, idx, status) => api.put(`/audits/${id}/issue/${idx}/status`, { status }),
  templates: () => api.get('/audit-templates'),
  saveTemplates: (templates) => api.put('/audit-templates', { templates })
};

// AI API

// Terms & Conditions API
export const termsAPI = {
  getAll: (category) => api.get('/terms', { params: category ? { category } : {} }),
  getActive: (language = 'en', category = 'quotation') => api.get('/terms/active', { params: { language, category } }),
  getById: (id) => api.get(`/terms/${id}`),
  create: (data) => api.post('/terms', data),
  update: (id, data) => api.put(`/terms/${id}`, data),
  delete: (id) => api.delete(`/terms/${id}`)
};

// Inventory API
export const inventoryAPI = {
  storageLocations: (location_id) => api.get('/inventory/storage-locations', { params: location_id ? { location_id } : {} }),
  // Categories
  getCategories: () => api.get('/inventory/categories'),
  createCategory: (data) => api.post('/inventory/categories', data),
  deleteCategory: (id) => api.delete(`/inventory/categories/${id}`),
  
  // Items
  getItems: (params = {}) => api.get('/inventory/items', { params }),
  getItem: (id) => api.get(`/inventory/items/${id}`),
  createItem: (data) => api.post('/inventory/items', data),
  updateItem: (id, data) => api.put(`/inventory/items/${id}`, data),
  deleteItem: (id) => api.delete(`/inventory/items/${id}`),
  
  // Alerts

  // Import / Export
  downloadTemplate: () => api.get('/inventory/template', { responseType: 'blob' }),
  importItems: (file, options = {}) => {
    const fd = new FormData();
    fd.append('file', file);
    if (options.dryRun) fd.append('dry_run', 'true');
    if (options.columnMap) fd.append('column_map', JSON.stringify(options.columnMap));
    return api.post('/inventory/import', fd, { headers: { 'Content-Type': undefined } });
  },
  previewImport: (file, columnMap) => {
    const fd = new FormData();
    fd.append('file', file);
    if (columnMap) fd.append('column_map', JSON.stringify(columnMap));
    return api.post('/inventory/import/preview', fd, { headers: { 'Content-Type': undefined } });
  },
  exportItems: (format = 'xlsx') => api.get('/inventory/export', { params: { format }, responseType: 'blob' })
};

// Material Kits API (Solution Kits)
// Iter 55 — ad-hoc quotation lines → inventory promotion
export const adhocAPI = {
  list: (projectId) => api.get(`/projects/${projectId}/adhoc-lines`),
  promote: (projectId, data) => api.post(`/projects/${projectId}/adhoc-lines/promote`, data),
  addToKit: (projectId, lineId, data) => api.post(`/projects/${projectId}/adhoc-lines/${lineId}/add-to-kit`, data)
};

export const materialKitsAPI = {
  getAll: (params = {}) => api.get('/material-kits', { params }),
  create: (data) => api.post('/material-kits', data),
  update: (id, data) => api.put(`/material-kits/${id}`, data),
  remove: (id) => api.delete(`/material-kits/${id}`)
};

// Solar Calculator API (server-side calculation engine + PIN/DISCOM lookup)
export const calcAPI = {
  solution: (payload) => api.post('/calculate/solution', payload),
  getConfig: () => api.get('/calculate/config'),
  updateConfig: (payload) => api.put('/calculate/config', payload)
};

// Direct Sales API (Iter 39 Change 1)
export const salesAPI = {
  list: (params = {}) => api.get('/sales', { params }),
  get: (id) => api.get(`/sales/${id}`),
  create: (data) => api.post('/sales', data),
  edit: (id, data) => api.put(`/sales/${id}/edit`, data),
  remove: (id) => api.delete(`/sales/${id}`),
  addPayment: (id, data) => api.post(`/sales/${id}/payment`, data),
  return: (id, data) => api.post(`/sales/${id}/return`, data),
  invoice: (id) => api.get(`/sales/${id}/invoice`),
  summary: (params = {}) => api.get('/sales/summary', { params })
};

// Subsidy tracking + analytics (Iter 39 Change 2c)
export const subsidyAPI = {
  get: (project_id) => api.get(`/subsidy/tracking/${project_id}`),
  upsert: (data) => api.post('/subsidy/tracking', data),
  board: (params) => api.get('/subsidy/board', { params }),
  step: (data) => api.post('/subsidy/step', data),               // { project_id, step, day, undo, application_number, amount, record_payment, note }
  note: (data) => api.post('/subsidy/note', data),               // { project_id, note, look_on, rejected }
  settings: (data) => api.put('/subsidy/settings', data)
};

export const healthAPI = {
  score: (params = {}) => api.get('/dashboard/health/score', { params }),
  getConfig: () => api.get('/dashboard/health/config'),
  updateConfig: (payload) => api.put('/dashboard/health/config', payload),
  snapshot: () => api.post('/dashboard/health/snapshot'),
  getHistory: (months = 12) => api.get('/dashboard/health/history', { params: { months } })
};

// Expansion Module API
export const expansionAPI = {
  overview: (params = {}) => api.get('/expansion/overview', { params }),
  simulate: (payload) => api.post('/expansion/simulate', payload),
  getConfig: () => api.get('/expansion/config'),
  listBranches: () => api.get('/expansion/branches')     // the branches of Settings → Locations
};

// File Upload API
export const uploadAPI = {
  uploadImage: (file) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post('/upload/image', formData, { headers: { 'Content-Type': undefined } });
  },
  uploadDocument: (file) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post('/upload/document', formData, { headers: { 'Content-Type': undefined }, timeout: 120000 });
  },
  uploadMedia: (file) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post('/upload/media', formData, { headers: { 'Content-Type': undefined }, timeout: 120000 });
  },
  uploadSiteImage: (file) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post('/upload/site-image', formData, { headers: { 'Content-Type': undefined }, timeout: 120000 });
  },
  getFileUrl: (path) => `${API_URL}/api/files/${path}`
};

// Site photo checklist (New project → Site photos, project page). Copied to Google Drive by the server.
export const sitePhotosAPI = {
  checklist: () => api.get('/site-photos/checklist'),
  /** meta = { lat, lng, accuracy, taken_at }; projectId attaches it straight to a saved project. */
  upload: (file, slot, meta = {}, projectId = null, onProgress = null) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('slot', slot);
    Object.entries(meta).forEach(([k, v]) => { if (v !== null && v !== undefined && v !== '') fd.append(k, String(v)); });
    if (projectId) fd.append('project_id', projectId);
    return api.post('/site-photos/upload', fd, {
      headers: { 'Content-Type': undefined }, timeout: 180000,
      onUploadProgress: onProgress ? (e) => e.total && onProgress(Math.round((e.loaded / e.total) * 100)) : undefined,
    });
  },
  list: (projectId) => api.get(`/projects/${projectId}/site-photos`),
  remove: (projectId, photoId) => api.delete(`/projects/${projectId}/site-photos/${photoId}`),
  sync: (projectId) => api.post(`/projects/${projectId}/site-photos/sync`)
};

// Google Drive connection (admin) — status is readable by everyone so forms can say where photos go.
export const driveAPI = {
  status: () => api.get('/integrations/google-drive'),
  connect: () => api.post('/integrations/google-drive/connect'),
  callback: (body) => api.post('/integrations/google-drive/callback', body),
  disconnect: () => api.delete('/integrations/google-drive'),
  syncAll: () => api.post('/integrations/google-drive/sync'),
  saveSecret: (client_secret) => api.put('/integrations/google-drive/client-secret', { client_secret })
};

// Site GPS for a saved project (one tap on the project page)
export const siteGeoAPI = {
  pin: (projectId, { lat, lng, accuracy }) => api.put(`/projects/${projectId}/geo`, { lat, lng, accuracy })
};

// Margin API
export const marginAPI = {
  update: (projectId, itemMargins) => api.put(`/projects/${projectId}/margin`, { item_margins: itemMargins })
};

// Audit Logs API
export const auditLogsAPI = {
  getAll: (params = {}) => api.get('/audit-logs', { params }),
  options: () => api.get('/audit-logs/options'),
  entry: (id) => api.get(`/audit-logs/entry/${id}`),
  file: (id, format) => api.get(`/audit-logs/archives/${id}/download`, { params: { format }, responseType: 'blob' }),
  archives: () => api.get('/audit-logs/archives'),
  getArchiveConfig: () => api.get('/audit-logs/archive-config'),
  updateArchiveConfig: (data) => api.put('/audit-logs/archive-config', data),
  runArchive: (quarter) => api.post('/audit-logs/archives/run', null, { params: { quarter } }),
  purgeQuarter: (quarter) => api.post(`/audit-logs/archives/${quarter}/purge`)
};

// Company Profile API
export const companyAPI = {
  getAll: () => api.get('/company'),
  getActive: (locationId) => api.get('/company/active', { params: locationId ? { location_id: locationId } : {} }),          // a branch's own company when it has one
  salesStats: () => api.get('/company/sales-stats'),
  create: (data) => api.post('/company', data),
  update: (id, data) => api.put(`/company/${id}`, data),
  delete: (id) => api.delete(`/company/${id}`),
  uploadLogo: (file) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post('/company/upload-logo', formData, {
      headers: { 'Content-Type': undefined }
    });
  }
};

// Approvals API
export const approvalsAPI = {
  create: (data) => api.post('/approvals', data)
};

// Permissions API
export const permissionsAPI = {
  catalog: () => api.get('/permissions/catalog'),
  getAll: () => api.get('/permissions'),
  updateRole: (role, permissions) => api.put(`/permissions/${role}`, { permissions })
};

// Form Tabs API (Dynamic Form Engine)
export const formTabsAPI = {
  getAll: (params = {}) => api.get('/form-tabs', { params }),
  create: (data) => api.post('/form-tabs', data),
  update: (id, data) => api.put(`/form-tabs/${id}`, data),
  delete: (id) => api.delete(`/form-tabs/${id}`),
  reorder: (order) => api.put('/form-tabs/reorder', { order })
};

// Accounts API (Cash on Hand, Meter Readings, Account Balance) — used by Credits page sub-tab + CEO Dashboard
export const accountsAPI = {
  list: (params = {}) => api.get('/accounts', { params }),
  create: (data) => api.post('/accounts', data),
  update: (id, data) => api.put(`/accounts/${id}`, data),
  delete: (id) => api.delete(`/accounts/${id}`),
  cashBook: (wallet = 'cash') => api.get('/accounts/cash-book', { params: { wallet } }),
  ways: () => api.get('/accounts/ways'),                                   // { overdraft: true } when payments can go through one
  overview: (params = {}) => api.get('/accounts/overview', { params }),
  moneyIn: (params = {}) => api.get('/accounts/money-in', { params }),
  moneyOut: (params = {}) => api.get('/accounts/money-out', { params }),
  dues: (params = {}) => api.get('/accounts/dues', { params }),
  gst: (params = {}) => api.get('/accounts/gst', { params }),
  receive: (data) => api.post('/accounts/receive', data),                 // { against: credit|sale|project|amc|other, id, amount, mode, paid_on, reference, notes, payer, category }
  voidReceipt: (data) => api.post('/accounts/receipts/void', data),       // { kind, id, item, reason }
  toReceipt: (id, data) => api.post(`/accounts/${id}/to-receipt`, data)
};

// Costs that come back: rent, EB, software, insurance (backend/fixed_costs.py)
export const fixedAPI = {
  list: (params = {}) => api.get('/accounts/fixed', { params }),
  get: (id) => api.get(`/accounts/fixed/${id}`),
  add: (data) => api.post('/accounts/fixed', data),
  change: (id, data) => api.put(`/accounts/fixed/${id}`, data),            // ends_on stops it, ends_on '' starts it again
  remove: (id) => api.delete(`/accounts/fixed/${id}`),
  pay: (id, data) => api.post(`/accounts/fixed/${id}/pay`, data),          // { payments: [{ due, amount, paid_on }], paid_by, note, part, new_amount }
  undo: (id, entry_id) => api.post(`/accounts/fixed/${id}/undo`, { entry_id }),
  link: (id, entry_id, due) => api.post(`/accounts/fixed/${id}/link`, { entry_id, due }),
  unlink: (id, entry_id) => api.post(`/accounts/fixed/${id}/unlink`, { entry_id }),
  skip: (id, due, why = '', undo = false) => api.post(`/accounts/fixed/${id}/skip`, { due, why, undo }),
  ignore: (key) => api.post('/accounts/fixed/ignore', { key })
};

// Asking customers for the money they owe
export const collectAPI = {
  list: (params = {}) => api.get('/accounts/collect', { params }),
  customer: (key) => api.get('/accounts/collect/customer', { params: { key } }),
  said: (data) => api.post('/accounts/collect/said', data),               // { key, how, said, text, promise_amount, promise_on, next_on }
  remove: (id) => api.delete(`/accounts/collect/said/${id}`)
};

// WhatsApp: the chats of the company's number, the reminders that go by themselves, and the link (admins)
export const whatsappAPI = {
  state: () => api.get('/whatsapp/state'),
  chats: (params = {}) => api.get('/whatsapp/chats', { params }),
  chat: (phone, before) => api.get(`/whatsapp/chats/${phone}`, { params: before ? { before } : {} }),
  seen: (phone) => api.post(`/whatsapp/chats/${phone}/seen`),
  send: (phone, data) => api.post(`/whatsapp/chats/${phone}/send`, data),               // { text, due_key } or { template, language, params }
  sendFile: (phone, file, caption = '') => { const f = new FormData(); f.append('file', file); f.append('caption', caption); return api.post(`/whatsapp/chats/${phone}/file`, f, { headers: { 'Content-Type': 'multipart/form-data' } }); },
  change: (phone, data) => api.put(`/whatsapp/chats/${phone}`, data),
  makeLead: (phone) => api.post(`/whatsapp/chats/${phone}/lead`),
  fileUrl: (id) => `${API_URL}/api/whatsapp/file?id=${encodeURIComponent(id)}`,
  messages: () => api.get('/whatsapp/messages'),
  reminders: () => api.get('/whatsapp/reminders'),
  setReminders: (data) => api.put('/whatsapp/reminders', data),
  sendReminders: () => api.post('/whatsapp/reminders/send'),
  connection: () => api.get('/whatsapp/connection'),
  link: (data) => api.put('/whatsapp/connection', data),
  unlink: () => api.delete('/whatsapp/connection'),
  oldChats: () => api.post('/whatsapp/connection/old-chats'),
  askApproval: () => api.post('/whatsapp/connection/approval')
};

// Data check (admins): older records that make the figures wrong
export const dataCheckAPI = {
  run: () => api.get('/data-check'),
  fix: (key, ids, value) => api.post(`/data-check/${key}/fix`, { ids, value }),
  ok: (key, ids) => api.post(`/data-check/${key}/ok`, { ids })
};

// Readings API (Site reading-phase tracker)
export const readingsAPI = {
  list: (params = {}) => api.get('/readings', { params }),
  create: (data) => api.post('/readings', data),
  update: (id, data) => api.put(`/readings/${id}`, data),
  delete: (id) => api.delete(`/readings/${id}`),
  logGeneration: (id, data) => api.post(`/readings/${id}/generation`, data)
};

// Excess Material Reconciliation (Iter 42 Change 4)
export const reconciliationAPI = {
  get: (projectId) => api.get(`/material-reconciliation/${projectId}`),
  submit: (projectId, data) => api.put(`/material-reconciliation/${projectId}`, data)
};

// Assets & Tools (Iter 42 Change 6)
export const assetsAPI = {
  list: (params = {}) => api.get('/assets', { params }),
  get: (id) => api.get(`/assets/${id}`),
  create: (data) => api.post('/assets', data),
  update: (id, data) => api.put(`/assets/${id}`, data),
  remove: (id) => api.delete(`/assets/${id}`),
  issue: (id, data) => api.post(`/assets/${id}/issue`, data),
  returnAsset: (id, data) => api.post(`/assets/${id}/return`, data),
  setStatus: (id, data) => api.post(`/assets/${id}/status`, data),
  logMaintenance: (id, data) => api.post(`/assets/${id}/maintenance`, data),
  compliance: (days = 90) => api.get('/assets/compliance', { params: { days } }),
  report: (type, params = {}) => api.get(`/assets/reports/${type}`, { params }),
  uploadDocument: (id, file, docType = 'other', notes = '', onProgress) => {
    const fd = new FormData(); fd.append('file', file); fd.append('doc_type', docType); fd.append('notes', notes);
    return api.post(`/assets/${id}/documents`, fd, { headers: { 'Content-Type': 'multipart/form-data' }, onUploadProgress: onProgress });
  },
  deleteDocument: (id, docId) => api.delete(`/assets/${id}/documents/${docId}`)
};

// Internal Teams (Iter 52)
export const teamsAPI = {
  list: (params = {}) => api.get('/internal-teams', { params }),
  get: (id) => api.get(`/internal-teams/${id}`),
  create: (data) => api.post('/internal-teams', data),
  update: (id, data) => api.put(`/internal-teams/${id}`, data),
  remove: (id) => api.delete(`/internal-teams/${id}`),
  projectTeams: (projectId) => api.get(`/projects/${projectId}/teams`),
  setProjectTeams: (projectId, teamIds, notes = '') => api.put(`/projects/${projectId}/teams`, { team_ids: teamIds, notes })
};

// AMC Contracts (Iter 42 Change 5)
export const amcAPI = {
  list: (params = {}) => api.get('/amc/contracts', { params }),
  get: (id) => api.get(`/amc/contracts/${id}`),
  create: (data) => api.post('/amc/contracts', data),
  update: (id, data) => api.put(`/amc/contracts/${id}`, data),
  renew: (id, data = {}) => api.post(`/amc/contracts/${id}/renew`, data),          // { start_date, duration_months, annual_value }
  addPayment: (id, data) => api.post(`/amc/contracts/${id}/payments`, data),
  moveVisit: (id, data) => api.put(`/amc/visits/${id}`, data),
  cancelVisit: (id, reason) => api.post(`/amc/visits/${id}/cancel`, { reason }),
  cancel: (id, reason) => api.post(`/amc/contracts/${id}/cancel`, { reason }),
  hardDelete: (id, confirm) => api.delete(`/amc/contracts/${id}`, { params: { confirm } }),
  completeVisit: (id, data) => api.put(`/amc/visits/${id}/complete`, data),
  dashboard: (params = {}) => api.get('/amc/dashboard', { params }),
  setInterest: (projectId, data) => api.put(`/amc/interest/${projectId}`, data),
  followUps: () => api.get('/amc/follow-ups'),
  scheduleWithNotifications: (id, data) => api.post(`/amc/contracts/${id}/schedule`, data),
  schedule: (params = {}) => api.get('/amc/schedule', { params }),
  batching: (days = 30) => api.get('/amc/batching', { params: { days } }),
  outbox: (allPending = false) => api.get('/amc/outbox', { params: { all_pending: allPending } }),
  outboxSent: (id) => api.post(`/amc/outbox/${id}/sent`),
  // offers, quotes, report, the AMC company
  settings: () => api.get('/amc/settings'),
  saveSettings: (data) => api.put('/amc/settings', data),
  offers: (params = {}) => api.get('/amc/offers', { params }),
  offersCount: () => api.get('/amc/offers/count'),
  flagOffer: (sourceType, sourceId, action, reason) => api.post(`/amc/offers/${sourceType}/${sourceId}`, { action, reason }),
  quotePreview: (data) => api.post('/amc/quotes/preview', data),
  quoteTerms: () => api.get('/amc/quotes/terms'),
  brand: () => api.get('/amc/brand'),
  quotes: (params = {}) => api.get('/amc/quotes', { params }),
  createQuote: (data) => api.post('/amc/quotes', data),
  quoteStatus: (id, status, reason) => api.put(`/amc/quotes/${id}/status`, { status, reason }),
  acceptQuote: (id, data) => api.post(`/amc/quotes/${id}/accept`, data),
  report: (params = {}) => api.get('/amc/report', { params })
};
export const notificationsAPI = {
  list: () => api.get('/notifications'),
  dismiss: (id) => api.post(`/notifications/${id}/dismiss`)
};

// Multi-location (Iter 42 Change 8)
export const locationsAPI = {
  list: () => api.get('/locations'),
  create: (data) => api.post('/locations', data),
  update: (id, data) => api.put(`/locations/${id}`, data),
  remove: (id) => api.delete(`/locations/${id}`),
  assignUser: (userId, data) => api.put(`/users/${userId}/locations`, data)
};

// Vendors / Suppliers (Iter 44 Batch C)
export const vendorsAPI = {
  list: (params = {}) => api.get('/vendors', { params }),
  create: (data) => api.post('/vendors', data),
  update: (id, data) => api.put(`/vendors/${id}`, data),
  remove: (id) => api.delete(`/vendors/${id}`),
  purchaseOrders: (id) => api.get(`/vendors/${id}/purchase-orders`),
  tags: () => api.get('/vendors/tags'),
  scorecard: (id) => api.get(`/vendors/${id}/scorecard`),
  rate: (id, data) => api.post(`/vendors/${id}/ratings`, data),
  removeRating: (id, ratingId) => api.delete(`/vendors/${id}/ratings/${ratingId}`)
};

// AI agents (Settings → AI agents): keys, connectors, activity — and the approval page for Claude / ChatGPT connectors
export const agentsAPI = {
  saveSettings: (data) => api.put('/agents/settings', data),
  list: () => api.get('/agents'),
  users: () => api.get('/agents/users'),
  create: (data) => api.post('/agents', data),
  update: (id, data) => api.put(`/agents/${id}`, data),
  rotate: (id) => api.post(`/agents/${id}/rotate`),
  remove: (id) => api.delete(`/agents/${id}`),
  activity: (params = {}) => api.get('/agents/activity', { params }),
  request: (id) => api.get(`/oauth/requests/${id}`),
  approve: (id, data) => api.post(`/oauth/requests/${id}/approve`, data),
  deny: (id, data) => api.post(`/oauth/requests/${id}/deny`, data),
  // What an agent asked to do that waits for a person (the login it works as, or an admin)
  approvals: (status = 'waiting') => api.get('/agent-approvals', { params: { status } }),
  approval: (id) => api.get(`/agent-approvals/${id}`),
  approveAction: (id, data) => api.post(`/agent-approvals/${id}/approve`, data),
  declineAction: (id, data) => api.post(`/agent-approvals/${id}/decline`, data)
};

// Brands & trademarks (own brands, dealership / distribution brands)
export const brandsAPI = {
  list: (params = {}) => api.get('/brands', { params }),
  get: (id) => api.get(`/brands/${id}`),
  create: (data) => api.post('/brands', data),
  update: (id, data) => api.put(`/brands/${id}`, data),
  remove: (id) => api.delete(`/brands/${id}`),
  report: (params = {}) => api.get('/brands/report', { params }),
  trademarks: () => api.get('/brands/trademarks'),
  addTrademark: (brandId, data) => api.post(`/brands/${brandId}/trademarks`, data),
  updateTrademark: (id, data) => api.put(`/brands/trademarks/${id}`, data),
  removeTrademark: (id) => api.delete(`/brands/trademarks/${id}`),
  suggestItems: (id) => api.get(`/brands/${id}/suggest-items`),
  linkItems: (id, itemIds) => api.post(`/brands/${id}/items`, { item_ids: itemIds }),
  unlinkItem: (id, itemId) => api.delete(`/brands/${id}/items/${itemId}`)
};

// Purchase requests: ask vendors for quotes, compare, choose → PO
export const procurementAPI = {
  list: (params = {}) => api.get('/purchase-requests', { params }),
  get: (id) => api.get(`/purchase-requests/${id}`),
  create: (data) => api.post('/purchase-requests', data),
  addQuote: (id, data) => api.post(`/purchase-requests/${id}/quotes`, data),
  editQuote: (id, quoteId, data) => api.put(`/purchase-requests/${id}/quotes/${quoteId}`, data),
  removeQuote: (id, quoteId) => api.delete(`/purchase-requests/${id}/quotes/${quoteId}`),
  select: (id, data) => api.post(`/purchase-requests/${id}/select`, data),
  cancel: (id, reason) => api.post(`/purchase-requests/${id}/cancel`, { reason }),
  savings: (params = {}) => api.get('/purchase-requests/savings', { params }),
  settings: () => api.get('/procurement/settings'),
  saveSettings: (data) => api.put('/procurement/settings', data)
};

// HR: people, hiring, cover, exits, shifts
export const hrAPI = {
  overview: () => api.get('/hr/overview'),
  settings: () => api.get('/hr/settings'),
  saveSettings: (data) => api.put('/hr/settings', data),
  people: (params = {}) => api.get('/hr/people', { params }),
  updatePerson: (id, data) => api.put(`/hr/people/${id}`, data),
  openings: () => api.get('/hr/openings'),
  addOpening: (data) => api.post('/hr/openings', data),
  updateOpening: (id, data) => api.put(`/hr/openings/${id}`, data),
  candidates: (params = {}) => api.get('/hr/candidates', { params }),
  addCandidate: (data) => api.post('/hr/candidates', data),
  moveStage: (id, stage, note) => api.post(`/hr/candidates/${id}/stage`, { stage, note }),
  addInterview: (id, data) => api.post(`/hr/candidates/${id}/interviews`, data),
  interviewResult: (id, ivId, data) => api.put(`/hr/candidates/${id}/interviews/${ivId}`, data),
  hire: (id, data) => api.post(`/hr/candidates/${id}/hire`, data),
  covers: (params = {}) => api.get('/hr/covers', { params }),
  suggestCover: (params) => api.get('/hr/covers/suggest', { params }),
  addCover: (data) => api.post('/hr/covers', data),
  updateCover: (id, data) => api.put(`/hr/covers/${id}`, data),
  cancelCover: (id) => api.post(`/hr/covers/${id}/cancel`),
  askLeave: (data) => api.post('/hr/leave', data),
  takeBackLeave: (id) => api.post(`/hr/leave/${id}/take-back`),
  exits: (params = {}) => api.get('/hr/exits', { params }),
  addExit: (data) => api.post('/hr/exits', data),
  updateExit: (id, data) => api.put(`/hr/exits/${id}`, data),
  withdrawExit: (id) => api.post(`/hr/exits/${id}/withdraw`),
  completeExit: (id) => api.post(`/hr/exits/${id}/complete`),
  shifts: () => api.get('/hr/shifts'),
  addShift: (data) => api.post('/hr/shifts', data),
  updateShift: (id, data) => api.put(`/hr/shifts/${id}`, data),
  roster: (week) => api.get('/hr/roster', { params: { week } }),
  saveRoster: (entries) => api.put('/hr/roster', { entries }),
  copyWeek: (fromWeek, toWeek) => api.post('/hr/roster/copy', { from_week: fromWeek, to_week: toWeek })
};

// Payroll & benefits (HR → Pay & benefits) and My pay
export const payrollAPI = {
  overview: () => api.get('/payroll/overview'),
  settings: () => api.get('/payroll/settings'),
  saveSettings: (data) => api.put('/payroll/settings', data),
  people: (params = {}) => api.get('/payroll/people', { params }),
  person: (id) => api.get(`/payroll/people/${id}`),
  saveProfile: (id, data) => api.put(`/payroll/people/${id}`, data),
  setSalary: (id, data) => api.post(`/payroll/people/${id}/salary`, data),
  dropSalary: (id, from) => api.delete(`/payroll/people/${id}/salary/${from}`),
  preview: (data) => api.post('/payroll/preview', data),
  extras: (params = {}) => api.get('/payroll/extras', { params }),
  addExtra: (data) => api.post('/payroll/extras', data),
  bulkExtra: (data) => api.post('/payroll/extras/bulk', data),
  editExtra: (id, data) => api.put(`/payroll/extras/${id}`, data),
  approveExtra: (id) => api.post(`/payroll/extras/${id}/approve`),
  approveAll: (month) => api.post('/payroll/extras/approve-all', null, { params: { month } }),
  rejectExtra: (id, reason) => api.post(`/payroll/extras/${id}/reject`, { reason }),
  deleteExtra: (id) => api.delete(`/payroll/extras/${id}`),
  advances: (params = {}) => api.get('/payroll/advances', { params }),
  addAdvance: (data) => api.post('/payroll/advances', data),
  editAdvance: (id, data) => api.put(`/payroll/advances/${id}`, data),
  rules: () => api.get('/payroll/commission/rules'),
  addRule: (data) => api.post('/payroll/commission/rules', data),
  editRule: (id, data) => api.put(`/payroll/commission/rules/${id}`, data),
  deleteRule: (id) => api.delete(`/payroll/commission/rules/${id}`),
  commission: (month) => api.get('/payroll/commission', { params: { month } }),
  approveCommission: (data) => api.post('/payroll/commission/approve', data),
  credit: (projectId, userId) => api.put(`/payroll/commission/credit/${projectId}`, { user_id: userId || null }),
  run: (month, optional = false) => api.get(`/payroll/runs/${month}`, { params: optional ? { optional: true } : {} }),
  createRun: (month) => api.post('/payroll/runs', { month }),
  editLine: (month, userId, data) => api.put(`/payroll/runs/${month}/lines/${userId}`, data),
  recalc: (month) => api.post(`/payroll/runs/${month}/recalculate`),
  deleteRun: (month) => api.delete(`/payroll/runs/${month}`),
  approveRun: (month) => api.post(`/payroll/runs/${month}/approve`),
  reopenRun: (month) => api.post(`/payroll/runs/${month}/reopen`),
  markPaid: (month, data) => api.post(`/payroll/runs/${month}/paid`, data),
  release: (month, userId, data) => api.post(`/payroll/runs/${month}/release/${userId}`, data),
  deposit: (month, data) => api.post(`/payroll/runs/${month}/deposit`, data),
  exportFile: (month, kind) => api.get(`/payroll/runs/${month}/export/${kind}`, { responseType: 'blob' }),
  payslip: (month, userId) => api.get(`/payroll/runs/${month}/payslip/${userId}`, { responseType: 'blob' }),
  policies: () => api.get('/payroll/insurance'),
  addPolicy: (data) => api.post('/payroll/insurance', data),
  editPolicy: (id, data) => api.put(`/payroll/insurance/${id}`, data),
  deletePolicy: (id) => api.delete(`/payroll/insurance/${id}`),
  addMember: (id, data) => api.post(`/payroll/insurance/${id}/members`, data),
  editMember: (id, memberId, data) => api.put(`/payroll/insurance/${id}/members/${memberId}`, data),
  addClaim: (id, data) => api.post(`/payroll/insurance/${id}/claims`, data),
  editClaim: (id, claimId, data) => api.put(`/payroll/insurance/${id}/claims/${claimId}`, data),
  me: () => api.get('/payroll/me'),
  myPayslip: (month) => api.get(`/payroll/me/payslip/${month}`, { responseType: 'blob' })
};

// Help desk (internal support)
export const helpdeskAPI = {
  settings: () => api.get('/helpdesk/settings'),
  saveSettings: (data) => api.put('/helpdesk/settings', data),
  summary: () => api.get('/helpdesk/summary'),
  list: (params = {}) => api.get('/helpdesk/tickets', { params }),
  get: (id) => api.get(`/helpdesk/tickets/${id}`),
  create: (data) => api.post('/helpdesk/tickets', data),
  reply: (id, data) => api.post(`/helpdesk/tickets/${id}/reply`, data),
  status: (id, status, note) => api.post(`/helpdesk/tickets/${id}/status`, { status, note }),
  assign: (id, userId) => api.post(`/helpdesk/tickets/${id}/assign`, { user_id: userId || null }),
  edit: (id, data) => api.put(`/helpdesk/tickets/${id}`, data),
  rate: (id, rating, note) => api.post(`/helpdesk/tickets/${id}/rate`, { rating, note }),
  report: (days = 90) => api.get('/helpdesk/report', { params: { days } })
};

// Company loans
export const loansAPI = {
  list: (params = {}) => api.get('/loans', { params }),
  get: (id) => api.get(`/loans/${id}`),
  create: (data) => api.post('/loans', data),
  update: (id, data) => api.put(`/loans/${id}`, data),
  remove: (id) => api.delete(`/loans/${id}`),
  emiPreview: (data) => api.post('/loans/emi-preview', data),
  addPayment: (id, data) => api.post(`/loans/${id}/payments`, data),
  removePayment: (id, paymentId) => api.delete(`/loans/${id}/payments/${paymentId}`),
  close: (id, data) => api.post(`/loans/${id}/close`, data)
};

// Event calendar
export const calendarAPI = {
  range: (start, end, sources) => api.get('/calendar', { params: { start, end, ...(sources ? { sources } : {}) } }),
  people: () => api.get('/calendar/people'),
  add: (data) => api.post('/calendar/events', data),
  update: (id, data) => api.put(`/calendar/events/${id}`, data),
  remove: (id) => api.delete(`/calendar/events/${id}`)
};

// The owner's pages: each branch, each person, each day (backend/routes/owner_reports.py)
export const ownerAPI = {
  branches: (params = {}) => api.get('/branch-profit', { params }),
  team: (params = {}) => api.get('/performance', { params }),
  person: (id, params = {}) => api.get(`/performance/${id}`, { params }),
  day: (date) => api.get('/daily-summary', { params: date ? { date } : {} }),
  dayAgain: (date) => api.post(`/daily-summary/${date}/again`),
  daySettings: (data) => api.put('/daily-summary/settings', data)
};

// Employee Performance manual scores (Iter 44 Batch C)
export const employeeScoresAPI = {
  list: (params = {}) => api.get('/employee-scores', { params }),
  create: (data) => api.post('/employee-scores', data)
};

// Labour & Subcontractor / Internal Teams (Iter 46 Change 1)
export const partnersAPI = {
  list: (params = {}) => api.get('/partners', { params }),
  create: (data) => api.post('/partners', data),
  get: (id) => api.get(`/partners/${id}`),
  update: (id, data) => api.put(`/partners/${id}`, data),
  addRateCard: (id, data) => api.post(`/partners/${id}/rate-card`, data),
  editRateCard: (id, data) => api.put(`/partners/${id}/rate-card`, data),
  remove: (id, reason) => api.delete(`/partners/${id}`, { data: { reason } }),
  projectScope: (projectId) => api.get(`/partners/project-scope/${projectId}`),
  assignmentsByProject: (projectId) => api.get(`/partners/assignments/by-project/${projectId}`),
  createAssignment: (partnerId, data) => api.post(`/partners/${partnerId}/assignments`, data),
  updateAssignment: (id, data) => api.put(`/partners/assignments/${id}`, data),
  releaseRetention: (id, data = {}) => api.post(`/partners/assignments/${id}/release-retention`, data),   // { mode, reference, date }
  voidPayment: (id, reason) => api.post(`/partners/payments/${id}/void`, { reason }),
  recordPayment: (partnerId, data) => api.post(`/partners/${partnerId}/payments`, data),
  tags: {
    list: () => api.get('/partners/tags/all'),
    create: (tag) => api.post('/partners/tags', { tag }),
    rename: (id, tag) => api.put(`/partners/tags/${id}`, { tag }),
    remove: (id) => api.delete(`/partners/tags/${id}`)
  }
};

// Ecommerce marketplaces (Iter 46 Change 2)
// Public website (sensoper.in / shop.sensoper.in): leads, shop, pop-ups, settings and customer logins
export const websiteAPI = {
  summary: () => api.get('/website/summary'),
  leads: {
    list: (params = {}) => api.get('/website/leads', { params }),
    get: (id) => api.get(`/website/leads/${id}`),
    update: (id, data) => api.put(`/website/leads/${id}`, data),
    remove: (id) => api.delete(`/website/leads/${id}`),
  },
  popups: {
    list: () => api.get('/website/popups'),
    create: (data) => api.post('/website/popups', data),
    update: (id, data) => api.put(`/website/popups/${id}`, data),
    remove: (id) => api.delete(`/website/popups/${id}`),
  },
  settings: { get: () => api.get('/website/settings'), save: (data) => api.put('/website/settings', data) },
  shop: {
    list: () => api.get('/website/shop/products'),
    add: (data) => api.post('/website/shop/products', data),
    update: (id, data) => api.put(`/website/shop/products/${id}`, data),
    remove: (id) => api.delete(`/website/shop/products/${id}`),
  },
  testimonials: {
    list: () => api.get('/website/testimonials'),
    create: (data) => api.post('/website/testimonials', data),
    update: (id, data) => api.put(`/website/testimonials/${id}`, data),
    remove: (id) => api.delete(`/website/testimonials/${id}`),
    // up to 100 MB — no time limit; onProgress(0–100) as it goes up
    uploadVideo: (file, onProgress) => {
      const formData = new FormData();
      formData.append('file', file);
      return api.post('/website/testimonials/video', formData, {
        headers: { 'Content-Type': undefined }, timeout: 0,
        onUploadProgress: (e) => { if (onProgress && e.total) onProgress(Math.round((e.loaded / e.total) * 100)); },
      });
    },
  },
  stores: {
    list: () => api.get('/website/stores'),
    save: (locationId, data) => api.put(`/website/stores/${locationId}`, data),
  },
  accounts: {
    list: (params = {}) => api.get('/client-accounts', { params }),
    create: (data) => api.post('/client-accounts', data),
    update: (id, data) => api.put(`/client-accounts/${id}`, data),
    resetPassword: (id) => api.post(`/client-accounts/${id}/reset-password`),
    remove: (id) => api.delete(`/client-accounts/${id}`),
  },
  projectLogin: { get: (projectId) => api.get(`/projects/${projectId}/client-login`), create: (projectId) => api.post(`/projects/${projectId}/client-login`) }
};

export const ecommerceAPI = {
  platforms: {
    list: () => api.get('/ecommerce/platforms'),
    create: (data) => api.post('/ecommerce/platforms', data),
    update: (id, data) => api.put(`/ecommerce/platforms/${id}`, data),
    remove: (id) => api.delete(`/ecommerce/platforms/${id}`)
  },
  listings: {
    list: (params = {}) => api.get('/ecommerce/listings', { params }),
    create: (data) => api.post('/ecommerce/listings', data),
    update: (id, data) => api.put(`/ecommerce/listings/${id}`, data),
    bulkStatus: (data) => api.post('/ecommerce/listings/bulk-status', data),
    remove: (id) => api.delete(`/ecommerce/listings/${id}`)
  },
  orders: {
    list: (params = {}) => api.get('/ecommerce/orders', { params }),
    create: (data) => api.post('/ecommerce/orders', data),
    update: (id, data) => api.put(`/ecommerce/orders/${id}`, data),
    remove: (id) => api.delete(`/ecommerce/orders/${id}`),
    importPreview: (platformId, file) => {
      const fd = new FormData();
      fd.append('file', file);
      return api.post(`/ecommerce/orders/import-preview?platform_id=${platformId}`, fd, { headers: { 'Content-Type': 'multipart/form-data' } });
    },
    importCommit: (data) => api.post('/ecommerce/orders/import-commit', data)
  },
  reconciliation: (params = {}) => api.get('/ecommerce/reconciliation', { params }),
  products: {
    list: (params = {}) => api.get('/ecommerce/products', { params }),
    create: (data) => api.post('/ecommerce/products', data),
    upsertListing: (itemId, platformId, data) => api.put(`/ecommerce/products/${itemId}/platforms/${platformId}`, data),
    delist: (itemId) => api.delete(`/ecommerce/products/${itemId}`)
  }
};

// Customer Support (Iter 47) — AMC support tickets
export const supportAPI = {
  slaConfig: {
    get: () => api.get('/support/sla-config'),
    update: (data) => api.put('/support/sla-config', data)
  },
  tickets: {
    list: (params = {}) => api.get('/support/tickets', { params }),
    get: (id) => api.get(`/support/tickets/${id}`),
    create: (data) => api.post('/support/tickets', data),
    update: (id, data) => api.put(`/support/tickets/${id}`, data),
    transitionStatus: (id, data) => api.post(`/support/tickets/${id}/status`, data),
    close: (id, data) => api.post(`/support/tickets/${id}/close`, data)
  },
  dashboard: () => api.get('/support/dashboard')
};

// Hard delete (Iter 47) — admin only
export const hardDeleteAPI = {
  sale: (id, data) => api.delete(`/hard-delete/sale/${id}`, { data }),
  purchaseOrder: (id, data) => api.delete(`/hard-delete/purchase-order/${id}`, { data }),
  delivery: (id, data) => api.delete(`/hard-delete/delivery/${id}`, { data })
};

export default api;
// Attendance — check in / out with time + GPS
export const attendanceAPI = {
  today: () => api.get('/attendance/me/today'),
  checkIn: (body) => api.post('/attendance/check-in', body),
  checkOut: (body) => api.post('/attendance/check-out', body),
  myMonth: (month) => api.get('/attendance/me', { params: { month } }),
  team: (date) => api.get('/attendance/team', { params: { date } }),
  register: (month) => api.get('/attendance/register', { params: { month } }),
  correct: (id, body) => api.put(`/attendance/${id}`, body),
  addMissed: (body) => api.post('/attendance/manual', body)
};

// Location-wise organisation structure (admins)
export const orgAPI = {
  structure: () => api.get('/org-structure')
};

// Customer dashboard — staff side (share link per project, offers)
export const customerDashboardAPI = {
  getLink: (projectId) => api.get(`/projects/${projectId}/portal-link`),
  createLink: (projectId) => api.post(`/projects/${projectId}/portal-link`),
  revokeLink: (projectId) => api.delete(`/projects/${projectId}/portal-link`),
  offers: () => api.get('/customer-offers'),
  createOffer: (body) => api.post('/customer-offers', body),
  updateOffer: (id, body) => api.put(`/customer-offers/${id}`, body),
  deleteOffer: (id) => api.delete(`/customer-offers/${id}`),
  interests: () => api.get('/customer-offers/interests'),
  markInterest: (id) => api.put(`/customer-offers/interests/${id}`)
};

// Customer dashboard — the customer's own page (no staff login; session cookie scoped to the link)
const portalHttp = axios.create({ baseURL: `${API_URL}/api/portal`, withCredentials: true, headers: { 'Content-Type': 'application/json' } });
export const portalAPI = {
  hello: (token) => portalHttp.get(`/${token}/hello`),
  verify: (token, phone) => portalHttp.post(`/${token}/verify`, { phone }),
  dashboard: (token) => portalHttp.get(`/${token}/dashboard`),
  raiseTicket: (token, body) => portalHttp.post(`/${token}/tickets`, body),
  interested: (token, offerId) => portalHttp.post(`/${token}/offers/${offerId}/interest`),
  logout: (token) => portalHttp.post(`/${token}/logout`)
};

// Investors — admin side (staff session, admins only)
export const investorsAPI = {
  meta: () => api.get('/investors/meta'),
  overview: () => api.get('/investors/overview'),
  business: (months = 12) => api.get('/investors/business', { params: { months } }),
  create: (body) => api.post('/investors', body),
  update: (id, body) => api.put(`/investors/${id}`, body),
  remove: (id) => api.delete(`/investors/${id}`),
  ledger: (id) => api.get(`/investors/${id}/ledger`),
  addEntry: (id, body) => api.post(`/investors/${id}/ledger`, body),
  removeEntry: (id, entryId) => api.delete(`/investors/${id}/ledger/${entryId}`),
  preview: (id, months = 12) => api.get(`/investors/${id}/preview`, { params: { months } }),
  activity: (id) => api.get(`/investors/${id}/activity`)
};

// Investor's own session — a separate cookie that only works under /api/investor
const investorHttp = axios.create({ baseURL: `${API_URL}/api/investor`, withCredentials: true, headers: { 'Content-Type': 'application/json' } });
export const investorPortalAPI = {
  login: (email, password) => investorHttp.post('/auth/login', { email, password }),
  logout: () => investorHttp.post('/auth/logout'),
  me: () => investorHttp.get('/me'),
  changePassword: (current_password, new_password) => investorHttp.post('/auth/change-password', { current_password, new_password }),
  dashboard: (months = 12) => investorHttp.get('/dashboard', { params: { months } })
};

// Leads (CRM) — every enquiry, follow-ups and calls (backend/crm.py)
export const crmAPI = {
  meta: () => api.get('/crm/meta'),
  list: (params = {}) => api.get('/crm/leads', { params }),
  get: (id) => api.get(`/crm/leads/${id}`),
  create: (data) => api.post('/crm/leads', data),
  update: (id, data) => api.put(`/crm/leads/${id}`, data),
  log: (id, data) => api.post(`/crm/leads/${id}/activity`, data),
  spread: (data) => api.post('/crm/follow-ups/spread', data),
  rules: (data) => api.put('/crm/follow-ups/rules', data),
  remove: (id) => api.delete(`/crm/leads/${id}`)
};

// Material quotations (backend/material_quotes.py)
export const quotesAPI = {
  list: (params = {}) => api.get('/material-quotes', { params }),
  items: (params = {}) => api.get('/material-quotes/items', { params }),
  defaults: () => api.get('/material-quotes/defaults'),
  customers: (q) => api.get('/material-quotes/customers', { params: { q } }),
  get: (id) => api.get(`/material-quotes/${id}`),
  create: (data) => api.post('/material-quotes', data),
  update: (id, data) => api.put(`/material-quotes/${id}`, data),
  setStatus: (id, status, reason = '', extra = {}) => api.post(`/material-quotes/${id}/status`, { status, reason, ...extra }),
  duplicate: (id) => api.post(`/material-quotes/${id}/duplicate`),
  remove: (id) => api.delete(`/material-quotes/${id}`)
};

// One search for Ctrl+K: leads, quotations, projects and stock
export const searchAPI = { search: (q) => api.get('/search', { params: { q } }) };

// Odoo sync, one way (backend/odoo_sync.py). The API key goes in, never comes back.
export const odooAPI = {
  settings: () => api.get('/odoo/settings'),
  saveSettings: (data) => api.put('/odoo/settings', data),
  connect: (data) => api.put('/odoo/connection', data),
  forgetKey: () => api.delete('/odoo/connection'),
  test: () => api.post('/odoo/test'),
  saveSync: (name, data) => api.put(`/odoo/syncs/${name}`, data),
  run: (name, full = false) => api.post(`/odoo/syncs/${encodeURIComponent(name)}/run`, null, { params: full ? { full: true } : {} }),
  preview: (name) => api.post(`/odoo/syncs/${encodeURIComponent(name)}/preview`),
  runs: () => api.get('/odoo/runs'),
  runStatus: (id) => api.get(`/odoo/runs/${id}`),
  fields: (model) => api.get('/odoo/fields', { params: { model } }),
  models: (q) => api.get('/odoo/models', { params: { q } }),
  lookups: () => api.get('/odoo/lookups'),
  addTable: (data) => api.post('/odoo/tables', data),
  editTable: (key, data) => api.put(`/odoo/tables/${key}`, data),
  removeTable: (key) => api.delete(`/odoo/tables/${key}`),
  data: (key, params = {}) => api.get(`/odoo/data/${key}`, { params }),
  catalog: () => api.get('/odoo/catalog'),
  addTables: (models) => api.post('/odoo/tables/bulk', { models })
};
