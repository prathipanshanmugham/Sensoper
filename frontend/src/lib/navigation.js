/**
 * One map of the whole app: menu sections and the plain-language help shown by the "Help" button on every screen.
 *
 *  module  — the page's key in Settings → Permissions (backend/access_policy.py); the item shows when the
 *            role may "view" it (admins see everything)
 *  action  — an extra action the item needs (New project needs "create")
 *  badge   — key in /dashboard/stats used for the red count bubble
 *  help    — { what, steps[], tip }  shown in the Help panel
 */
import {
  Home, CalendarCheck, NotebookPen, Activity, ClipboardList, FolderPlus, FolderKanban, ClipboardCheck, ShoppingCart,
  ShoppingBag, RefreshCw, Package, Boxes, PackageOpen, Truck, Undo2, Store, Tags, HardHat, Users, Wrench,
  CreditCard, AlertTriangle, BarChart3, MapPin, Building2, UserCog, Shield, Map, SlidersHorizontal, ScrollText,
  Layers, History, KeyRound, LockKeyhole, FileText, UserRound, Clock, Network, Gift, Landmark,
  LifeBuoy, CalendarDays, BadgeCheck, IdCard, HandCoins, Bot, Wallet, Banknote, MessageCircleQuestion, Globe, Contact, FileSpreadsheet, CloudDownload,
  Sun, PieChart,
} from 'lucide-react';

