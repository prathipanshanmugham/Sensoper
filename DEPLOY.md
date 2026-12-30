# Deploying Sensoper (Hostinger VPS · quote.sensoper.in)

Your server already has `/root/Sensoper/deploy.sh`. It pulls the code, installs backend packages, builds the frontend,
copies the build to `/var/www/sensoper`, restarts the `sensoper` service and checks the live bundle. This release needs
nothing new installed.

## This release: Fixed costs (December 2026)

No new packages, no server settings. Records are only added to. On the server, as root:

    cd /root/Sensoper/backend
    URL=$(grep -m1 '^MONGO_URL=' .env | cut -d= -f2- | tr -d "\"'\r")
    DB=$(grep -m1 '^DB_NAME=' .env | cut -d= -f2- | tr -d "\"'\r")
    mongodump --uri="$URL" --db="$DB" --gzip --archive=/root/sensoper-before-fixed-costs.gz && /root/Sensoper/deploy.sh

At its first start the list of fixed costs begins with the rent, EB, software, auditor and the like that were typed as expenses in the last
year, each with the payments that are in. Then, once, under **Money → Accounts & cash → Fixed costs**:

1. Open each one: is the amount, the day and how often it comes right? EB is taken as every 2 months.
2. **Enter what was paid** for the months that were missed, or say that a month wasn't due.
3. **Add** what isn't there yet: insurance, internet, domain, software, memberships.

To go back: press Revert on the pull request in GitHub and deploy again. Payments entered here are ordinary expenses, so they stay.

## Earlier release: Odoo's books matched, real project cost, WhatsApp, each branch and each day (December 2026)

No new packages, no server settings. New records are only added to, but take a copy of the database first. On the server, as root:

    cd /root/Sensoper/backend
    URL=$(grep -m1 '^MONGO_URL=' .env | cut -d= -f2- | tr -d "\"'\r")
    DB=$(grep -m1 '^DB_NAME=' .env | cut -d= -f2- | tr -d "\"'\r")
    mongodump --uri="$URL" --db="$DB" --gzip --archive=/root/sensoper-before-books.gz && /root/Sensoper/deploy.sh

It deploys only when the copy was made. If `mongodump` isn't there: `apt install mongodb-database-tools`, or take a snapshot in hPanel (VPS → Snapshots).
To go back: press Revert on the pull request in GitHub, put the copy back with
`mongorestore --uri="$URL" --gzip --drop --archive=/root/sensoper-before-books.gz`, and deploy again.

At its first start it switches on two more parts of the Odoo sync, invoices and payments. Products are read again once, because those that
share a code in Odoo had folded into one item here: expect more items in stock. Orders are read again too, so each goes to the branch of
its Odoo company and finds its items. This happens with the next hourly sync, or at once with **Settings → Odoo sync → Sync everything now**.

