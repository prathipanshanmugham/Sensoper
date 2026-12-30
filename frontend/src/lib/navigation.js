/**
 * One map of the whole app: menu sections and the plain-language help shown by the "Help" button on every screen.
 *
 *  module  — the page's key in Settings → Permissions (backend/access_policy.py); the item shows when the
 *            role may "view" it (admins see everything)
 *  action  — an extra action the item needs (New project needs "create")
 *  badge   — key in /dashboard/stats used for the red count bubble
 *  whole   — only for people who see the whole company, not some branches
 *  help    — { what, steps[], tip }  shown in the Help panel
 */
import {
  MessageCircle,
  Home, CalendarCheck, NotebookPen, Activity, ClipboardList, FolderPlus, FolderKanban, ClipboardCheck, ShoppingCart,
  ShoppingBag, RefreshCw, Package, Boxes, PackageOpen, Truck, Undo2, Store, Tags, HardHat, Users, Wrench,
  CreditCard, AlertTriangle, BarChart3, MapPin, Building2, UserCog, Shield, Map, SlidersHorizontal, ScrollText,
  Layers, History, KeyRound, LockKeyhole, FileText, UserRound, Clock, Network, Gift, Landmark,
  LifeBuoy, CalendarDays, BadgeCheck, IdCard, HandCoins, Bot, Wallet, Banknote, MessageCircleQuestion, Globe, Contact, FileSpreadsheet, CloudDownload,
  Sun, PieChart, SearchCheck, GitCompareArrows, Barcode, Plug, Sunset, Trophy,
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
          steps: ['Tap "Check in" when you reach work or the site. Allow location when the phone asks.',
            'Tap "Check out" when you leave. Your hours for the day appear straight away.',
            'Ask for leave: choose the days and why. You get a note in the bell when it is decided.',
            'Managers: Team shows who is in, who is on leave and who is missing. The monthly register downloads to Excel.'],
          tip: 'Forgot to check in or out? A manager opens Team, picks the day and taps Correct or Add.',
        },
      },
      {
        href: '/dashboard/daily-report', label: 'Daily report', icon: CalendarCheck, module: 'module_daily_updates',
        keywords: 'end of day update eod',
        help: {
          what: 'One short report per person per day: the sites you worked on, leads, payments collected, service visits, problems and tomorrow’s plan.',
          steps: ['Fill only the sections that apply to your day. Empty sections are skipped.',
            'Press "Save draft" any time; press "Submit report" before you leave for the day.',
            'Managers: the "Team" tab shows who has submitted, who is still in draft and who is missing.',
            'Use "Download PDF" for one day or a date range.'],
          tip: 'Leads you enter here go to the Leads page. A payment written here is only a note: enter it in Accounts → Money received so it counts.',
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
        href: '/dashboard/readings', label: 'Generation readings', icon: Activity, module: 'module_readings',
        keywords: 'generation meter units kwh plant performance',
        help: {
          what: 'The units each finished plant makes in a month, next to what it should make.',
          steps: ['Watch a plant: choose the project. Its size gives the expected units.', 'Once a month enter the units from the inverter app or the meter.',
            'A plant under 75% of the expected units turns red: look for shade, dust or a fault.'],
          tip: 'The customer sees these units on their own page.',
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
          steps: ['Tap a day to see everything on it; use “Show” to pick what to see.', 'Add event: choose everyone or just some people. They get a note in the bell.', 'Holidays can repeat every year.'],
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
          tip: 'Rate the help once it’s solved. It shows in the Report.',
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
          what: 'Every enquiry in one list: calls, walk-ins, WhatsApp, referrals and the website, sorted so the people to call today come first.',
          steps: ['Press N (or “New lead”) the moment someone calls: the number is enough, add when to call back.',
            'Open a lead, tap Call or WhatsApp, then log what happened in two taps and pick the next day. An open lead always has one.',
            'Move it along: Called → Site visit → Quote sent → Won or Lost (with the reason). The board view lets you drag.',
            'From a lead, make a material quotation or start a project. Their details fill in by themselves.'],
          tip: 'Follow-ups ring in your bell at the time you set, and late ones come up every morning until someone calls. Press ? to see every keyboard shortcut.',
        },
      },
      {
        href: '/dashboard/whatsapp', label: 'WhatsApp', icon: MessageCircle, module: 'module_whatsapp', badge: 'wa_unread',
        keywords: 'whatsapp chat message inbox reminder template coexistence business number customer reply',
        help: {
          what: 'Every chat of the company’s WhatsApp number, with the lead or customer it belongs to. WhatsApp on the phone goes on as before; what is written there shows here too.',
          steps: ['Tap a chat to read and answer it. Their project, sale or dues are one tap away at the top.', 'A new number that writes becomes a lead by itself, with a day to call.',
            'More than 24 hours after their last message, WhatsApp allows only approved messages from here. From the phone you can always write.',
            'Reminders: switch on what should go by itself. Late payments, promised days, maintenance visits, contracts that end, thanks for an enquiry.'],
          tip: 'Admins link the number once under Connection.',
        },
      },
      {
        href: '/dashboard/quotations', label: 'Material quotations', icon: FileSpreadsheet, module: 'module_material_quotes',
        keywords: 'material quotation quote estimate proforma price offer panels inverter cable items pdf whatsapp',
        help: {
          what: 'Itemised quotations for panels, inverters, cables, structures and other material, with HSN, GST, a PDF and WhatsApp.',
          steps: ['New quotation (Q): fill the customer, then type an item name and press Enter. The Price list rate comes in.',
            'Change the quantity, rate, discount or GST on any line; add transport or labour with “Add a line”.',
            'Save (Ctrl+S), then send it on WhatsApp or download the PDF. Editing a sent quotation makes the next revision.',
            'When they say yes, “Make the sale” opens Direct sales with everything filled in.'],
          tip: 'Cost and margin show only to people who can see the Price list. Never on the PDF.',
        },
      },
      {
        href: '/dashboard/projects/new', label: 'New project', icon: FolderPlus, module: 'module_projects', action: 'create',
        keywords: 'site visit quotation estimate photos gps location coordinates',
        help: {
          what: 'Record a site visit and build the quotation for a new customer, step by step.',
          steps: ['Customer: name, phone and address.', 'Location: at the site, tap "Use my location". The GPS coordinates fill in by themselves.',
            'Site & electrical: roof, load, monthly units and tariff.',
            'Proposed solution: system type and size, then choose panels, inverter and other materials.',
            'Site photos: work down the checklist. Each photo is copied to Google Drive automatically.'],
          tip: 'The form saves a draft as you go. Missing photos can be added later from the project page.',
        },
      },
      {
        href: '/dashboard/projects', label: 'Projects', icon: FolderKanban, module: 'module_projects',
        keywords: 'all projects customers quotation',
        help: {
          what: 'Every quotation and project, from the first draft to the finished plant.',
          steps: ['Search by name, phone or number, or pick a status.',
            'Open one: Overview has the price and what was paid, Site the survey, Work the material, crew and progress, Papers the quotation PDF, GST invoice and handover.',
            'Send it for approval when the price is right. Approving it makes it a sale.',
            'Receive payments on the project’s page. They show in Accounts by themselves.',
            '“Real cost and profit” adds up material sent, labour, transport and other costs against the quotation. The Work tab shows what material was quoted and what the job took.'],
          tip: 'A saved quotation keeps its price. When stock prices have changed since, the edit page shows both prices and asks which one to use.',
        },
      },
      {
        href: '/dashboard/subsidy', label: 'Subsidy & meter', icon: Plug, module: 'module_projects',
        keywords: 'subsidy net meter pm surya ghar kusum eb discom tangedco tnpdcl feasibility inspection commissioning application papers',
        help: {
          what: 'The papers of every won project, from the application to the subsidy in the bank: which step it is at, whose turn it is and how long it has waited.',
          steps: ['A home with a subsidy goes through all the steps; other plants only need their net meter. Off-grid jobs aren’t listed.',
            'Open one and tap “Done” when a step is done. The day, the application number or the amount go with it.',
            'Called the EB? Write a note and the day to look again. Until then it isn’t shown as late.',
            'Admins: “Days and person” sets how long each step may take and who is reminded every morning.'],
          tip: 'The same steps are on the project’s page, under Work.',
        },
      },
      {
        href: '/dashboard/approvals', label: 'Approvals', icon: ClipboardCheck, module: 'module_approvals', badge: 'pending_approvals',
        help: {
          what: 'Everything that waits for a decision: quotations, purchases, deliveries, returns, leave and requests to delete.',
          steps: ['Open one to see what it is and what will change.',
            'Approve it, or send it back with a reason. The person who asked is told.'],
          tip: 'Nobody can approve their own request, except an admin.',
        },
      },
      {
        href: '/dashboard/website', label: 'Website', icon: Globe, module: 'module_website',
        keywords: 'website leads enquiries sensoper.in shop shop.sensoper.in customer login client login popup pop-up whatsapp',
        help: {
          what: 'The products in the online shop, testimonials, pickup stores, customer logins and the pop-ups visitors see on sensoper.in.',
          steps: ['Enquiries from the website go straight to Leads, with everyone else’s. Call them from there.',
            'Shop: pick an item from Inventory, set the shop price (including GST), add a photo, and show it in the shop.',
            'Customer logins: make a login for a customer, then send them the password on WhatsApp. They sign in at sensoper.in/account.',
            'Pop-ups: short notices on the website, like an offer or a deadline.'],
          tip: 'You can also make a customer’s login from their project page → Customer dashboard.',
        },
      },
      {
        href: '/dashboard/customer-offers', label: 'Customer offers', icon: Gift, module: 'module_customer_offers',
        keywords: 'customer dashboard portal offers promotion amc battery referral interested',
        help: {
          what: 'Offers shown on customers’ own dashboards, and the customers who tapped “I’m interested”.',
          steps: ['Create an offer. AMC plan, battery add-on, cleaning, referral bonus.', 'Choose which customers see it, or leave it for everyone.',
            'Call back the people listed under “To call back” and tap “Called”.'],
          tip: 'Share a customer’s dashboard from their project page → Customer dashboard → Send on WhatsApp.',
        },
      },
      {
        href: '/dashboard/sales', label: 'Direct sales', icon: ShoppingCart, module: 'module_direct_sales',
        keywords: 'counter sale b2b invoice',
        help: {
          what: 'Sales over the counter and to dealers, with the bill, the stock and the payments together.',
          steps: ['New sale: pick the customer and the items. The selling price and GST fill in.',
            'Say if it was paid, in part or not yet. What is left shows under customer dues.',
            'Give the bill or the GST invoice as a PDF or on WhatsApp.',
            'Goods came back? Use “Return” on the sale: the stock comes back and the money owed goes down.'],
          tip: 'A wrong sale is cancelled with a reason, not deleted, so the bill numbers stay in order.',
        },
      },
      {
        href: '/dashboard/ecommerce', label: 'Online orders', icon: ShoppingBag, module: 'module_ecommerce',
        keywords: 'ecommerce amazon flipkart marketplace',
        help: {
          what: 'What you sell on Amazon, Flipkart, Meesho or your own shop, and what they still owe you.',
          steps: ['Add each platform with its usual fee.', 'New order, or bring in the platform’s order file. The stock goes out by itself and comes back on a return.',
            'When the platform pays, open the order and tap “They paid us”. A different amount than expected is marked red.', 'Listed items: the price on each platform and what is left after GST, the fee and the cost.'],
        },
      },
      {
        href: '/dashboard/amc', label: 'Maintenance (AMC)', icon: RefreshCw, module: 'module_amc',
        keywords: 'maintenance contract amc offer quote renewal visit',
        help: {
          what: 'Yearly maintenance contracts: who to offer one to, quotations, visits, payments and renewals.',
          steps: ['Offers: customers whose plant is old enough, or who asked for a contract.',
            'Quotations: three plans with prices. When the customer says yes, the contract is made.',
            'Contracts: open one to receive a payment, plan a visit, change it or renew it.',
            'Visits: late ones come first. Mark a visit done and note what was found.'],
          tip: 'Admins set the plans and prices under the … button.',
        },
      },
      {
        href: '/dashboard/support', label: 'Customer support', icon: LifeBuoy, module: 'module_support',
        keywords: 'support ticket complaint problem service sla rating customer',
        help: {
          what: 'What customers reported, who looks after it, and how fast it was fixed.',
          steps: ['New request: type the customer’s name or phone and pick them, then say what is wrong.',
            'Give it to someone. They get a note in the bell with the customer’s number.',
            'Start work, mark it fixed and say what was done. Use “Wait for customer” when they have to do something first: the clock stops.',
            'Close it with the rating the customer gave. Leave it empty when they didn’t say.'],
          tip: 'Requests a customer sends from their own page come in here by themselves.',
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
          steps: ['Add items one by one or import an Excel file. The cost is before GST.', 'Set “warn at” for items you must never run out of; 0 means no warning.', 'Open an item to see every movement and how many were left.', 'Changed the count? Say why, so the history stays clear.'],
        },
      },
      {
        href: '/dashboard/inventory/kits', label: 'Solution kits', icon: Boxes, module: 'module_kits',
        keywords: 'bundle package material kit',
        help: {
          what: 'Parts that belong together, for example everything for a 3 kW on-grid plant. One tap puts them in a project.',
          steps: ['New kit: add its parts from the stock list. What it costs and sells for follows today’s prices.', 'Say which plant sizes it fits. In a new project of that size it is offered by itself.',
            'The list shows how many you can make from what is in stock.'],
        },
      },
      {
        href: '/dashboard/purchase-inbound', label: 'Purchases', icon: PackageOpen, module: 'module_purchase_inbound',
        keywords: 'purchase order po inbound grn request quote quotation rfq compare vendor',
        help: {
          what: 'Buying material: a purchase request gets quotes from at least 3 vendors, you compare and choose one, and the purchase order is made from it → approve → receive → QC → into stock.',
          steps: ['Purchase requests: list what you need and by when.', 'Add each vendor’s quote (price per line, GST, freight, delivery days). The table shows the cheapest and what we paid last time.',
            'Choose the vendor. If it isn’t the cheapest, say why. The PO is made for you.', 'Purchase orders: type the prices as on the bill, tick whether they include GST, approve, then receive. Received items go into stock and set the item’s cost before GST.', 'Only part of it came? Receive that much; the order stays open for the rest.',
            'Type the supplier’s bill number: the same bill can’t be entered twice. Scan the serial numbers of panels and inverters while receiving.'],
          tip: 'Only an admin can raise a PO without quotes (with a reason). The minimum number of quotes is in purchase settings.',
        },
      },
      {
        href: '/dashboard/delivery-outbound', label: 'Deliveries', icon: Truck, module: 'module_delivery_outbound',
        keywords: 'dispatch outbound',
        help: {
          what: 'Material dispatched from the store to a project or customer.',
          steps: ['Create a delivery for a project and pick the items from stock.', '“Take out of stock” is on: the quantity leaves stock when you save.', 'Mark it delivered when it reaches the site. Cancelling a delivery puts the material back.'],
        },
      },
      {
        href: '/dashboard/serials', label: 'Serial numbers', icon: Barcode, module: 'module_inventory',
        keywords: 'serial number barcode scan panel inverter battery dcr ndcr warranty claim tracking',
        help: {
          what: 'Every panel, inverter and battery by its number: which purchase it came with, whose roof it is on, DCR or NDCR, and until when the warranty runs.',
          steps: ['Goods came in? Open the purchase and press “Enter numbers”: paste them, scan them, or fill in a run.',
            'Sending or selling some? On the delivery or the sale, tick the ones that leave. They move there by themselves.',
            'On a project, “List for the EB” makes the PDF the electricity board and the subsidy portal ask for.',
            'One doesn’t work? Open its number and press “Doesn’t work”. The claim waits under Brand returns, and a replacement takes its place.'],
          tip: 'Say DCR or NDCR and the warranty years once on the stock item. NDCR panels on a subsidy project are pointed out.',
        },
      },
      {
        href: '/dashboard/returns', label: 'Brand returns', icon: Undo2, module: 'module_returns',
        keywords: 'damaged defective return warranty',
        help: {
          what: 'Damaged, unused or defective material being returned to the brand or supplier.',
          steps: ['Log the item, quantity and reason. If it is lying in our stock, it is taken out.', 'When the supplier answers, say what happened: replaced, refunded, credit note, repaired or refused. Stock and money follow.'],
        },
      },
      {
        href: '/dashboard/vendors', label: 'Vendors', icon: Store, module: 'module_vendors',
        keywords: 'supplier',
        help: {
          what: 'Your suppliers: contacts, GSTIN, credit days, tags, ratings and a scorecard (spend, on-time delivery, QC, quotes won, prices against the best).',
          steps: ['Filter with the dropdowns: state, district, category, tag, rating.', 'Rate a vendor after an order: quality, delivery, price and service.',
            'Mark good suppliers Preferred; Block one (with a reason) to keep it out of purchase requests.'],
        },
      },
      {
        href: '/dashboard/brands', label: 'Brands', icon: BadgeCheck, module: 'module_brands',
        keywords: 'brand trademark logo dealership distribution distributor nasol waaree registration renewal',
        help: {
          what: 'Our own brands with their logos and trademarks, and the brands we hold a dealership or distribution for, with brand-wise stock, purchases and sales.',
          steps: ['Add a brand: our own, a dealership or a distribution (with the agreement dates, territory and target).', 'Trademarks: classes, application number, status and renewal. You get a note well before a renewal is due.',
            'Link stock items to the brand (it suggests items whose name has the brand in it).', 'Report: sales by brand, by channel (counter, online, projects), and against the target.'],
        },
      },
      {
        href: '/dashboard/pricelist', label: 'Price list', icon: Tags, module: 'module_pricelist',
        keywords: 'pricelist margin selling price slab package rate service rates installation structure cabling benchmark subsidy',
        help: {
          what: 'What every item sells for, package prices by plant size, and rates for work. New quotations use them straight away.',
          steps: ['Items: tap one and enter its margin, or the price you want to sell at and the margin is worked out. “Save, next” takes you through the list.',
            'Choose several items to change their margin, GST or cost together.',
            'Packages: one rate per kW, HP or piece for each size. Work rates: installation, structure, cabling.',
            'PDF makes a price list for a customer or dealer. Items without a full price are left out.'],
          tip: 'Show “Price not complete” first: quotations can’t price an item without a cost, margin and GST.',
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
          steps: ['Chart: the reporting lines. Dashed lines are a guess. Set “reports to” in HR → People to fix them.', 'By branch: every location with its managers, staff and field teams.'],
          tip: 'Add branches under Settings, Branches.',
        },
      },
      {
        href: '/dashboard/hr', label: 'HR', icon: IdCard, module: 'module_hr',
        keywords: 'hr hiring recruitment candidate interview proxy cover leave absent shift roster notice period resignation termination exit firing',
        help: {
          what: 'People, hiring, leave, shifts, and exits with their notice period.',
          steps: ['People: what each one does, who they report to and their usual shift.', 'Hiring: openings, and candidates from applied to hired, with interviews.',
            'Leave: say yes or no to what people ask for, enter someone who is away, and choose who does their work.', 'Shifts: the weekly roster. Late check-ins are red; Sundays and holidays are free by themselves.',
            'Exits: a resignation or termination with its notice. The login ends with the last working day.'],
          tip: 'Leave, holidays and the weekly day off count the same way in attendance and in payroll.',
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
          tip: 'Rates (PF ceiling, ESI limit, PT slabs, tax slabs) are in Payroll settings. Check them with your auditor.',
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
          what: 'Subcontractors and crews: their rates, the jobs given to them, and what we owe.',
          steps: ['Add one with their phone and the work they do, then their rates.',
            'Give a job on a project. The amount is worked out from the rates of that day.',
            'When the work is done, say how it went, then pay. The part held back is paid when you release it.'],
          tip: 'A payment entered by mistake is removed with a reason.',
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
          what: 'Vehicles, tools, test equipment and safety gear: who has each one, what it is worth, and which papers run out.',
          steps: ['Add each one with its price, and for a vehicle the insurance, registration, fitness and pollution dates.',
            'Hand out: pick the person and when it should come back. They get a note in the bell.',
            'Take back: say how it is, and whether it needs a repair first.',
            'Service done: note what was done, the cost and the next date. The cost can go to Accounts at the same time.',
            'Lost, scrapped or sold? Mark it so under the … button. It stays in the reports.'],
          tip: 'Print the QR code and stick it on the tool. A phone camera then opens its page.',
        },
      },
    ],
  },
  {
    id: 'money', label: 'Finance & insights', items: [
      {
        href: '/dashboard/credits', label: 'Accounts', icon: CreditCard, module: 'module_credits',
        keywords: 'credits receivables payments expenses dues outstanding ageing promise collection overdraft od cash in hand bank balance gst receipt petty fixed costs recurring monthly rent eb electricity internet software subscription insurance renewal auditor',
        help: {
          what: 'Cash in hand, the bank balance, every rupee in and out, what customers still owe, and the GST to pay.',
          steps: ['Money received: pick the customer’s bill, and it comes off what they owe. Interest, loans and advances go under “Something else”.',
            'Money paid out: petrol, transport, marketing, a supplier, GST. Say how it was paid, so cash and bank stay right.',
            'Fixed costs: enter the rent, EB, software or insurance once, with its day. You are reminded before it is due, one press on Paid puts it in the expenses, and missed months stay on the list.',
            'Count the cash or enter the bank balance now and then. It should match; if not, something wasn’t entered.',
            'Customer dues is one line per customer, the ones to ask today first. Tap one to call or remind them, note when they promised to pay, or record a payment.',
            'An overdraft shows its limit, what is used and what is left, each on its own.',
            'Say which branch a cost is for, or that all of them share it. Transport or labour for a site goes on its project.',
            'GST lists what is wrong in items and bills: a missing or ended rate, a wrong GSTIN.'],
          tip: 'Payments entered on a sale or a project are already here. If something looks entered before, you are asked first.',
        },
      },
      {
        href: '/dashboard/odoo-match', label: 'Match with Odoo', icon: GitCompareArrows, module: 'module_credits',
        keywords: 'odoo reconcile reconciliation match invoices payments credit notes difference compare tally',
        help: {
          what: 'Odoo’s invoices, credit notes, supplier bills and payments beside the ones entered here. Whatever isn’t the same in both is listed until someone settles it.',
          steps: ['Pick a kind at the top. The number beside it says how many are still to settle.',
            '“Maybe the same” has only the amount in common: say if it is one or two.',
            'A bill that is only in Odoo can be added here as a due. A payment that is only in Odoo can be recorded on the bill it pays.',
            'Right as it is? “Leave it” with a word why, and it isn’t listed again.',
            'Admins: “Count Odoo’s money in Accounts” adds what is only in Odoo to customer dues, money in and money out, each once.'],
          tip: 'Nothing is ever changed in Odoo. Odoo’s own link opens the record there.',
        },
      },
      {
        href: '/dashboard/loans', label: 'Loans', icon: HandCoins, module: 'module_loans',
        keywords: 'loan emi interest bank borrowing od cc working capital term vehicle',
        help: {
          what: 'The company’s loans: what is still owed, EMIs, interest paid this year and the interest still to come.',
          steps: ['Add a loan with the amount, rate and tenure. The EMI is worked out for you.', 'Record each EMI (or a prepayment); it is split into interest and principal.',
            'The schedule shows every EMI left; you get a note 3 days before each one.',
            'An overdraft is a loan of the type “OD / CC limit”: enter the limit, and now and then what is used today. Payments made through it are added by themselves.'],
        },
      },
      {
        href: '/dashboard/alerts', label: 'Alerts', icon: AlertTriangle, module: 'module_alerts',
        keywords: 'leakage risk margin',
        help: {
          what: 'Projects that lose money or are late: thin profit, material that went missing, unpaid bills, too many days.',
          steps: ['The ones to act on first are at the top.',
            'Open a project to see what is wrong and what to do about it.',
            'The limits behind the alerts are set with the button at the top.'],
        },
      },
      {
        href: '/dashboard/reports', label: 'Reports', icon: BarChart3, module: 'module_reports',
        keywords: 'export excel pdf analysis',
        help: {
          what: 'Every report on sales, money, projects, stock and people, for any period, as Excel or PDF.',
          steps: ['Pick a report, then the period and the branch.',
            'Some have parts: tap the tabs above the table.',
            'Download gives the same figures as Excel or PDF.'],
          tip: 'The figures are the same as on the pages they come from. If two don’t match, tell us.',
        },
      },
      {
        href: '/dashboard/daily-summary', label: 'Daily summary', icon: Sunset, module: 'module_ceo_dashboard', whole: true,
        keywords: 'daily report ceo day today evening revenue expenses collections profit whatsapp automatic',
        help: {
          what: 'One day on one page: sales, money received, spending and profit, what is in hand, and what needs a look.',
          steps: ['It opens on today, worked out from what is entered so far. The arrows go to other days.',
            'Every evening the day is kept as it stood, and you get a note in the bell with the figures.',
            '“Share” sends it as a message.',
            'Admins choose the hour under “Every evening”, and the phone numbers that get it on WhatsApp.'],
          tip: 'Something entered late? Open that day and tap “Work it out again”.',
        },
      },
      {
        href: '/dashboard/branch-profit', label: 'Branch profit', icon: Store, module: 'module_ceo_dashboard',
        keywords: 'branch wise profitability erode salem karur namakkal tiruppur coimbatore profit loss location',
        help: {
          what: 'What each branch sold, what that cost, what the branch spent to run, and what is left.',
          steps: ['Pick the period. The best branch is at the top; red means its costs were more than its profit.',
            'Tap a branch to see how the figure comes about, sale by sale and cost by cost.',
            'Costs that belong to no branch can be shared out by sales with the switch above the list.',
            'Sales or costs without a branch are listed at the top. Give them one on Data check.'],
          tip: 'Set each person’s branch under Users: their salary and what they enter then go to the right one.',
        },
      },
      {
        href: '/dashboard/performance', label: 'Team performance', icon: Trophy, module: 'module_reports',
        keywords: 'employee performance dashboard staff sales visits installations calls marks kpi',
        help: {
          what: 'What each person sold, whom they visited and called, the installations they were part of, and their daily reports.',
          steps: ['Pick the period, and what to order by: sales, visits, installations, calls or daily reports.',
            'Tap a person for their last six months and a list of everything they did.',
            'Managers give a mark once a month, with a note.'],
          tip: 'Nothing is typed for this page. It counts what people enter in their work.',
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
          tip: 'Investors sign in on the normal sign-in page. They see totals only. Never customer names or phone numbers.',
        },
      },
      {
        href: '/dashboard/expansion', label: 'Expansion', icon: MapPin, module: 'module_expansion', badge: 'location_review_count',
        keywords: 'branch district market',
        help: {
          what: 'Which district has the best case for the next branch, from our own projects and sales.',
          steps: ['The list shows every district we work in, the best case first.',
            'Open one to see what speaks for a branch, and whether it would pay for itself.',
            'Projects without a district are listed on top. Type it in and they count.'],
          tip: 'Distances need the position of each branch, under Settings, Branches.',
        },
      },
    ],
  },
  {
    id: 'settings', label: 'Settings', items: [
      {
        href: '/dashboard/company-profile', label: 'Company profile', icon: Building2, module: 'module_company',
        help: {
          what: 'Your company name, logo, address, GSTIN, bank details and invoice numbering, used on every PDF.',
          steps: ['Fill in every field once and save.', 'Upload a clear logo; it appears on quotations and invoices.'],
        },
      },
      {
        href: '/dashboard/users', label: 'Users', icon: UserCog, module: 'module_users',
        keywords: 'staff accounts employees',
        help: {
          what: 'Everyone who can sign in, their role and their branch.',
          steps: ['New user: name, email, role and a first password. They choose their own after signing in.', 'Choose branches to limit what they see. None chosen means every branch. What they enter, and their salary, count for their branch.',
            'When someone leaves, switch the login off. Everything they entered stays. A login is deleted only when it was made by mistake.', '“Mark for the month” gives 1 to 5 stars; it shows in Team performance.'],
          tip: 'There is always at least one admin: the last one can’t be switched off or changed.',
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
        href: '/dashboard/locations', label: 'Branches', icon: Map, module: 'module_locations',
        keywords: 'branch warehouse',
        help: {
          what: 'Our branches and warehouses, and who works at which.',
          steps: ['Add each branch with its district and its position on the map.',
            'Tap a person to choose where they work. They then see that branch’s projects, stock and sales only.'],
          tip: 'With its district set, a branch gets the projects of that district by itself.',
        },
      },
      {
        href: '/dashboard/pricing-config', label: 'Settings', icon: SlidersHorizontal, module: 'module_settings',
        keywords: 'config pricing rounding cash round off interest target google drive connect',
        help: {
          what: 'A few company-wide basics: how totals are rounded, overdue interest, the monthly sales target, and the Google Drive connection.',
          steps: ['Tap a value, change it and press the tick.', 'Connect Google Drive once so site photos are copied there automatically.'],
          tip: 'Item prices, package prices and work rates are in Price list.',
        },
      },
      {
        href: '/dashboard/odoo', label: 'Odoo sync', icon: CloudDownload, module: 'module_odoo_sync',
        keywords: 'odoo import sync erp contacts products crm leads quotations api key',
        help: {
          what: 'Copies contacts, products, CRM leads, quotations, purchase orders, invoices, bills and payments from Odoo into Sensoper. One way, nothing in Odoo changes. It runs every hour and whenever you press Sync.',
          steps: ['An admin pastes the Odoo address and an API key, then presses Connect and test.', 'Switch on what should come in and press Preview to see it first.', 'Press Sync everything now. Use Set up to map stages and salespeople, or add extra Odoo fields.', 'Each Odoo company goes with the branch of the same name. Correct one under “Odoo companies and our branches”.', 'Add any other Odoo table (Studio or custom apps) to see and download it here.'],
          tip: 'If you change a field in Sensoper, the next sync keeps your change. Archived Odoo records never come in; anything deleted or archived in Odoo later is removed here, or kept and marked when Sensoper work depends on it (stock, sales, notes).',
        },
      },
      {
        href: '/dashboard/terms', label: 'Terms & conditions', icon: ScrollText, module: 'module_terms',
        help: {
          what: 'The terms printed on quotations, invoices and AMC documents, with version history.',
          steps: ['Edit a template and save. A new version is kept.', 'Mark one template active per document type.'],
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
          what: 'Let AI agents (Claude, ChatGPT, n8n or your own) read and work with Sensoper. Each one as a chosen login, with only the access you give it.',
          steps: ['Switch on “Let AI agents connect”.', 'Claude or ChatGPT: copy the connector address, add it as a custom connector in the app, then press Allow when Sensoper asks.',
            'Your own tools and n8n: Keys & scripts → Add an API key → copy the key once.', 'Approve what an agent asks for (deletes, logins, bank details, anything customers see) from the bell or the list at the top.',
            'Pause or revoke any agent with one click; Activity lists every call.'],
          tip: 'An agent works as the login you choose, so that login’s permissions and branches apply. Start with Read only. The AI can’t approve its own requests. Only you, in Sensoper.',
        },
      },
      {
        href: '/dashboard/security', label: 'My login & security', icon: LockKeyhole, module: 'module_security',
        keywords: 'password two factor',
        help: {
          what: 'Change your password and turn on two-step sign-in for your own account.',
          steps: ['Change your password if asked to, or every few months.', 'Turn on two-factor sign-in with an authenticator app for extra safety.'],
        },
      },
    ],
  },
];