// Every page, with its help. The menu itself is NAV_SECTIONS below: the same pages grouped by the job they're for.
const RAW_SECTIONS = [
  {
    id: 'home', label: 'Home', items: [
      {
        href: '/dashboard', label: 'Home', icon: Home, module: 'module_dashboard',
        help: {
          what: 'Your starting point: what needs doing today, quick buttons for common jobs, and how the business is doing.',
          steps: ['Use the big buttons at the top for everyday jobs (new project, daily report, site diary).',
            'Check "Needs attention" for approvals, low stock and missing reports.',
            'Admins and managers: open the "Business health" tab for revenue, profit, cash and the Company Health Score.'],
          tip: 'Tap any number or card to jump to the page behind it.',
        },
      },
    ],
  },
  {
    id: 'daily', label: 'Daily work', items: [
      {
        href: '/dashboard/attendance', label: 'Attendance', icon: Clock, module: 'module_attendance',
        keywords: 'check in check out punch time gps present absent register',
        help: {
          what: 'Check in when you start work and check out when you finish. The time and your phone’s location are saved.',
          steps: ['Tap "Check in" when you reach work or the site — allow location when the phone asks.',
            'Tap "Check out" when you leave. Your hours for the day appear straight away.',
            'Managers: the Team tab shows who is in today; the Monthly register downloads to Excel.'],
          tip: 'Forgot to check out? A manager can correct the time with the pencil button — the change is logged.',
        },
      },
      {
        href: '/dashboard/daily-report', label: 'Daily report', icon: CalendarCheck, module: 'module_daily_updates',
        keywords: 'end of day update eod',
        help: {
          what: 'One short report per person per day: the sites you worked on, leads, payments collected, service visits, problems and tomorrow’s plan.',
          steps: ['Fill only the sections that apply to your day — empty sections are skipped.',
            'Press "Save draft" any time; press "Submit report" before you leave for the day.',
            'Managers: the "Team" tab shows who has submitted, who is still in draft and who is missing.',
            'Use "Download PDF" for one day or a date range.'],
          tip: 'Payments and leads you enter here flow into Accounts and the Marketing report automatically.',
        },
      },
      {
        href: '/dashboard/site-diary', label: 'Site diary', icon: NotebookPen, module: 'module_site_diary',
        keywords: 'installation log progress crew',
        help: {
          what: 'A day-by-day log for each project site: who was on site, which stages were finished, progress %, materials used, safety, photos and next steps.',
          steps: ['Pick the project and the date.', 'Tick the stages finished today and set the progress %.',
            'Add the crew, materials used and any problems. Add photos if you have them.',
            'Save. Yesterday’s "next steps" appear at the top so the next team knows where to start.'],
          tip: '"Download diary PDF" gives the customer or DISCOM a complete installation record.',
        },
      },
      {
        href: '/dashboard/readings', label: 'Readings', icon: Activity, module: 'module_readings',
        keywords: 'generation meter',
        help: {
          what: 'Tracks finished sites during their reading period — expected vs actual generation.',
          steps: ['Add a site when it enters the reading phase.', 'Log generation readings with the lightning button on each row.',
            'Compare actual units with the estimate to catch under-performing systems early.'],
        },
      },
      {
        href: '/dashboard/audits', label: 'Weekly audits', icon: ClipboardList, module: 'module_audits',
        help: {
          what: 'A weekly checklist audit of operations, with issues, owners and deadlines.',
          steps: ['Start this week’s audit and go through the checklist.', 'Log each issue with an owner and a deadline.',
            'Close issues as they are fixed; export the audit as PDF from Reports.'],
        },
      },
      {
        href: '/dashboard/calendar', label: 'Event calendar', icon: CalendarDays, module: 'module_calendar',
        keywords: 'calendar events meeting holiday training schedule emi interview visit',
        help: {
          what: 'Company events (meetings, holidays, training, deadlines) together with the dated work from the pages you can open: AMC visits, installations, deliveries, interviews, covers, EMIs and trademark renewals.',
          steps: ['Tap a day to see everything on it; use “Show” to pick what to see.', 'Add event: choose everyone or just some people — they get a note in the bell.', 'Holidays can repeat every year.'],
          tip: 'You can change the events you added yourself.',
        },
      },
      {
        href: '/dashboard/help-desk', label: 'Help desk', icon: MessageCircleQuestion, module: 'module_helpdesk',
        keywords: 'help desk internal support ticket request problem issue it laptop phone salary hr tools vehicle office complaint',
        help: {
          what: 'Ask for help inside the company: a laptop or phone problem, a salary or leave question, a tool or vehicle, the office or a site, or the Sensoper app. It goes to the person who handles that kind of request.',
          steps: ['Ask for help: choose what it is about, write one line and the details, and how urgent it is.', 'You get a note in the bell when someone replies; answer in the same request.',
            'Handlers: “To handle” lists your categories. Reply, add internal notes, assign, and mark it solved.', 'Admins: Settings sets the categories, who handles each, and the answer times.'],
          tip: 'Rate the help once it’s solved — it shows in the Report.',
        },
      },
    ],
  },
  {
    id: 'sales', label: 'Sales & projects', items: [
      {
        href: '/dashboard/leads', label: 'Leads', icon: Contact, module: 'module_leads', badge: 'leads_due',
        keywords: 'crm leads enquiry enquiries follow up follow-up call back customers prospects pipeline indiamart justdial walk in referral',
        help: {
          what: 'Every enquiry in one list — calls, walk-ins, WhatsApp, referrals and the website — sorted so the people to call today come first.',
          steps: ['Press N (or “New lead”) the moment someone calls: the number is enough, add when to call back.',
            'Open a lead, tap Call or WhatsApp, then log what happened in two taps and pick when to call again.',
            'Move it along: Called → Site visit → Quote sent → Won or Lost (with the reason). The board view lets you drag.',
            'From a lead, make a material quotation or start a project — their details fill in by themselves.'],
          tip: 'Follow-ups ring in your bell at the time you set. Press ? to see every keyboard shortcut.',
        },
      },
      {
        href: '/dashboard/quotations', label: 'Material quotations', icon: FileSpreadsheet, module: 'module_material_quotes',
        keywords: 'material quotation quote estimate proforma price offer panels inverter cable items pdf whatsapp',
        help: {
          what: 'Itemised quotations for panels, inverters, cables, structures and other material — with HSN, GST, a PDF and WhatsApp.',
          steps: ['New quotation (Q): fill the customer, then type an item name and press Enter — the Price list rate comes in.',
            'Change the quantity, rate, discount or GST on any line; add transport or labour with “Add a line”.',
            'Save (Ctrl+S), then send it on WhatsApp or download the PDF. Editing a sent quotation makes the next revision.',
            'When they say yes, “Make the sale” opens Direct sales with everything filled in.'],
          tip: 'Cost and margin show only to people who can see the Price list — never on the PDF.',
        },
      },
      {
        href: '/dashboard/projects/new', label: 'New project', icon: FolderPlus, module: 'module_projects', action: 'create',
        keywords: 'site visit quotation estimate photos gps location coordinates',
        help: {
          what: 'Record a site visit and build the quotation for a new customer, step by step.',
          steps: ['Customer: name, phone and address.', 'Location: at the site, tap "Use my location" — the GPS coordinates fill in by themselves.',
            'Site & electrical: roof, load, monthly units and tariff.',
            'Proposed solution: system type and size, then choose panels, inverter and other materials.',
            'Site photos: work down the checklist — each photo is copied to Google Drive automatically.'],
          tip: 'The form saves a draft as you go. Missing photos can be added later from the project page.',
        },
      },
      {
        href: '/dashboard/projects', label: 'Projects', icon: FolderKanban, module: 'module_projects',
        keywords: 'all projects customers quotation',
        help: {
          what: 'Every project and quotation, with its status from draft to completed.',
          steps: ['Search by customer name or phone, or filter by status.', 'Open a project to see costs, download the quotation PDF, generate the GST invoice or mark it complete.'],
          tip: 'Status flow: Draft → Submitted → Approved → Completed.',
        },
      },
      {
        href: '/dashboard/approvals', label: 'Approvals', icon: ClipboardCheck, module: 'module_approvals', badge: 'pending_approvals',
        help: {
          what: 'Everything waiting for a manager’s decision: project reviews, deletions, stock reversals and purchase orders.',
          steps: ['Open a request to see what changes.', 'Approve or reject it; the person who asked is updated straight away.'],
        },
      },
      {
        href: '/dashboard/website', label: 'Website', icon: Globe, module: 'module_website',
        keywords: 'website leads enquiries sensoper.in shop shop.sensoper.in customer login client login popup pop-up whatsapp',
        help: {
          what: 'The products in the online shop, testimonials, pickup stores, customer logins and the pop-ups visitors see on sensoper.in.',
          steps: ['Enquiries from the website go straight to Leads, with everyone else’s — call them from there.',
            'Shop: pick an item from Inventory, set the shop price (including GST), add a photo, and show it in the shop.',
            'Customer logins: make a login for a customer, then send them the password on WhatsApp — they sign in at sensoper.in/account.',
            'Pop-ups: short notices on the website, like an offer or a deadline.'],
          tip: 'You can also make a customer’s login from their project page → Customer dashboard.',
        },
      },
      {
        href: '/dashboard/customer-offers', label: 'Customer offers', icon: Gift, module: 'module_customer_offers',
        keywords: 'customer dashboard portal offers promotion amc battery referral interested',
        help: {
          what: 'Offers shown on customers’ own dashboards, and the customers who tapped “I’m interested”.',
          steps: ['Create an offer — AMC plan, battery add-on, cleaning, referral bonus.', 'Choose which customers see it, or leave it for everyone.',
            'Call back the people listed under “To call back” and tap “Called”.'],
          tip: 'Share a customer’s dashboard from their project page → Customer dashboard → Send on WhatsApp.',
        },
      },
      {
        href: '/dashboard/sales', label: 'Direct sales', icon: ShoppingCart, module: 'module_direct_sales',
        keywords: 'counter sale b2b invoice',
        help: {
          what: 'Counter, B2B and walk-in sales of materials, with GST invoices. Stock is reduced automatically.',
          steps: ['Add the customer and the items sold.', 'Save the sale and download the invoice.', 'Cancel a sale to return the stock.'],
        },
      },
      {
        href: '/dashboard/ecommerce', label: 'Online orders', icon: ShoppingBag, module: 'module_ecommerce',
        keywords: 'ecommerce amazon flipkart marketplace',
        help: {
          what: 'Products listed on Amazon, Flipkart and other marketplaces, and the orders they bring in.',
          steps: ['Products: link an inventory item to a platform and set its price and commission.', 'Orders: record or import orders; stock goes down automatically and comes back on returns.'],
        },
      },
      {
        href: '/dashboard/amc', label: 'AMC & service', icon: RefreshCw, module: 'module_amc',
        keywords: 'maintenance contract amc offer quote renewal visit',
        help: {
          what: 'Annual maintenance contracts: who to offer an AMC, quotes with three plans, contracts, visits and the AMC report.',
          steps: ['Time to offer AMC: customers whose plant is old enough — make a quote in one tap.', 'Quotes: send the PDF or WhatsApp; when the customer says yes, the contract is made.', 'Contracts: plan visits, renew, cancel. An admin can delete a cancelled contract for good.'],
          tip: 'AMC settings (⋯ menu) choose the company whose logo and details go on AMC quotes and reports.',
        },
      },
      {
        href: '/dashboard/support', label: 'Customer support', icon: LifeBuoy, module: 'module_support',
        keywords: 'support ticket complaint problem service sla rating customer',
        help: {
          what: 'Problems and requests from any Sensoper customer — with or without an AMC.',
          steps: ['New ticket: who, what is wrong, how urgent.', 'Assign a technician and move it along: in progress → resolved → closed with the customer’s rating.'],
          tip: 'Tickets show red when they are past their response or fix deadline.',
        },
      },
    ],
  },
  {
    id: 'stock', label: 'Stock & purchase', items: [
      {
        href: '/dashboard/inventory', label: 'Inventory', icon: Package, module: 'module_inventory', badge: 'low_stock_alerts',
        keywords: 'stock items materials sku',
        help: {
          what: 'All materials in stock: quantity, price, GST, location and reorder level.',
          steps: ['Add items one by one or import an Excel file.', 'Items below their reorder level are flagged as low stock.', 'Use the location fields (zone, rack, bin) so anyone can find an item.'],
        },
      },
      {
        href: '/dashboard/inventory/kits', label: 'Solution kits', icon: Boxes, module: 'module_kits',
        keywords: 'bundle package material kit',
        help: {
          what: 'Ready-made material bundles (for example a 3 kW on-grid kit) that fill a project’s material list in one tap.',
          steps: ['Create a kit and add its items and quantities.', 'Pick the kit while creating a project to load all its materials.'],
        },
      },
      {
        href: '/dashboard/purchase-inbound', label: 'Purchases', icon: PackageOpen, module: 'module_purchase_inbound',
        keywords: 'purchase order po inbound grn request quote quotation rfq compare vendor',
        help: {
          what: 'Buying material: a purchase request gets quotes from at least 3 vendors, you compare and choose one, and the purchase order is made from it → approve → receive → QC → into stock.',
          steps: ['Purchase requests: list what you need and by when.', 'Add each vendor’s quote (price per line, GST, freight, delivery days). The table shows the cheapest and what we paid last time.',
            'Choose the vendor — if it isn’t the cheapest, say why. The PO is made for you.', 'Purchase orders: approve, record arrival and QC; accepted items go into stock.'],
          tip: 'Only an admin can raise a PO without quotes (with a reason). The minimum number of quotes is in purchase settings.',
        },
      },
      {
        href: '/dashboard/delivery-outbound', label: 'Deliveries', icon: Truck, module: 'module_delivery_outbound',
        keywords: 'dispatch outbound',
        help: {
          what: 'Material dispatched from the store to a project or customer.',
          steps: ['Create a delivery for a project and pick the items.', 'Mark it delivered when it reaches site; stock is reduced.'],
        },
      },
      {
        href: '/dashboard/returns', label: 'Brand returns', icon: Undo2, module: 'module_returns',
        keywords: 'damaged defective return warranty',
        help: {
          what: 'Damaged, unused or defective material being returned to the brand or supplier.',
          steps: ['Log the item, quantity and reason.', 'Mark it complete when the supplier credits or replaces it.'],
        },
      },
      {
        href: '/dashboard/vendors', label: 'Vendors', icon: Store, module: 'module_vendors',
        keywords: 'supplier',
        help: {
          what: 'Your suppliers: contacts, GSTIN, credit days, tags, ratings and a scorecard (spend, on-time delivery, QC, quotes won, prices against the best).',
          steps: ['Filter with the dropdowns: state, district, category, tag, rating.', 'Rate a vendor after an order — quality, delivery, price and service.',
            'Mark good suppliers Preferred; Block one (with a reason) to keep it out of purchase requests.'],
        },
      },
      {
        href: '/dashboard/brands', label: 'Brands', icon: BadgeCheck, module: 'module_brands',
        keywords: 'brand trademark logo dealership distribution distributor nasol waaree registration renewal',
        help: {
          what: 'Our own brands with their logos and trademarks, and the brands we hold a dealership or distribution for — with brand-wise stock, purchases and sales.',
          steps: ['Add a brand: our own, a dealership or a distribution (with the agreement dates, territory and target).', 'Trademarks: classes, application number, status and renewal — you get a note well before a renewal is due.',
            'Link stock items to the brand (it suggests items whose name has the brand in it).', 'Report: sales by brand, by channel (counter, online, projects), and against the target.'],
        },
      },
      {
        href: '/dashboard/pricelist', label: 'Price list', icon: Tags, module: 'module_pricelist',
        keywords: 'pricelist margin selling price slab package rate service rates installation structure cabling benchmark subsidy',
        help: {
          what: 'Every rate quotes use: product prices, package slab rates and service rates. Changes save instantly and update the calculator and PDFs.',
          steps: ['Products: edit a margin % or price right in the table.', 'Package slabs and Service rates: change a rate and save the row.', 'Use "Price List PDF" to share prices with dealers or customers.'],
        },
      },
    ],
  },
  {
    id: 'people', label: 'People & field', items: [
      {
        href: '/dashboard/org-structure', label: 'Organisation', icon: Network, module: 'module_org',
        keywords: 'org chart structure hierarchy branch location managers staff team',
        help: {
          what: 'The org chart (who reports to whom) and who works where, with who has checked in today. Admins only.',
          steps: ['Chart: the reporting lines. Dashed lines are a guess — set “reports to” in HR → People to fix them.', 'By branch: every location with its managers, staff and field teams.'],
          tip: 'Add branches under Settings → Locations.',
        },
      },
      {
        href: '/dashboard/hr', label: 'HR', icon: IdCard, module: 'module_hr',
        keywords: 'hr hiring recruitment candidate interview proxy cover leave absent shift roster notice period resignation termination exit firing',
        help: {
          what: 'People details, hiring, cover for absent staff, shifts and exits with notice periods.',
          steps: ['People: designation, department, reports-to (this draws the org chart) and default shift.', 'Hiring: openings and candidates from applied to hired; plan interviews.',
            'Cover: when someone is away, choose who covers and write the handover — they get a note.', 'Shifts: set timings and the weekly roster; late check-ins show in red.',
            'Exits: resignation or termination with the notice period; the login closes after the last working day.'],
        },
      },
      {
        href: '/dashboard/hr?tab=pay', label: 'Payroll & benefits', icon: Banknote, module: 'module_payroll',
        keywords: 'payroll salary pay slip payslip pf epf esi esic uan professional tax tds income tax bonus incentive commission advance insurance health gratuity bank ctc',
        help: {
          what: 'Salaries, PF / ESI / professional tax / TDS, health insurance, incentives, sales commission, bonus, advances and the monthly payroll with payslips.',
          steps: ['Salaries: set each person’s pay (it shows the take-home and CTC as you type) and their UAN, ESI number, PAN and bank.',
            'Incentives & commission: commission is worked out from customer payments for whoever made the project. Check it and add it to salary; add incentives and bonus.',
            'Payroll: prepare the month, check each line (unpaid days, TDS, adjustments), approve, then mark paid. Download the bank file, PF ECR and ESI file.',
            'Insurance: the company’s policies, who is covered with which family, renewals and claims.'],
          tip: 'Rates (PF ceiling, ESI limit, PT slabs, tax slabs) are in Payroll settings — check them with your auditor.',
        },
      },
      {
        href: '/dashboard/my-pay', label: 'My pay', icon: Wallet, module: 'module_my_pay',
        keywords: 'my pay salary payslip pf uan esi insurance card incentive commission advance',
        help: {
          what: 'Your own payslips, take-home, incentives and commission, salary advance, PF / ESI numbers and insurance cover.',
          steps: ['Payslips: tap PDF to open or save one.', 'Insurance: your card number and the helpline to call.', 'Something wrong? “Question about pay?” raises a help desk request to HR.'],
        },
      },
      {
        href: '/dashboard/partners', label: 'Subcontractors', icon: HardHat, module: 'module_partners',
        keywords: 'partners labour crew rate card retention',
        help: {
          what: 'Installation crews and subcontractors: rate cards, project assignments, retention and payments.',
          steps: ['Add a partner with their rate card.', 'Assign them to a project; the cost is worked out from the rate card.',
            'Retention is released after DISCOM commissioning; record payments as you make them.'],
        },
      },
      {
        href: '/dashboard/teams', label: 'Internal teams', icon: Users, module: 'module_teams',
        help: {
          what: 'Your own staff grouped into teams (Alpha, Beta…) that can be assigned to projects.',
          steps: ['Create a team and add members.', 'Assign teams on a project page to track how each team performs.'],
        },
      },
      {
        href: '/dashboard/assets', label: 'Assets & tools', icon: Wrench, module: 'module_assets',
        keywords: 'vehicle equipment safety gear',
        help: {
          what: 'Company vehicles, tools, test equipment and safety gear: who has what, condition and service dates.',
          steps: ['Add each asset with its category and location.', 'Assign it to a person or project and record returns.', 'Upload bills and warranty cards to keep everything in one place.'],
        },
      },
    ],
  },
  {
    id: 'money', label: 'Finance & insights', items: [
      {
        href: '/dashboard/credits', label: 'Accounts', icon: CreditCard, module: 'module_credits',
        keywords: 'credits receivables payments expenses',
        help: {
          what: 'Money owed to you, payments received and business expenses.',
          steps: ['Add a customer credit when an invoice is not fully paid.', 'Record payments against it as they come in.', 'Log expenses so the profit reports are accurate.'],
        },
      },
      {
        href: '/dashboard/loans', label: 'Loans', icon: HandCoins, module: 'module_loans',
        keywords: 'loan emi interest bank borrowing od cc working capital term vehicle',
        help: {
          what: 'The company’s loans: what is still owed, EMIs, interest paid this year and the interest still to come.',
          steps: ['Add a loan with the amount, rate and tenure — the EMI is worked out for you.', 'Record each EMI (or a prepayment); it is split into interest and principal.',
            'The schedule shows every EMI left; you get a note 3 days before each one.'],
        },
      },
      {
        href: '/dashboard/alerts', label: 'Profit alerts', icon: AlertTriangle, module: 'module_alerts',
        keywords: 'leakage risk margin',
        help: {
          what: 'Projects that are losing money: low margins, material over-use, late payments or projects running too long.',
          steps: ['Start with "High" risk projects.', 'Open a project to see exactly which alert fired and by how much.', 'Change the alert limits with the Thresholds button at the top of this page.'],
        },
      },
      {
        href: '/dashboard/reports', label: 'Reports', icon: BarChart3, module: 'module_reports',
        keywords: 'export excel pdf analysis',
        help: {
          what: 'Ready-made reports on sales, profit, stock, service, staff and more, downloadable as PDF or Excel.',
          steps: ['Pick a report card.', 'Set the date range and location.', 'Download as PDF or Excel.'],
        },
      },
      {
        href: '/dashboard/investors', label: 'Investors', icon: Landmark, module: 'module_investors',
        keywords: 'investor investors capital payout share dashboard charts business',
        help: {
          what: 'Charts of the whole business, and the investors’ own logins: what each one sees, the money they put in and the payouts made.',
          steps: ['Business tab: pick a period to see revenue, capacity, pipeline, branches, cash and service income.',
            'Investors tab: add an investor with a temporary password and tick what they may see.',
            'Record money in and payouts on their card; use “Preview” to see exactly what they see.'],
          tip: 'Investors sign in on the normal sign-in page. They see totals only — never customer names or phone numbers.',
        },
      },
      {
        href: '/dashboard/expansion', label: 'Expansion', icon: MapPin, module: 'module_expansion', badge: 'location_review_count',
        keywords: 'branch district market',
        help: {
          what: 'Which district to open the next branch in, ranked by demand, competition and distance from your crews.',
          steps: ['Read the ranked list from the top.', 'Open a district to see why it scored the way it did.'],
        },
      },
    ],
  },
  {
    id: 'settings', label: 'Settings', items: [
      {
        href: '/dashboard/company-profile', label: 'Company profile', icon: Building2, module: 'module_company',
        help: {
          what: 'Your company name, logo, address, GSTIN, bank details and invoice numbering — used on every PDF.',
          steps: ['Fill in every field once and save.', 'Upload a clear logo; it appears on quotations and invoices.'],
        },
      },
      {
        href: '/dashboard/users', label: 'Users', icon: UserCog, module: 'module_users',
        keywords: 'staff accounts employees',
        help: {
          what: 'Everyone who can sign in: add people, set their role (admin, manager, staff) and branch.',
          steps: ['Add a user with name, email, a temporary password and role.', 'Assign locations to limit what they see.', 'Use "Log performance" to record monthly scores.'],
          tip: 'Staff see a short menu with only their daily screens.',
        },
      },
      {
        href: '/dashboard/permissions', label: 'Permissions', icon: Shield, module: 'module_permissions',
        help: {
          what: 'Fine control over what each role can view, create, edit, delete and export.',
          steps: ['Choose a role.', 'Switch modules and actions on or off, then save.'],
        },
      },
      {
        href: '/dashboard/locations', label: 'Locations', icon: Map, module: 'module_locations',
        keywords: 'branch warehouse',
        help: {
          what: 'Branches and warehouses. Users assigned to a location only see that location’s data.',
          steps: ['Add each branch or store.', 'Assign users to it under Users.'],
        },
      },
      {
        href: '/dashboard/pricing-config', label: 'Settings', icon: SlidersHorizontal, module: 'module_settings',
        keywords: 'config pricing rounding cash round off interest target google drive connect',
        help: {
          what: 'A few company-wide basics: how totals are rounded, overdue interest, the monthly sales target, and the Google Drive connection.',
          steps: ['Tap a value, change it and press the tick.', 'Connect Google Drive once so site photos are copied there automatically.'],
          tip: 'Product prices, package slabs and service rates are in Price list.',
        },
      },
      {
        href: '/dashboard/odoo', label: 'Odoo sync', icon: CloudDownload, module: 'module_odoo_sync',
        keywords: 'odoo import sync erp contacts products crm leads quotations api key',
        help: {
          what: 'Copies contacts, products, CRM leads and quotations from Odoo into Sensoper — one way, nothing in Odoo changes. It runs every hour and whenever you press Sync.',
          steps: ['An admin pastes the Odoo address and an API key, then presses Connect and test.', 'Switch on what should come in and press Preview to see it first.', 'Press Sync everything now. Use Set up to map stages and salespeople, or add extra Odoo fields.', 'Add any other Odoo table (Studio or custom apps) to see and download it here.'],
          tip: 'If you change a field in Sensoper, the next sync keeps your change. Archived Odoo records never come in; anything deleted or archived in Odoo later is removed here — or kept and marked when Sensoper work depends on it (stock, sales, notes).',
        },
      },
      {
        href: '/dashboard/terms', label: 'Terms & conditions', icon: ScrollText, module: 'module_terms',
        help: {
          what: 'The terms printed on quotations, invoices and AMC documents, with version history.',
          steps: ['Edit a template and save — a new version is kept.', 'Mark one template active per document type.'],
        },
      },
      {
        href: '/dashboard/form-tabs', label: 'Form builder', icon: Layers, module: 'module_form_builder',
        help: {
          what: 'Add your own tabs and fields to the New project form (for example "Finance details").',
          steps: ['Create a tab, add fields and choose which are required.', 'Choose which roles can see the tab.'],
        },
      },
      {
        href: '/dashboard/audit-logs', label: 'Activity log', icon: History, module: 'module_audit_logs',
        keywords: 'audit logs history changes',
        help: {
          what: 'Who changed what and when, across the whole app.',
          steps: ['Filter by person, action or date.', 'Export or archive old logs every quarter.'],
        },
      },
      {
        href: '/dashboard/vault', label: 'Company logins', icon: KeyRound, module: 'module_vault',
        keywords: 'vault passwords credentials account security',
        help: {
          what: 'A safe for the company’s logins to outside services (Google Workspace, hosting, domain, software).',
          steps: ['Add each service with its login and 2FA status.', 'Passwords are hidden until you press reveal; every reveal is logged.', 'You’re reminded when a password is due for change.'],
        },
      },
      {
        href: '/dashboard/ai-agents', label: 'AI agents', icon: Bot, module: 'module_agents',
        keywords: 'ai agent mcp api key claude chatgpt connector n8n automation bot',
        help: {
          what: 'Let AI agents (Claude, ChatGPT, n8n or your own) read and work with Sensoper — each one as a chosen login, with only the access you give it.',
          steps: ['Switch on “Let AI agents connect”.', 'Claude or ChatGPT: copy the connector address, add it as a custom connector in the app, then press Allow when Sensoper asks.',
            'Your own tools and n8n: Keys & scripts → Add an API key → copy the key once.', 'Approve what an agent asks for (deletes, logins, bank details, anything customers see) from the bell or the list at the top.',
            'Pause or revoke any agent with one click; Activity lists every call.'],
          tip: 'An agent works as the login you choose, so that login’s permissions and branches apply. Start with Read only. The AI can’t approve its own requests — only you, in Sensoper.',
        },
      },
      {
        href: '/dashboard/security', label: 'My login & 2FA', icon: LockKeyhole, module: 'module_security',
        keywords: 'password two factor',
        help: {
          what: 'Change your password and turn on two-step sign-in for your own account.',
          steps: ['Change your password if asked to, or every few months.', 'Turn on two-factor sign-in with an authenticator app for extra safety.'],
        },
      },
    ],
  },
];

