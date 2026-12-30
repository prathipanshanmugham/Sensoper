# Sensoper

The business system of Sensoper Controls & Renewables: leads, solar projects and quotations, stock and buying, direct
sales, maintenance contracts, customer support, people and pay, accounts, reports, and the public website.
It runs at https://quote.sensoper.in.

    backend/    the API: Python, FastAPI, MongoDB
    frontend/   the app staff use: React, Tailwind
    website/    the public website and the customer login (plain HTML and JavaScript)

Releasing: [DEPLOY.md](DEPLOY.md). What changed and when: [CHANGES.md](CHANGES.md).

## The one rule

**A number has one definition, worked out from the records when it is read.** The CEO report, a project's page, the home
page and an Excel file ask the same function, so they can't disagree. Before adding a sum somewhere, look here:

| Question | Ask |
| --- | --- |
| What does the customer pay for a project, how big is it, when was it won? | `project_numbers.py` |
| Revenue, profit, spending of a period, a person, a branch | `business_numbers.py` |
| What a project really cost, and its material against the quotation | `project_costs.py`, `consumption.py` |
| What a branch earns after its running costs | `branch_profit.py` |
| What a person did: sales, visits, installations, calls | `performance.py` |
| The day: sales, receipts, spending, profit | `daily_summary.py` |
| Costs that come back: when they are due, paid, missed, what they take each month | `fixed_costs.py` |
| Cash in hand, bank balance, what customers owe, what came in | `money.py` (money moving between them: `money_moves.py`) |
| What is in stock, and every change to it | `stock.py` |
| What was ordered, received, returned to a supplier | `buying.py` |
| Which panel is where: serial numbers, DCR, warranty | `serials.py` |
| Who owes, since when, what they promised, who to ask today | `collect.py` |
| Does it agree with Odoo | `odoo_books.py` (their copies), `odoo_match.py` (the comparison) |
| Which of our items is which product in Odoo | `odoo_items.py` |
| Is it already entered | `twice.py` |
| When a lead is called next | `follow_ups.py` |
| Subsidy and net meter: the step, whose turn, how late | `paperwork.py` |
| GST of a month, inside or outside the state, wrong rates and numbers | `gst_book.py`, `gst_state.py`, `gst_check.py` |
| How an enquiry reached us | `channels.py` |
| A month's working days, leave and holidays | `workdays.py` |
| Selling price from cost and margin | `pricelist.py`, `project_pricing.py`, `quick_calc.py` |
| "Today", months, financial years (India time) | `dates.py` |
| Which company a paper goes out under | `companies.py` |

`report_book.py` holds the reports, `ceo_report.py` the CEO report, `data_check.py` the list of records that need a person to
look at them (Reports → Data check).

## Other rules the code keeps

- **Save once.** `guard.not_twice` refuses the same save twice in a few seconds; changes that depend on a status or a count
  are written with that status or count in the filter, so two people can't both win.
- **Money and stock are never erased.** A mistake is voided or reversed with a reason.
- **Who may do what** is decided in `access_policy.py` (first rule that fits wins) and by each person's branches
  (`locations.py`). A new address needs a rule there.
- **Records from Odoo are read-only here** (`odoo_sync.py`); Odoo stays the place to change them.
- **Data corrections** that must happen once after a release go in `migrations.py`. They run at start-up and are remembered.
- **Jobs of the day** (leavers, reminders, old log files) are in `daily_jobs.py`. Some have an hour of their own (WhatsApp reminders,
  the evening summary).
- **Every record has a branch**: `user["branch_id"]` when nothing else says so (`locations.home_branch`).
- **Plain words.** Messages say what happened and what to do, in the words the screens use.

## Where things are

`backend/server.py` starts everything; `startup.py` prepares the database; `feature_routers.py` joins the areas.
Smaller areas are in `backend/routes/`, one file each. Larger ones have their own file: `sales.py`, `procurement.py`,
`material_quotes.py`, `invoicing.py`, `crm.py`, `amc.py`, `support.py`, `helpdesk.py`, `hr.py`, `attendance.py`, `payroll.py`,
`partners.py`, `ecommerce.py`, `website.py`, `agents.py` (Claude and ChatGPT), `vault.py` (company logins), and WhatsApp in
`wa_client.py` (talking to Meta or 360dialog), `wa_inbox.py` (chats), `wa_reminders.py` (messages and reminders).

`frontend/src/pages/` has one file per page, `components/<area>/` its parts. Shared pieces: `components/kit/` (page header,
tabs, cards, forms, "are you sure?"), `lib/navigation.js` (the menu), `lib/reportFormat.js` (how a report's columns are written),
`utils/` (the API, and the PDFs, which all start from `utils/pdfBrand.js`).

The quick calculator exists twice, in `backend/quick_calc.py` and `frontend/src/utils/solarCalc.js`, so it also works without a
connection. `tests/test_calculator_mirror.py` fails when they differ.

## Running it

    cd backend && pip install -r requirements.txt
    export MONGO_URL=… DB_NAME=… JWT_SECRET=… ADMIN_EMAIL=… ADMIN_PASSWORD=…
    uvicorn server:app --port 8001

    cd frontend && yarn && REACT_APP_BACKEND_URL=http://localhost:8001 yarn start

To look around without a database: `python backend/tests/local_server.py 8099` (its data is only in memory).

## Tests

    pip install mongomock-motor
    cd backend && python -m pytest

That runs everything, on this computer, with data in memory only. Files that use `tests/inproc.py` call the app directly; the older
ones speak HTTP to a server they start themselves (`tests/local_server.py`). Never point them at the live server: they create and
delete records.

This repository is public. No passwords, keys, customers' names or company numbers in code, tests or notes: use made-up ones
such as `33ABCDE1234F1Z5`.