// Older records that make the figures wrong; admins only ("admin_only" is a key no role has).
const DATA_CHECK = {
  href: '/dashboard/data-check', label: 'Data check', icon: SearchCheck, module: 'admin_only',
  keywords: 'data check mistakes wrong figures duplicate gst cost correct clean up fix balance',
  help: {
    what: 'Older records that make the figures wrong: receipts typed as a balance, costs with GST in them, the same purchase twice, wrong GST rates, sales without a branch, and more.',
    steps: ['Open a line to see what was found and why it matters.', 'Tap the button to put it right, or “It’s right” to leave it as it is.', 'Look again after a big import or at the end of a month.'],
    tip: 'Nothing changes until you tap, and every correction is in the Activity log.',
  },
};

// The CEO report: the business on one page, for owners and managers.
const CEO_REPORT = {
  href: '/dashboard/ceo-report', label: 'CEO report', icon: PieChart, module: 'module_ceo_dashboard',
  keywords: 'ceo owner business health dashboard revenue profit cash collections pipeline branches kpi',
  help: {
    what: 'The whole business on one page: sales, collections, cash, the pipeline, projects, purchases and stock, with the trend and how each branch is doing.',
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
  '/dashboard/support': 'Customer support',
};

// The menu: grouped by the job, in the order a day goes. `blurb` is shown under the section name when it's open.
const GROUPS = [
  { id: 'home', label: 'Home', hrefs: ['/dashboard'] },
  { id: 'myday', label: 'My day', icon: Sun, blurb: 'Attendance, your daily report, calendar and pay',
    hrefs: ['/dashboard/attendance', '/dashboard/daily-report', '/dashboard/calendar', '/dashboard/my-pay', '/dashboard/help-desk'] },
  { id: 'sell', label: 'Sell', icon: ShoppingCart, blurb: 'From enquiry to bill',
    hrefs: ['/dashboard/leads', '/dashboard/whatsapp', '/dashboard/quotations', '/dashboard/sales', '/dashboard/ecommerce', '/dashboard/customer-offers', '/dashboard/website'] },
  { id: 'projects', label: 'Projects & sites', icon: FolderKanban, blurb: 'Solar installations, start to handover',
    hrefs: ['/dashboard/projects/new', '/dashboard/projects', '/dashboard/subsidy', '/dashboard/approvals', '/dashboard/site-diary', '/dashboard/readings', '/dashboard/audits'] },
  { id: 'service', label: 'After-sales service', icon: RefreshCw, blurb: 'AMC visits and customer complaints',
    hrefs: ['/dashboard/amc', '/dashboard/support'] },
  { id: 'stock', label: 'Stock & buying', icon: Package, blurb: 'What we have, buy and send out',
    hrefs: ['/dashboard/inventory', '/dashboard/purchase-inbound', '/dashboard/delivery-outbound', '/dashboard/serials', '/dashboard/pricelist', '/dashboard/inventory/kits',
      '/dashboard/vendors', '/dashboard/brands', '/dashboard/returns'] },
  { id: 'money', label: 'Money', icon: Wallet, blurb: 'Cash, credits, expenses and loans',
    hrefs: ['/dashboard/credits', '/dashboard/odoo-match', '/dashboard/loans', '/dashboard/investors'] },
  { id: 'reports', label: 'Reports', icon: BarChart3, blurb: 'How the business is doing',
    hrefs: ['/dashboard/ceo-report', '/dashboard/daily-summary', '/dashboard/branch-profit', '/dashboard/performance', '/dashboard/reports', '/dashboard/alerts', '/dashboard/expansion', '/dashboard/data-check'] },
  { id: 'team', label: 'Team', icon: Users, blurb: 'People, pay, partners and tools',
    hrefs: ['/dashboard/hr', '/dashboard/hr?tab=pay', '/dashboard/org-structure', '/dashboard/teams', '/dashboard/partners', '/dashboard/assets'] },
  { id: 'settings', label: 'Settings', icon: SlidersHorizontal, blurb: 'Company, people’s access and connections',
    hrefs: ['/dashboard/company-profile', '/dashboard/users', '/dashboard/permissions', '/dashboard/locations', '/dashboard/pricing-config',
      '/dashboard/terms', '/dashboard/form-tabs', '/dashboard/odoo', '/dashboard/ai-agents', '/dashboard/vault', '/dashboard/audit-logs', '/dashboard/security'] },
];

const BY_HREF = Object.fromEntries([...RAW_SECTIONS.flatMap((sec) => sec.items), CEO_REPORT, DATA_CHECK].map((i) => [i.href, { ...i, label: RENAME[i.href] || i.label }]));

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
    help: { what: 'One score out of 100 for the company, made of six parts, and what is pulling it down.', steps: ['Read the lowest parts first; tap one to open the page behind it.', 'A part with no records is left out of the score, not counted as zero.', 'Save a monthly snapshot to follow the score over time.'] },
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

/** Is this menu item visible? Settings → Permissions decides (admins see everything). `whole` pages are about the whole company, so
 *  not for someone who works for some branches only. */
export function canSee(item, role, perms, branches) {
  if (role === 'admin') return true;
  if (!perms || (item.whole && branches?.length)) return false;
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