// The CEO report: the business on one page, for owners and managers.
const CEO_REPORT = {
  href: '/dashboard/ceo-report', label: 'CEO report', icon: PieChart, module: 'module_ceo_dashboard',
  keywords: 'ceo owner business health dashboard revenue profit cash collections pipeline branches kpi',
  help: {
    what: 'The whole business on one page: sales, collections, cash, the pipeline, projects, purchases and stock — with the trend and how each branch is doing.',
    steps: ['Pick the period at the top (this month, last month, this financial year…) and, if you like, one branch.',
      'Read the five headline numbers first; each says how it compares with the period before.',
      'Tap any chart or number to open the page behind it.', 'Download the PDF to share it on WhatsApp or print it for a review.'],
    tip: 'Cash in hand on this report updates by itself as cash expenses and cash payments are entered.',
  },
};

// Plain names where the old one said little.
const RENAME = {
  '/dashboard/credits': 'Accounts & cash',
  '/dashboard/pricing-config': 'Targets & rounding',
  '/dashboard/readings': 'Generation readings',
  '/dashboard/help-desk': 'Ask for help',
  '/dashboard/support': 'Customer complaints',
  '/dashboard/audits': 'Weekly site audits',
};

// The menu: grouped by the job, in the order a day goes. `blurb` is shown under the section name when it's open.
const GROUPS = [
  { id: 'home', label: 'Home', hrefs: ['/dashboard'] },
  { id: 'myday', label: 'My day', icon: Sun, blurb: 'Attendance, your daily report, calendar and pay',
    hrefs: ['/dashboard/attendance', '/dashboard/daily-report', '/dashboard/calendar', '/dashboard/my-pay', '/dashboard/help-desk'] },
  { id: 'sell', label: 'Sell', icon: ShoppingCart, blurb: 'From enquiry to bill',
    hrefs: ['/dashboard/leads', '/dashboard/quotations', '/dashboard/sales', '/dashboard/ecommerce', '/dashboard/customer-offers', '/dashboard/website'] },
  { id: 'projects', label: 'Projects & sites', icon: FolderKanban, blurb: 'Solar installations, start to handover',
    hrefs: ['/dashboard/projects/new', '/dashboard/projects', '/dashboard/approvals', '/dashboard/site-diary', '/dashboard/readings', '/dashboard/audits'] },
  { id: 'service', label: 'After-sales service', icon: RefreshCw, blurb: 'AMC visits and customer complaints',
    hrefs: ['/dashboard/amc', '/dashboard/support'] },
  { id: 'stock', label: 'Stock & buying', icon: Package, blurb: 'What we have, buy and send out',
    hrefs: ['/dashboard/inventory', '/dashboard/purchase-inbound', '/dashboard/delivery-outbound', '/dashboard/pricelist', '/dashboard/inventory/kits',
      '/dashboard/vendors', '/dashboard/brands', '/dashboard/returns'] },
  { id: 'money', label: 'Money', icon: Wallet, blurb: 'Cash, credits, expenses and loans',
    hrefs: ['/dashboard/credits', '/dashboard/loans', '/dashboard/investors'] },
  { id: 'reports', label: 'Reports', icon: BarChart3, blurb: 'How the business is doing',
    hrefs: ['/dashboard/ceo-report', '/dashboard/reports', '/dashboard/alerts', '/dashboard/expansion'] },
  { id: 'team', label: 'Team', icon: Users, blurb: 'People, pay, partners and tools',
    hrefs: ['/dashboard/hr', '/dashboard/hr?tab=pay', '/dashboard/org-structure', '/dashboard/teams', '/dashboard/partners', '/dashboard/assets'] },
  { id: 'settings', label: 'Settings', icon: SlidersHorizontal, blurb: 'Company, people’s access and connections',
    hrefs: ['/dashboard/company-profile', '/dashboard/users', '/dashboard/permissions', '/dashboard/locations', '/dashboard/pricing-config',
      '/dashboard/terms', '/dashboard/form-tabs', '/dashboard/odoo', '/dashboard/ai-agents', '/dashboard/vault', '/dashboard/audit-logs', '/dashboard/security'] },
];

