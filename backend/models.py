"""The shapes of the requests the main routes accept."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, EmailStr, Field



# ================== MODELS ==================

class UserCreate(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: Literal["admin", "manager", "staff"] = "staff"
    phone: Optional[str] = None
    daily_report_required: Optional[bool] = None
    location_ids: Optional[List[str]] = None
    default_location_id: Optional[str] = None


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class CustomerDetails(BaseModel):
    name: str
    phone: str
    address: str
    email: Optional[str] = None
    gstin: Optional[str] = None      # printed on the GST invoice; decides CGST+SGST or IGST


class LocationDetails(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    address: Optional[str] = None
    site_location_words: Optional[str] = None   # legacy What3words address (no longer collected or shown)
    pincode: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    discom_id: Optional[str] = None


class ElectricalDetails(BaseModel):
    sanction_load_kw: float
    connected_load_kw: float
    monthly_consumption_units: float
    eb_tariff: float
    service_type: Optional[str] = None
    connection_phase: Optional[str] = None       # Iter 41 Change 1 — Single/Three Phase
    _prefilled: Optional[dict] = None             # {eb_tariff: bool, service_type: bool}

    model_config = {"extra": "allow"}             # forward-compat for future fields


class SolarSystemInputs(BaseModel):
    system_type: str = "on-grid"
    inverter_model: Optional[str] = None
    panel_wattage: Optional[int] = 540
    battery_required: bool = False
    battery_capacity_ah: Optional[int] = None


class MountingStructure(BaseModel):
    roof_type: str  # Free text field (e.g., "RCC Flat Roof", "Metal Sheet", "Terrace with slope")
    tilt_angle: int
    structure_type: str


class AdditionalInputs(BaseModel):
    cable_length_meters: float
    inverter_to_panel_distance: float
    installation_complexity: str = "simple"
    shadow_analysis_notes: Optional[str] = None
    cable_length_unit: Optional[str] = "m"          # Iter 41 Change 1 — user-facing unit
    inverter_to_panel_unit: Optional[str] = "m"

    model_config = {"extra": "allow"}


class SelectedItem(BaseModel):
    inventory_item_id: Optional[str] = None
    name: str
    category: str
    unit_price: float
    gst_percentage: Optional[float] = None   # Iter 52: no blanket default — must be set per item
    quantity: float = 1                      # cable by the metre can be 12.5
    margin_percentage: Optional[float] = None
    # Iter 55 — ad-hoc (not-yet-in-inventory) lines carry their own details until promoted
    line_id: Optional[str] = None
    is_adhoc: bool = False
    description: Optional[str] = None
    specification: Optional[str] = None
    hsn_code: Optional[str] = None
    supplier_hint: Optional[str] = None
    promoted: bool = False
    promoted_inventory_item_id: Optional[str] = None
    sku_code: Optional[str] = None


class ManualCost(BaseModel):
    description: str
    amount: float
    gst_pct: Optional[float] = None
    margin_pct: Optional[float] = None


class ProjectCreate(BaseModel):
    customer: CustomerDetails
    location: LocationDetails
    electrical: ElectricalDetails
    solar_system: SolarSystemInputs
    mounting: MountingStructure
    additional: AdditionalInputs
    selected_items: List[SelectedItem] = []
    manual_costs: List[ManualCost] = []
    site_images: List[str] = []
    drive_folder_name: Optional[str] = None
    drive_folder_link: Optional[str] = None
    drive_folder_id: Optional[str] = None
    site_photos: Optional[Dict[str, List[Any]]] = None   # checklist slot → photos (see site_photos.py)
    project_date: Optional[str] = None   # YYYY-MM-DD — the day the project was taken up (defaults to today, IST)
    site_measurements: Optional[dict] = None
    custom_fields: Optional[dict] = None
    solar_report: Optional[dict] = None
    calculation_snapshot: Optional[dict] = None
    terms_id: Optional[str] = None
    invoice_terms_id: Optional[str] = None   # Iter 53: per-project invoice T&C template
    notes: Optional[str] = None
    reference_project_id: Optional[str] = None
    installation_date: Optional[str] = None
    commissioning_date: Optional[str] = None


class ProjectUpdate(BaseModel):
    customer: Optional[CustomerDetails] = None
    location: Optional[LocationDetails] = None
    electrical: Optional[ElectricalDetails] = None
    solar_system: Optional[SolarSystemInputs] = None
    mounting: Optional[MountingStructure] = None
    additional: Optional[AdditionalInputs] = None
    selected_items: Optional[List[SelectedItem]] = None
    manual_costs: Optional[List[ManualCost]] = None
    site_images: Optional[List[str]] = None
    drive_folder_name: Optional[str] = None
    drive_folder_link: Optional[str] = None
    drive_folder_id: Optional[str] = None
    site_photos: Optional[Dict[str, List[Any]]] = None   # checklist slot → photos (see site_photos.py)
    project_date: Optional[str] = None   # YYYY-MM-DD — the day the project was taken up (defaults to today, IST)
    site_measurements: Optional[dict] = None
    custom_fields: Optional[dict] = None
    solar_report: Optional[dict] = None
    calculation_snapshot: Optional[dict] = None
    terms_id: Optional[str] = None
    invoice_terms_id: Optional[str] = None   # Iter 53: per-project invoice T&C template
    notes: Optional[str] = None
    reference_project_id: Optional[str] = None
    installation_date: Optional[str] = None
    commissioning_date: Optional[str] = None
    subsidy_paid_to: Optional[Literal["customer", "company"]] = None      # who the scheme pays (PM Surya Ghar: the customer; pump schemes: us)
    location_id: Optional[str] = None    # the branch it counts for (managers)
    status: Optional[str] = None         # ignored: the status changes through submit / approve / reject / complete / status


class ProjectNoteAppend(BaseModel):
    text: str


# ================== NEW MODELS FOR ENTERPRISE FEATURES ==================

class TermsConditionsCreate(BaseModel):
    title: str
    content: str  # HTML content
    language: str = "en"
    category: str = "quotation"  # quotation | invoice | amc


class TermsConditionsUpdate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    is_active: Optional[bool] = None
    language: Optional[str] = None
    category: Optional[str] = None


class InventoryItemCreate(BaseModel):
    name: str
    sku_code: str
    category: str
    zone: Optional[str] = None
    aisle: Optional[str] = None
    shelf: Optional[str] = None
    rack: Optional[str] = None
    bin_location: Optional[str] = None
    quantity: float                          # cable is sold by the metre: 12.5 is a quantity
    unit_price: float                        # what it costs us, before GST
    supplier: Optional[str] = None
    gst_percentage: Optional[float] = None   # Iter 52: no blanket default — must be set per item
    hsn_code: Optional[str] = None
    reorder_level: float = 0                 # warn at or below this many; 0 = no warning
    is_service: bool = False                 # labour, freight … never in stock
    image_url: Optional[str] = None
    margin_pct: Optional[float] = None   # Iter 52: None = missing (flagged), never defaulted
    active: bool = True
    qc_checklist: list = []
    procurement_date: Optional[str] = None
    addon_group: Optional[str] = None                # Iter 44 Change 3 — links to addon_groups collection
    location_id: Optional[str] = None
    specs: Dict[str, Any] = {}                        # Iter 45 — electrical specs (wattage_w, voc, rated_kw, ...) for calculator use
    photos: List[str] = []                            # uploaded pictures (storage paths); the first is the main one
    brand_id: Optional[str] = None                    # Brands page (own / dealership / distribution brand)


class InventoryItemUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    zone: Optional[str] = None
    aisle: Optional[str] = None
    shelf: Optional[str] = None
    rack: Optional[str] = None
    bin_location: Optional[str] = None
    quantity: Optional[float] = None
    quantity_was: Optional[float] = None              # what the form showed when it opened: only the difference is applied
    quantity_reason: Optional[str] = None
    unit_price: Optional[float] = None
    supplier: Optional[str] = None
    gst_percentage: Optional[float] = None
    hsn_code: Optional[str] = None
    reorder_level: Optional[float] = None
    is_service: Optional[bool] = None
    image_url: Optional[str] = None
    margin_pct: Optional[float] = None
    active: Optional[bool] = None
    qc_checklist: Optional[list] = None
    procurement_date: Optional[str] = None
    addon_group: Optional[str] = None                # Iter 44 Change 3
    location_id: Optional[str] = None
    specs: Optional[Dict[str, Any]] = None            # Iter 45
    photos: Optional[List[str]] = None
    brand_id: Optional[str] = None                    # "" removes the brand


class InventoryCategoryCreate(BaseModel):
    name: str
    slug: str
    description: Optional[str] = None


class DeletionRequestCreate(BaseModel):
    reason: str


# ================== MATERIAL KIT MODELS ==================

class MaterialKitLine(BaseModel):
    inventory_item_id: Optional[str] = None
    name: str
    category: Optional[str] = None
    quantity: float = Field(default=1, gt=0, le=1_000_000)
    qty_formula: Optional[str] = None   # e.g. "1 per kW", "1 fixed"
    notes: Optional[str] = None


class MaterialKitCreate(BaseModel):
    name: str
    category: Optional[str] = None          # Iter 58 — kit_categories slug (legacy kits: same as system_type)
    system_type: Optional[str] = None       # only for calculator-driven categories (on-grid/off-grid/hybrid/solar-pump)
    capacity_kw: float = 0
    capacity_min_kw: Optional[float] = None
    capacity_max_kw: Optional[float] = None
    size_value: Optional[float] = None       # Iter 59 — size on the category's slab axis for product kits (e.g. 4 cameras)
    description: Optional[str] = None
    lines: List[MaterialKitLine] = []
    active: bool = True


class MaterialKitUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    system_type: Optional[str] = None
    capacity_kw: Optional[float] = None
    capacity_min_kw: Optional[float] = None
    capacity_max_kw: Optional[float] = None
    size_value: Optional[float] = None
    description: Optional[str] = None
    lines: Optional[List[MaterialKitLine]] = None
    active: Optional[bool] = None


# ================== COMPANY PROFILE MODELS ==================

class BankDetails(BaseModel):
    account_name: Optional[str] = None
    account_number: Optional[str] = None
    ifsc_code: Optional[str] = None
    bank_name: Optional[str] = None
    branch: Optional[str] = None
    upi_id: Optional[str] = None


class FinancingOption(BaseModel):
    title: str
    description: Optional[str] = None


class CompanyProfileCreate(BaseModel):
    company_name: str
    tagline: Optional[str] = None
    logo_url: Optional[str] = None
    primary_color: str = "#4ADE40"
    secondary_color: str = "#2D9BF0"
    address: str
    phone: str
    email: EmailStr
    website: Optional[str] = None
    gst_number: Optional[str] = None
    pan_number: Optional[str] = None
    state: Optional[str] = None
    location_id: Optional[str] = None
    bank_details: Optional[BankDetails] = None
    authorized_signatory: Optional[str] = None
    designation: Optional[str] = None
    founded_year: Optional[int] = None
    certifications: List[str] = []
    warranty_headline: Optional[str] = None
    financing_options: List[FinancingOption] = []
    sales_contact_phone: Optional[str] = None


class CompanyProfileUpdate(BaseModel):
    company_name: Optional[str] = None
    tagline: Optional[str] = None
    logo_url: Optional[str] = None
    primary_color: Optional[str] = None
    secondary_color: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    website: Optional[str] = None
    gst_number: Optional[str] = None
    pan_number: Optional[str] = None
    state: Optional[str] = None
    location_id: Optional[str] = None
    bank_details: Optional[BankDetails] = None
    authorized_signatory: Optional[str] = None
    designation: Optional[str] = None
    is_active: Optional[bool] = None
    founded_year: Optional[int] = None
    certifications: Optional[List[str]] = None
    warranty_headline: Optional[str] = None
    financing_options: Optional[List[FinancingOption]] = None
    sales_contact_phone: Optional[str] = None


# ================== FORM TABS (Dynamic Form Engine) MODELS ==================

class FormFieldDefinition(BaseModel):
    name: str
    label: str
    type: str  # text, number, select, textarea, checkbox, date
    required: bool = False
    placeholder: str = ""
    options: List[str] = []


class FormTabCreate(BaseModel):
    name: str
    fields: List[FormFieldDefinition]
    roles_visible: List[str] = ["admin", "manager", "staff"]


class FormTabUpdate(BaseModel):
    name: Optional[str] = None
    fields: Optional[List[FormFieldDefinition]] = None
    roles_visible: Optional[List[str]] = None
    active: Optional[bool] = None


# ================== DAILY UPDATE & PAYMENT MODELS ==================

class DailyUpdateCreate(BaseModel):
    project_id: str
    update_type: str  # progress, material, payment, installation, om
    data: dict


class DailyUpdateUpdate(BaseModel):
    data: Optional[dict] = None
    update_type: Optional[str] = None


class PaymentCreate(BaseModel):
    project_id: str
    amount: float
    payment_method: str  # cash, upi, bank, card, cheque
    notes: str = ""
    paid_on: Optional[str] = None      # the day it was paid; today when left out
    reference: str = ""                # UTR / cheque / receipt number
    payer: str = "customer"            # customer | subsidy (schemes that pay the company)
    anyway: bool = False               # it looks like one that is entered already, and it is another one (twice.py)


class PaymentVoid(BaseModel):
    reason: str = ""


class MaterialUsageCreate(BaseModel):
    project_id: str
    item_name: str
    estimated_qty: float
    actual_qty: float
    wastage: float = 0
    notes: str = ""


# ================== ALERT & THRESHOLD MODELS ==================

class ThresholdUpdate(BaseModel):
    min_margin_pct: Optional[float] = None
    max_material_variance_pct: Optional[float] = None
    payment_delay_days: Optional[int] = None
    max_project_duration_days: Optional[int] = None
    underpriced_margin_pct: Optional[float] = None


# ================== OPERATIONAL MODULE MODELS ==================

class CustomerCreditCreate(BaseModel):
    customer_name: str
    customer_phone: str = ""
    invoice_ref: str = ""
    total_amount: float             # checked in create_credit (above 0), with a clear message
    bill_date: str = ""             # today when left out
    due_date: str = ""
    notes: str = ""
    anyway: bool = False


class CreditPaymentCreate(BaseModel):
    credit_id: str
    amount: float                   # checked in pay_credit (above 0, not more than due)
    payment_method: str = "cash"
    notes: str = ""
    reference: str = ""
    paid_on: Optional[str] = None
    anyway: bool = False


class PurchaseOrderCreate(BaseModel):
    supplier_name: str = ""         # filled from the chosen vendor (vendor_id); an exact vendor name still works for older callers
    supplier_contact: str = ""
    items: list  # [{name, qty, unit_price, gst_pct?, price_includes_gst?, inventory_item_id?, sku_code?, service?}]
    expected_delivery: str = ""
    notes: str = ""
    location_id: Optional[str] = None
    po_number: Optional[str] = None   # Iter 58 — manual override; blank = auto-generated
    vendor_id: Optional[str] = None
    skip_reason: Optional[str] = None  # why an admin buys without comparing vendor quotes
    bill_number: Optional[str] = None  # on the supplier's bill; one bill is entered once
    project_id: Optional[str] = None   # bought for one project's site: its services count in that project's cost
    same_as: Optional[str] = None      # the Odoo order that is this same purchase: counted once
    anyway: bool = False               # it looks like one that is entered already, and it is another one


class InboundEditLine(BaseModel):
    inventory_item_id: str
    qty_received: float
    notes: Optional[str] = None


class InboundEditRequest(BaseModel):
    lines: List[InboundEditLine] = Field(..., min_items=1)
    storage_location: Optional[str] = None


class DeliveryOutboundCreate(BaseModel):
    project_id: str = ""
    customer_name: str
    customer_address: str = ""
    customer_contact: str = ""
    items: list  # [{name, qty, inventory_item_id?}]
    take_stock: Optional[bool] = None   # take the goods out of stock (yes unless they were already sold and billed)
    allow_short: bool = False           # send more than the stock shows (admin/manager)
    transporter_name: str = ""
    vehicle_number: str = ""
    driver_contact: str = ""
    dispatch_date: str = ""
    delivery_date: str = ""
    distance_km: float = 0
    notes: str = ""


class DeliveryOutboundEdit(BaseModel):
    items: Optional[list] = None
    transporter_name: Optional[str] = None
    vehicle_number: Optional[str] = None
    driver_contact: Optional[str] = None
    dispatch_date: Optional[str] = None
    delivery_date: Optional[str] = None
    notes: Optional[str] = None
    confirm_reconciliation_impact: bool = False
    admin_reason: Optional[str] = None
    allow_short: bool = False


class BrandReturnCreate(BaseModel):
    project_id: str = ""
    supplier_name: str = ""
    item_name: str
    quantity: float
    reason: str  # damage, excess, defect, wrong_item, warranty
    notes: str = ""
    inventory_item_id: Optional[str] = None
    from_stock: bool = False        # the goods are on our shelf: take them out of stock now


class AuditCreate(BaseModel):
    title: str
    project_id: str = ""
    auditor_name: str
    deadline: str = ""
    checklist: list  # [{item, status, notes}]
    notes: str = ""