### Do once after deploying (as admin)
1. **Sync everything now**, then check **Odoo companies and our branches** on the same page.
2. **Money → Accounts & cash:** enter what is used of the overdraft today.
3. **Leads → Give them days:** older open leads get a day to call, spread over the coming days.
4. **Money → Match with Odoo:** go through what differs. When it is settled, switch on **Count Odoo's money in Accounts**.
5. **Settings → Users:** give each person their branch. **Settings → Branches:** the district of each.
6. **Reports → Data check:** items that are here twice (ours and Odoo's), records without a branch, doubles, GST rates, site costs that
   aren't on their project.
7. **Inventory:** on panels, DCR or NDCR and the warranty years; the same years on inverters and batteries.
8. **Subsidy & meter → Days and person:** who looks after the papers.
9. **Reports → Daily summary → Every evening:** the hour, and who gets it on WhatsApp.

### WhatsApp: linking the number (once)
Meta lets only its partners link a number that stays in the WhatsApp Business app (Coexistence). Two ways, both under
**Sell → WhatsApp → Connection**:
- **360dialog** (a Meta partner, monthly fee): sign up there with the number, choose Coexistence, scan the QR code with the phone, share
  contacts and chats, make an API key and paste it in Sensoper within a week.
- **Meta directly**, when a Tech Provider has linked the number for you: phone number ID, account ID, token and app secret.

The number must have been used in the WhatsApp Business app for at least a week, and the app opened at least every 13 days afterwards.
Messages written in the app stay free; Meta charges for approved messages sent from here. Reminders are off until switched on.
Managers can open WhatsApp; staff can when you allow it under Permissions.

### What works differently
- An open lead can't be left without a day to call.
- What looks like it was entered before is asked about: "Add it anyway" when it really is another one.
- The money a site costs (lorry, labour) is entered for its project, and counts in its profit.
- Receiving panels and inverters asks for their serial numbers; they can be added later.

## Earlier release: every number has one source, and every page is rebuilt around it (December 2026)

No new packages, no server settings. It touches every part of the ERP, so take a copy of the database first. On the server, as root:

    cd /root/Sensoper/backend
    URL=$(grep -m1 '^MONGO_URL=' .env | cut -d= -f2- | tr -d "\"'\r")
    DB=$(grep -m1 '^DB_NAME=' .env | cut -d= -f2- | tr -d "\"'\r")
    mongodump --uri="$URL" --db="$DB" --gzip --archive=/root/sensoper-before-dec2026.gz && /root/Sensoper/deploy.sh

It deploys only when the copy was made. If `mongodump` isn't there: `apt install mongodb-database-tools`, or take a snapshot in hPanel (VPS → Snapshots).
To go back: press Revert on the pull request in GitHub, put the copy back with
`mongorestore --uri="$URL" --gzip --drop --archive=/root/sensoper-before-dec2026.gz`, and deploy again.

At its first start it corrects older records by itself, once (a few seconds; the log lists them as "correction …"): the day each
order was won, the full price on saved quotations, one word for unpaid dues, item categories from Odoo, made-up phone numbers and
addresses, and the logo, which was still fetched from another company's server. No customer's price changes.

### Do once after deploying (as admin)
1. **Reports → Data check.** Older records that make the figures wrong, each with a button to put it right: receipts typed as a
   balance, payments that don't say how they were paid, the same purchase in Odoo and here, costs typed with GST in them, items
   sold below cost, the company's PAN. Nothing changes until you tap.
2. **Money → Accounts & cash.** Enter today's balance of the bank and the overdraft, and count the cash. From then on they follow every
   receipt and payment.
3. **Price list → Price not complete.** Items without a cost, margin or GST can't be quoted. ₹1 counts as no price.
4. **Terms & conditions.** Write yours. Until then quotations carry a short standard text and invoices none.
5. **Settings → Branches.** Put each branch on the map: distances and the expansion page use it.
6. Record what customers paid on finished projects that still show a balance, and put a price on maintenance contracts without one.

### What works differently
- **Subsidy.** A PM Surya Ghar subsidy goes from the government to the customer's bank account. It is no longer taken off your
  revenue, your GST invoice or what the customer owes. Quotations show both: what they pay you, and their cost after the subsidy.
- **Saved quotations keep their price** until someone asks for today's prices. Without a price or a GST rate they can't be
  approved (an admin can, and it is noted). Changing an approved one asks for approval again only if the price or the work changes.
- **GST invoice.** Always comes to the quoted price. A wrong one is cancelled with a reason and made again. Direct sales print one too.
- **Deliveries take goods out of stock** (a switch on the form, on by default) and put them back when cancelled.
- **Purchases.** GST per line, part receipts, and one tick for "this price includes GST", so a cost never carries GST twice.
- **Money** is entered against what it pays: a bill, a sale, a project, a contract. Mistakes are removed with a reason and stay on record.
- **Leave** is asked for on the Attendance page and decided in Approvals. Attendance and pay count the same working days.
- **Approvals** never shows you your own request, except to an admin.
- **Leads** follow their quotation: quoted, won, or open again when it is taken back.
- **Changing a password** signs out every other device. New passwords need 8 characters.
- **Files that were readable without signing in** (the company's bank account and PAN) no longer are.

Permissions stay as you set them.

## Earlier release: easier menu, cash in hand by itself, store sales bill on confirm, more from Odoo, CEO report

No new packages, no server settings. On the server, as root:

    /root/Sensoper/deploy.sh

What changes for people:
- **Menu.** Pages are grouped by the job: My day, Sell, Projects & sites, After-sales service, Stock & buying, Money,
  Reports, Team, Settings. One group opens at a time (the one you're in opens by itself). **Pinned** sits at the top:
  point at any page and tap the star. A few names are plainer ("Accounts & cash", "Targets & rounding",
  "Ask for help", "Customer complaints").
- **Cash in hand updates itself.** Expenses now ask **Paid by** (Cash / UPI / Bank / Card / Cheque; Cash is ticked).
  Cash in hand = the last cash count − cash expenses + cash received on sales, project payments and credits since
  then. Accounts shows every movement since the count; **Count cash** records a fresh count and starts again from it.
  Count the cash once after deploying so it starts from the right amount.
- **Store sales.** Material quotations have a **Store sale** switch (on by default). **Customer said yes** on a store
  sale opens **Confirm & bill**: what was paid now (the rest goes on credit) and how it leaves the store — the Direct
  sale, GST invoice and stock out happen there and then. "Just mark confirmed" is still there for later billing.
  Quotations for projects or B2B supply: switch Store sale off. "Accepted" is now called "Confirmed".
- **Odoo.** New **Purchase orders** sync: Odoo RFQs and POs show in Purchases, read-only, with what's been received.
  Orders confirmed in Odoo now also show in **Direct sales** and the reports with Odoo's number (no second invoice, no
  stock change); cancelled in Odoo → cancelled here. **Bring in more of Odoo** lists everything else that Odoo has
  (invoices, payments, employees, projects, timesheets, custom apps…) with record counts; tick and sync.
  Switch on Purchase orders under Settings → Odoo sync after deploying.
- **Archived in Odoo = not synced.** Only active Odoo records come in (lost CRM leads are archived in Odoo, so they stay
  out too). **Deleted or archived in Odoo later = removed from Sensoper** on the next sync. A record Sensoper work depends
  on is kept and marked instead: a product with stock or used in a sale/quote/PO, a customer with Sensoper sales or
  credit, a vendor with Sensoper POs, a lead with notes, calls or quotations (closed as "Removed in Odoo"); a record that
  was already in Sensoper before it was linked is only unlinked. Quotations, orders and POs copied from Odoo are simply
  removed. If it comes back in Odoo, it comes back here. Safety: if Odoo returns nothing, or more than half of a list
  would go, nothing is removed and the run says why ("Check every record again" confirms a big removal).
- **CEO report** (Reports → CEO report, also Home → CEO report): revenue with its 12 months and the monthly target,
  money received, gross profit, spending, cash in hand and dues, then month by month, where revenue came from, the
  pipeline, dues by age, spending, branches, who sold most, projects and stock — for this month, last month, the
  quarter, the financial year or any dates, any branch, with a PDF. The older Health Score view is still at
  /dashboard/health-score.

## Earlier release: Odoo sync (Odoo → Sensoper, one way)

No new packages, no server settings. On the server, as root:

    /root/Sensoper/deploy.sh

Then, as admin: **Settings → Odoo sync**.
1. In Odoo: your name (top right) → My Profile → **Account Security** → **New API Key** → name it "Sensoper sync",
   pick the longest duration (Odoo allows at most 3 months) and copy the key.
2. In Sensoper: paste the Odoo address (e.g. `https://yourcompany.odoo.com`) and the key, add the login email for Odoo 18
   or older, and press **Connect and test**. The key is checked before it's saved, stored encrypted, and never shown again.
3. Switch on Contacts, Products & prices, CRM leads and Quotations & orders. **Preview** shows what would change;
   **Set up** maps Odoo stages and salespeople and adds extra (custom/Studio) Odoo fields. **Add an Odoo table** copies
   any other Odoo table to look through and download as CSV.
4. Press **Sync everything now**. "Sync every hour" keeps it up to date after that.

How it behaves:
- Nothing in Odoo is ever changed. Only records changed since the last sync are read ("Check every record again" re-reads all).
- If someone edits a copied field in Sensoper, later syncs keep that edit; Odoo only updates fields nobody touched here.
- Odoo quotations and orders come in read-only with Odoo's own totals (violet "Odoo" tag). Copy one to quote it in Sensoper.
- Leads show a "From Odoo" box (Odoo stage, salesperson, extra fields, Open in Odoo). Quotation customer names now
  suggest customers already in Sensoper, including the ones from Odoo.
- Odoo 14–19 work (JSON-2 on Odoo 19, JSON-RPC on older). Odoo Online needs the Custom plan for API access.
- Odoo keys expire within 3 months: the page warns from day 75. Make a new key and paste it under "Change / new key".

Permissions: a new page, **Odoo sync**. Admins connect Odoo; managers can view it by default; give "edit" to anyone who
should run syncs or change what comes in. The AI connector needs a person's approval to change the connection or start a sync.

## Earlier release: Leads (CRM), material quotations and keyboard shortcuts

No new packages, no server settings. On the server, as root:

    /root/Sensoper/deploy.sh

What's new:
- **Leads** (Sales & projects → Leads): every enquiry in one list — calls, walk-ins, WhatsApp, referrals, IndiaMART /
  JustDial, ads and the website. Overdue and today's follow-ups come first; Call and WhatsApp in one tap; log a call in
  two taps; follow-ups ring in the owner's bell at the time set; board view to drag leads through the stages. Website
  enquiries now land here (the Website page keeps the shop, testimonials, stores, logins and pop-ups).
- **Material quotations**: itemised quotes picked from stock (type, Enter, quantity), HSN, discounts, CGST + SGST or
  IGST, a branded PDF, WhatsApp, revisions (R1, R2…) and "Make the sale", which opens Direct sales filled in and marks
  the quotation sold and the lead won. Cost and margin show only to people who can see the Price list — never on the PDF.
- **Shortcuts**: Ctrl+K (⌘K) searches pages, leads, quotations, projects and stock with prices; N new lead; Q new
  quotation; G then a letter to go somewhere; / search on the page; ? lists them all.

Permissions (Settings → Permissions): two new pages, **Leads** and **Material quotations**. Staff can view, add and edit
by default and see only their own leads and quotations (plus leads nobody has taken); managers see everyone's. Optional
default terms for quotations: Terms & conditions → "Material quotation".

## Earlier release: bug sweep, security fixes and a safer AI connector

No new packages. On the server, as root:

    /root/Sensoper/deploy.sh
    bash /root/Sensoper/website/deploy/enable-on-quote.sh

The second line refreshes the nginx settings for quote.sensoper.in. They now also stop other websites from showing the
ERP inside a frame (clickjacking), which protects the AI-agent switches and approval pages. It keeps a backup and puts it
back if nginx doesn't accept the change.

Nothing else to set. Two server settings now behave more safely without any change from you (see "Every release"):
`CORS_ORIGINS` unset or `*` means same-site only, and without `ADMIN_PASSWORD` no admin is ever created with a built-in
password (your existing admin isn't affected).

### Fixed in the ERP
GST at 0% charged 18%; GST before the bill discount; a received purchase order could be received again (double stock);
returns and reopened orders put stock back twice; paid credits stayed open; invoice dates and financial years in UTC;
CGST+SGST off by a paisa; IGST decided by exact state text; a double-click made two project invoices; check-out after
midnight; interest-only loan payments; other branches' records opened by id; search boxes crashing on symbols; server
errors on bad input; and the public file address handing out the vault key and audit archives.

### Fixed on the ERP screens (every page checked as admin, manager, staff and on a phone)
"Today" and "This month" were a day behind before 5:30 AM IST; direct sales saved 0% GST as 18% and an empty quantity
as 1; Approve on a purchase order did nothing (or sent another PO's form); deliveries lost their stock links on edit;
Locations was empty for a non-admin given access; negative amounts and blank names were accepted in partners, assets,
users, terms, inventory, readings and support; several saves failed with no message; Generate Invoice showed on
unapproved projects; the form builder could delete the built-in Customer and Location steps; the first-run help tip
blocked the top-right buttons; support and company-login times showed 5h30m behind; and raw error lists could crash a page.

### AI connector (Claude / ChatGPT)
The Claude connector you already use keeps working: no reconnecting.
- **Settings → AI agents** opens with a *Connect Claude or ChatGPT* panel: the address to paste and three steps per app.
  Each agent shows when it was last used and its calls today, with **Pause** and **Revoke** buttons.
- When Claude wants to **delete, change many records at once, touch logins or passwords, change bank or company
  details, end someone's employment, or change anything a customer or the public sees**, nothing happens until you
  approve it **in Sensoper**: Claude gives you a link, the bell shows it, and Settings → AI agents lists it at the top.
  The approval page shows every value that will change (old → new). Press **Approve** (or **Decline**), then tell Claude
  to go ahead. Claude can't approve its own requests.
- **Activity** can be filtered: changes, asked for approval, refused, failed, by words and by day.
- Pausing an agent or switching agents off stops it at once; resuming works without connecting again.
- If an old sign-in token is ever used twice, Sensoper signs that connection out and says so on its card. Connect it
  again from Claude.

For your own scripts or n8n using an API key: those calls answer 403 until you send them again with the header
`X-Sensoper-Confirm: yes`. Claude and ChatGPT can't use this header.

Smoke test after deploy: in Claude, ask "Which vendors do we have?" (works as before), then "Delete vendor X": Claude
answers that it is waiting for your approval, the bell shows it, and after you approve and say "go ahead" it runs once.
Settings → AI agents → Activity shows both.

## Earlier release: shop.sensoper.in, five systems, brands, testimonial videos, store pickup

No new packages and no new server settings. On the server, as root:

    /root/Sensoper/deploy.sh
    bash /root/Sensoper/website/deploy/enable-on-quote.sh

The second line refreshes the website's nginx settings on quote.sensoper.in so testimonial videos of up to 100 MB can be
uploaded. It keeps a backup and puts it back if nginx doesn't accept the change.

### 1. shop.sensoper.in (once)
1. At your domain's DNS provider, add an **A record**: name `shop`, value `76.13.246.159` (this server). Delete any
   other A, AAAA or CNAME record for `shop`. Don't touch the records for `sensoper.in`, `www`, MX or TXT: the main
   site and email stay as they are.
2. After 10–30 minutes, on the server:

       bash /root/Sensoper/website/deploy/enable-shop.sh

   It checks that shop.sensoper.in points here (and stops, changing nothing, if not yet), adds the shop's nginx site,
   tests it and gets the https certificate. The shop's Home and other links go to quote.sensoper.in.
3. In the ERP, **Website → Pop-ups & settings**: set **Shop address** to `https://shop.sensoper.in` and save. From then on
   every Shop link on the website opens shop.sensoper.in, and old quote.sensoper.in/shop/ links go there too. Until you
   set it, the shop stays at quote.sensoper.in/shop/.

To take it off again: clear the Shop address, then `bash /root/Sensoper/website/deploy/enable-shop.sh --undo`.

### 2. Fill it in, in the ERP
- **Brands** (Stock & purchase → Brands): add the brands you sell or fit as **Dealership** or **Distribution**, with
  their logo and a category (Panels, Inverters, Batteries, Pumps…). They show on the website by default; our own brands
  show only when you switch **Show on the website** on.
- **Pickup stores** (Website → Pickup stores): for each branch customers can collect from, **Set up pickup**: the name
  customers see, address, phone, opening hours and the map pin. For the pin, open the store in Google Maps, long-press
  it and paste the numbers (for example `11.2712, 77.5845`). With a pin, **Find the nearest store** and **Directions**
  work for that store.
- **Testimonials** (Website → Testimonials): **Add testimonial** with the customer's name, place, system and one line
  in their words, and either a YouTube link or an uploaded video (MP4 from a phone works everywhere; up to 100 MB).
  The section appears on the website once one is live.

### 3. Check
- https://quote.sensoper.in: five system cards; your brands; the testimonials once added.
- Put something in the cart, choose **I'll pick it up**, tap **Find the nearest store**, send the order with your own
  number. It shows in Website → Leads with the store.
- https://shop.sensoper.in: the shop, with **Home** going back to quote.sensoper.in.

## Earlier release: the website and the ERP on quote.sensoper.in

Until sensoper.in's DNS moves to this server, the website runs on quote.sensoper.in, next to the ERP:

- `https://quote.sensoper.in/` is the website. `/shop/` is the shop and `/account/` is customer login.
- `https://quote.sensoper.in/login` is the ERP, as before. So are `/dashboard` and everything else. The installed ERP
  app on phones still opens the ERP.
- On this address every link stays on it: **Shop** opens `/shop/`, and **ERP login** in the footer opens `/login`.

No new packages and no new settings. On the server, as root:

    cd /root/Sensoper && ./deploy.sh
    bash website/deploy/deploy-website.sh
    bash website/deploy/enable-on-quote.sh

The last line runs once. It adds one `include` line to the quote.sensoper.in nginx file. It keeps a copy in
`/root/nginx-backups` first, and if `nginx -t` doesn't accept the change, it puts the file back and reloads nothing.
Running it again is safe. To make quote.sensoper.in the ERP only again: `bash website/deploy/enable-on-quote.sh --undo`.

From then on, deploy with `./deploy.sh` and then `deploy-website.sh`. Or add the website line to `deploy.sh` once (step 1
below). Then set the website up in the ERP and check it, as in steps 4 and 5 below, with quote.sensoper.in in place
of sensoper.in.

## When sensoper.in is ready: the website on its own addresses (sensoper.in, shop.sensoper.in)

The backend and ERP deploy as usual (`/root/Sensoper/deploy.sh`). Moving the website to its own addresses needs a
one-time setup: DNS, nginx and SSL. First run `bash /root/Sensoper/website/deploy/enable-shop.sh --undo` (the full
nginx file below has its own shop.sensoper.in block). Once https://sensoper.in shows the website:
- in the ERP, Website → Settings, set **Main website address** to `https://sensoper.in` (Shop address stays
  `https://shop.sensoper.in`);
- run `bash /root/Sensoper/website/deploy/enable-on-quote.sh --undo` so quote.sensoper.in is the ERP only again.

### 1. Copy the website on every deploy (once)
Add this line to `/root/Sensoper/deploy.sh`, after `git pull`:

    bash /root/Sensoper/website/deploy/deploy-website.sh

It copies `website/` to `/var/www/sensoper-site`, then checks the three addresses.

### 2. Point the domains at the VPS (once)
sensoper.in currently runs on Odoo. At your domain's DNS provider:

- Set the **A records** for `sensoper.in`, `www.sensoper.in` and `shop.sensoper.in` to the VPS address. It's the same
  address as `quote.sensoper.in`. For `www` and `shop`, a CNAME to `sensoper.in` also works.
- **Do not change MX or TXT records.** Email and Google verification keep working.
- Changes usually show within an hour.

Don't switch Odoo off until the new site is live and checked.

### 3. nginx and https (once, after DNS has switched)

    sed 's#127.0.0.1:8001#127.0.0.1:3001#g' /root/Sensoper/website/deploy/nginx-sensoper-website.conf \
      > /etc/nginx/sites-available/sensoper-website       # 3001: the port your backend runs on
    ln -s /etc/nginx/sites-available/sensoper-website /etc/nginx/sites-enabled/
    nginx -t && systemctl reload nginx
    certbot --nginx -d sensoper.in -d www.sensoper.in -d shop.sensoper.in

These domains pass only `/api/public/*` and `/api/client/*` to the backend. The ERP stays on quote.sensoper.in.
Use this file as it is. Don't copy the ERP's `location /api/` block into it: that would put the whole ERP API on the
public site. The backend must keep listening on 127.0.0.1 only, so the visitor limits see real addresses. If you ever
put Cloudflare in front, tell me first; the visitor-address setting has to change with it.

### 4. Set it up in the ERP (Sales & projects → Website)
1. **Pop-ups & settings:** check the WhatsApp number. It defaults to the company phone, 9043547047. Turn the price
   estimate in the calculator on or off. It uses Price list → Package slabs, so check those rates first.
2. **Shop:** use **Add product**. Pick a stock item, then set the shop price *including GST* and add a photo. Until a
   product is live, the shop asks visitors what they need, and their answers arrive as leads.
3. **Customer logins:** on any customer's project page → Customer dashboard → **Make customer login**. Then tap
   **Send on WhatsApp**. They sign in at sensoper.in/account and choose their own password.
4. **Permissions:** the new page is called **Website**. Staff can see leads and make logins. Managers can also run
   the shop, pop-ups and settings (the option is "Run the shop, pop-ups and website settings").

### 5. Check after it's live
1. On a phone, open https://sensoper.in. The sky should match the time of day, and the calculator should respond.
   Send yourself a quote request.
2. The request appears under Website → Leads, the bell shows a note, and the menu badge counts it.
3. Open https://shop.sensoper.in, add something to the cart and send an order request. It arrives as a lead marked
   "Shop order".
4. Make a customer login for a test project, sign in at https://sensoper.in/account, set a password and raise a
   service request. It appears in Customer support.
5. The footer's **ERP login** opens https://quote.sensoper.in/login.

## Earlier release: error sweep and a cleaner look

Code-only release with no new settings. Deploy as usual (`/root/Sensoper/deploy.sh`).

On first start, the server fills in the missing stock cost on direct sales saved without one. The log shows
"Direct sales: filled the missing stock cost on N sale(s)" when it does.

**After deploy, check:**
1. Open a few stock items and older projects; they should open without errors.
2. Delete something harmless, such as a test category. The confirmation is an in-app box, not a browser pop-up.
3. Sales → Direct sales → Summary shows real margins.
4. Find any quote warning "margin … isn't a sensible percentage", open its calculator, enter the margin as a %, and
   save it again.
5. On a project with inverter details, **Show** fetches the password, and Settings → Activity log records it.

## Earlier release: payroll & benefits, help desk, and the https fix for Claude connectors

Nothing new to install. After `./deploy.sh`:

### 1. Claude asked for https — fixed
Sensoper used to build the connector address from what nginx passed on. Without `X-Forwarded-Proto` (or `Host`), it
showed `http://…` or `http://127.0.0.1:8001`, and Claude refused it. Now a public address is always https. Opening
**Settings → AI agents** once as admin also saves the address you use, and **Change** there sets it by hand.

To make it certain, add this line to `backend/.env` and restart (`systemctl restart sensoper`):

    PUBLIC_BASE_URL=https://quote.sensoper.in

Then add the connector in Claude: Settings → Connectors → Add custom connector → `https://quote.sensoper.in/api/mcp`.
If Claude says it can't find the sign-in page, add the nginx block from the earlier release below.

### 2. Payroll — first steps (HR → Pay & benefits, admins)
1. **Payroll settings**:
   - Check the professional-tax slabs for your corporation or municipality (Coimbatore, Erode).
   - Add the PF establishment code and the ESI employer code.
   - The PF ceiling is already ₹25,000, from 17 Sep 2026.
2. **Salaries**: set each person's salary, then their UAN, ESI number, PAN and bank account. Mark partners and directors
   *not on payroll*. For anyone paid earlier this year outside Sensoper, enter that income and TDS so the tax estimate
   is right.
3. **Incentives & commission → Commission rules**: add a rule, for example 2% of payments before GST.
4. **Payroll**:
   - Prepare the month, check each line, then approve.
   - Download the bank file, PF ECR and ESI file.
   - Mark it paid. Payslips then appear for everyone under **My pay**.

Payroll is admin-only by default. To give it to an HR person, switch on Payroll in **Settings → Permissions** for their
role, plus *Approve payroll and mark it paid* if they should approve. **Payroll settings → Who can open payroll** can then
limit it to named people.

### 3. Help desk
Everyone can open **Help desk**. As admin, open Help desk → **Settings** and choose who handles each category (IT, HR &
salary, tools, office, app…). A category with one handler sends requests straight to that person; one with none goes to
admins.

### 4. Smoke test
- HR → Pay & benefits → Payroll: prepare this month. Net pay, PF and ESI show, and the files download.
- A staff login: **My pay** shows their payslip once the month is approved. **Help desk** → Ask for help.

---

## Earlier release: AI agents (MCP) and vendor dropdown on purchase orders

Nothing new to install. After `./deploy.sh`:

### 1. nginx — one extra block (for Claude / ChatGPT connectors)
Claude and ChatGPT look for Sensoper's sign-in details at the site root (`/.well-known/…`), which nginx currently sends
to the frontend. Add this next to the `location /api/` block, then `nginx -t && systemctl reload nginx`:

    location ~ ^/\.well-known/(oauth-|openid-configuration) {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }

Only these OAuth addresses go to the backend; `/.well-known/acme-challenge/` (SSL certificate renewal) is untouched.

Check: `curl https://quote.sensoper.in/.well-known/oauth-authorization-server/api` returns JSON (not the app's HTML).
API keys (Claude Code, the Claude API, n8n, scripts) work without this step.

### 2. Switch it on
Sign in as admin → **Settings → AI agents** → switch on **Let AI agents connect**. It is off after deploy, so no key or
connector works until you do.

- **Claude (web, desktop, phone)**: Claude → Settings → Connectors → Add custom connector → name *Sensoper*, address
  `https://quote.sensoper.in/api/mcp` → Connect → Sensoper opens → choose what it may do → **Allow**.
- **Your own agents / n8n / Claude Code**: Settings → AI agents → **Add an agent** → copy the key (shown once) and use
  the ready-made setup on the next screen.

### 3. Smoke test
- Purchases → Purchase orders → *PO without quotes*: the Vendor box is a list you search and pick from.
- Settings → AI agents → Activity lists every call an agent makes.

---

## Earlier release: site photos → Google Drive, site GPS, simpler Settings

### 1. Server settings
Check `backend/.env` on the server (see `backend/.env.example`):

| Setting | Value |
|---|---|
| `VAULT_MASTER_KEY` | Optional now. If it's empty, the server creates `storage/.keys/vault_master.key` on first use. **Back that file up** (or set this variable): it unlocks the keys saved in Settings and the Company logins. |
| `GOOGLE_REDIRECT_URI` | Leave unset. It defaults to `https://quote.sensoper.in/auth/google/callback`, which is already on the Google OAuth client. |
| `GOOGLE_CLIENT_SECRET` | Optional. Easier: paste it in **Settings → Google Drive**. |
| `GOOGLE_CLIENT_ID` | Optional. It defaults to `712570910460-6bsesslamu2umt6sf7mbe7h4a3o82og1.apps.googleusercontent.com`. |

### 2. Google Cloud Console (once)
In the Google Cloud project that owns the client ID:
1. **APIs & Services → Library → Google Drive API → Enable.**
2. **Credentials → the OAuth client → Authorized redirect URIs**: `https://quote.sensoper.in/auth/google/callback` (already added). Under **Authorized JavaScript origins**, add `https://quote.sensoper.in`.
3. **OAuth consent screen**:
   - Add the scope `.../auth/drive.file`.
   - Press **Publish app**. While it says "Testing", Google ends the connection every 7 days. `drive.file` is a non-sensitive scope, so publishing needs no Google review.
   - Or, for a Google Workspace account, choose "Internal".

### 3. Deploy
Merge the pull request on GitHub, then on the server:

    cd /root/Sensoper && ./deploy.sh

Nothing new to install (`httpx` is already in requirements). Check that nginx allows uploads of at least 20 MB
(`client_max_body_size 20m;`, see below). Otherwise larger bill PDFs fail with "413 Request Entity Too Large".

### 4. Connect Google Drive and check it
1. Sign in as admin → **Settings**:
   - Google Drive → paste the whole JSON file you downloaded from Google Cloud Console (or just the client secret) → Save → **Connect Google Drive** → pick the company Google account → Allow.
   You land on a "Connected" page. A folder **Sensoper — Site photos** appears in that Drive.
2. In Drive, share that folder with your team once. Every project folder inside it is shared too.
3. Smoke test on a phone: New project → Location → **Use my location** (the coordinates fill in) → … → Site photos → add a
   couple of photos → Create. Within a few seconds the project page shows a green tick on each photo and an
   **Open Drive folder** link.

---

## Every release

### Before you deploy (once)
Check `backend/.env` on the server against `backend/.env.example`:

| Setting | What it should be |
|---|---|
| `JWT_SECRET` | A long random string (not empty). Keep it unchanged between deploys. |
| `VAULT_MASTER_KEY` | Set, and backed up somewhere safe. |
| `CORS_ORIGINS` | Leave unset (the ERP and website are same-origin through nginx). Only list other sites that must call the API from a browser, e.g. `https://partner.example.in`; `*` is treated as unset. |
| `ADMIN_PASSWORD` | A strong password. Only used to create the first admin when no admin account exists — without it no admin is created (there is no built-in password). |
| `COOKIE_SECURE` | Leave unset (`auto`). |

Make sure nginx passes `X-Forwarded-Proto` to the backend (most configs already do):

    location /api/ {
        client_max_body_size 20m;          # site photos and EB-bill PDFs (nginx's default is 1 MB)
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }

### Deploy
Merge the pull request into `main` on GitHub, then on the server:

    cd /root/Sensoper && ./deploy.sh

### Right after the October restructure release
1. **Change the admin password** (Settings → My login & 2FA). Before this release every restart reset it to the
   default, and that default was written in this public repo, so assume it is known.
2. Sign in and press **Ctrl+Shift+R** once. The app's offline cache updates to v1.2.0 by itself; a hard refresh just
   makes it immediate.
3. Smoke test: Home loads → Daily report → submit a test report → Download PDF → Site diary for a live project → Save.
4. Optional clean-up:
   - `pip uninstall openai` in the backend virtualenv (Sensobrain is gone).
   - In MongoDB: `db.sensobrain_settings.drop(); db.sensobrain_conversations.drop(); db.sensobrain_usage.drop()`

## Rolling back
On GitHub, open the merged pull request and press **Revert**, merge the revert, then run `./deploy.sh` again.
New collections (`daily_reports`, `site_diaries`, `site_photo_uploads`, `integrations`) are only added to, so rolling back loses nothing. Photos already copied to Drive stay in Drive.

## Running the tests
Most tests need no server (in-memory database): `cd backend && pytest tests`.

The HTTP tests create and delete records, so never point them at the live ERP. Run them against a local or staging
copy, with logins from the environment (they skip when these aren't set):

    cd backend && REACT_APP_BACKEND_URL=http://127.0.0.1:8001 TEST_ADMIN_PASSWORD='…' pytest tests/test_daily_reports.py

Site photos, Drive and site GPS need no server or network (fake Google, in-memory database):

    cd backend && pip install mongomock-motor && pytest tests/test_site_photos_drive.py

The test creates `dr_staff…@example.com` users and a "DR Customer …" project. Delete them afterwards, or run it
against a staging database instead.