const BY_HREF = Object.fromEntries([...RAW_SECTIONS.flatMap((sec) => sec.items), CEO_REPORT].map((i) => [i.href, { ...i, label: RENAME[i.href] || i.label }]));

export const NAV_SECTIONS = (() => {
  const used = new Set();
  const out = GROUPS.map(({ hrefs, ...g }) => ({ ...g, items: hrefs.map((h) => { used.add(h); return BY_HREF[h]; }).filter(Boolean) }));
  const rest = Object.values(BY_HREF).filter((i) => !used.has(i.href));   // a page added later but not placed: never lose it
  if (rest.length) out.splice(out.length - 1, 0, { id: 'more', label: 'More', icon: Layers, items: rest });
  return out;
})();

/** Pages pinned to the top of the menu until someone pins their own. */
export function defaultPins(role) {
  if (role === 'admin' || role === 'manager') return ['/dashboard/leads', '/dashboard/quotations', '/dashboard/sales', '/dashboard/credits', '/dashboard/ceo-report'];
  return ['/dashboard/attendance', '/dashboard/daily-report', '/dashboard/leads', '/dashboard/site-diary'];
}

// Screens that aren't in the menu but still get a title and help.
const EXTRA_ROUTES = [
  {
    match: /^\/dashboard\/health-score$/, label: 'Company health score', icon: Activity, section: 'Reports',
    help: { what: 'The older one-page view with the Company Health Score gauge and its five parts.', steps: ['Pick the period and branch.', 'Save a monthly snapshot to track the score over time.'] },
  },
  {
    match: /^\/dashboard\/projects\/[^/]+\/edit$/, label: 'Edit project', icon: FileText, section: 'Projects & sites',
    help: { what: 'Change a project’s details, materials or costs.', steps: ['Move through the steps and update what changed.', 'Save to keep a draft or submit it for approval.'] },
  },
  {
    match: /^\/dashboard\/projects\/[^/]+$/, label: 'Project', icon: FileText, section: 'Projects & sites',
    help: {
      what: 'Everything about one project: customer, site, materials, cost, documents and progress.',
      steps: ['Use "Documents" to download the quotation PDF, kit quotation, Excel or share on WhatsApp.',
        'Generate the GST invoice once the project is approved.', 'The site diary section shows day-by-day installation progress.',
        'Mark it completed when the installation is handed over.'],
    },
  },
  {
    match: /^\/dashboard\/partners\/[^/]+$/, label: 'Subcontractor', icon: UserRound, section: 'Team',
    help: { what: 'One partner’s rate card, assignments, retention and payments.', steps: ['Assign them to a project.', 'Record payments and release retention after commissioning.'] },
  },
];

export const ALL_ITEMS = NAV_SECTIONS.flatMap((s) => s.items.map((i) => ({ ...i, section: s.label, sectionId: s.id })));

/** Is this menu item visible? Settings → Permissions decides (admins see everything). */
export function canSee(item, role, perms) {
  if (role === 'admin') return true;
  if (!perms) return false;
  if (!item.module) return true;
  const m = perms[item.module];
  return !!(m && typeof m === 'object' && m.view && (!item.action || m[item.action]));
}

/** Title, section and help for the current path (most specific match wins). */
export function routeInfo(pathname) {
  const exact = ALL_ITEMS.find((i) => i.href === pathname);
  if (exact) return exact;
  for (const r of EXTRA_ROUTES) if (r.match.test(pathname)) return r;
  const prefix = ALL_ITEMS.filter((i) => i.href !== '/dashboard' && pathname.startsWith(i.href + '/'))
    .sort((a, b) => b.href.length - a.href.length)[0];
  return prefix || ALL_ITEMS[0];
}

/** The single menu item that should be highlighted for a path (fixes double highlights). */
export function activeHref(pathname, visibleItems) {
  if (pathname === '/dashboard') return '/dashboard';
  const hit = visibleItems.filter((i) => i.href !== '/dashboard' && (pathname === i.href || pathname.startsWith(i.href + '/')))
    .sort((a, b) => b.href.length - a.href.length)[0];
  if (!hit) return null;
  // /dashboard/projects/new is its own item; /dashboard/projects/<id> belongs to Projects
  return hit.href;
}
