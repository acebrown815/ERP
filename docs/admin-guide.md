# Administrator guide

How to set up and run the ERP day to day. For servers, backups and monitoring see [operations.md](operations.md).

## 1. First-time setup (in this order)

1. **Company** (Settings → Company): name, time zone, base currency. The base currency locks after the first posting.
2. **Salary cycle** (Settings → Salary Cycle): the day a salary month starts (e.g. the 25th → "Nov" = Oct 25 – Nov 24). Dashboards, salary and employee reports use these months. Accounting periods stay calendar months.
3. **Currencies & rates** (Settings → Currencies & Rates): add the currencies you hold (USDT, EUR…) and their rates. A payment with no rate typed uses the latest saved rate on or before its date.
4. **Chart of accounts** (Accounting → Chart of Accounts): the default chart works; rename or add accounts as needed.
5. **Payment accounts** (Settings → Payment Accounts): your bank accounts, wallets, cards and cash, each linked to a ledger account.
6. **Custom categories** (Settings → Custom Categories): payment methods, purposes, income/expense categories (with default accounts), project types, event types.
7. **Users and roles** (Settings → Users / Roles & Permissions): Administrator, Finance Manager, Project Manager, Employee. Link each person's sign-in to their employee record so they see their own salary, tasks and calendar.
8. **Employees and departments** (Employees → Directory), then **salary formulas** (Employees → Salary Formulas) and assign each employee a formula.
9. **Opening balances** (Accounting → Journal Entries → Opening balances) if you are moving from another system. Customers, suppliers, employees and projects can be imported (Settings → Data & Backups → Data Import).

**Bidding** (Bidding → Bidding Sheets): under Connections, paste each sheet's web app URL and secret, Test, and Save (details in operations.md → Bidding sheets). Then give each bidder a *bidding profile name* for every tab their extension writes to (its Sheet Tab Name), or let them set their own on My Bidding → Profile. One employee can have several, and their bids are added together. A tab nobody has claimed is listed as unclaimed.

**Backups** (Settings → Data & Backups → Backups): a backup is made every night. Download one now and then and keep it off the server. Restoring a backup replaces all data; the data before the restore is kept as a "Before restore" backup. To move everything from one installation to another, back up and download on the old one, then upload and restore on the new one.

## 2. Every day

- **Record payments** (Accounting → Payment Entries → New payment). Customer payments can be split between employees (optional; if you split, it must cover 100%). Expenses can be tagged to an employee (it reduces their revenue) or a project.
- **Employees recording their own payments** (off until you turn it on: Settings → Roles & Permissions → Employee → set *Create*, *Submit* and *Cancel and amend payment entries* to **Own records**). They record and submit two kinds, which count at once: money a customer paid on one of their projects, always credited 100% to them whatever the project's split, an expense they paid, which needs an expense category and is tagged to them, so it comes off their revenue; and a Hired Manager Payment to the hire on a project they manage, which is charged to them. To correct one they cancel it and amend it, like finance does. They only touch payments they recorded themselves, can't record anything else or choose the ledger account, and don't see finance's screens (other people's payments, customer totals, the bank check). **Everything** on these permissions is the finance setting.
- **Projects**: tasks, the board, the timeline, milestones. Assignees move their own tasks and log time.
- **Calendar**: meetings, company events, leave requests. Leave goes to approvers (Team Calendar → Leave requests); approved leave shows company-wide and sets capacity to 0 in Workload.
- **Bidding**: Team Overview and Daily Report show who bid how much over a date range and with what match scores; Job List shows every scraped job, who bid on it and which were missed ("Not bid"). Employees see their own numbers on My Bidding. The Dashboard also shows the last 30 days: anyone with a bidding profile name sees their own numbers, even with a Project Manager role, and a manager with no profile name sees everyone's. It only chooses what the Dashboard shows: a Project Manager can still see everyone on Team Overview, Daily Report and All Bids.

- **Customers introduced by a broker**: on a customer, set *Introduced by* to the customer (or other party) who brought them to you. Customers then shows each broker with everyone they introduced beneath them, at any depth, with what each paid and what their whole network paid (*By introducer*; *List* for the plain list). Each customer's page shows who introduced them and whom they introduced. *Organization* stays for the company someone belongs to.

## 2a. Every week

- **Company Brief** (Finance Reports → Overview → Company Brief): every Monday night the AI reads the company's money, the cash forecast, customers, bids, the Watchlist and the weekly reports, and writes what changed, the risks and this week's actions. Each point links to the page it rests on, and *What the AI read* shows the exact figures. Whoever sees the company's finances gets a notification (and an email, unless they turn off *Company Brief* under Settings → Notifications). *Make again* remakes this week's brief, for example after recording late payments. Needs AI (Settings → AI); people are sent to the AI as "Person 1", "Person 2", never by name.
- **Group Brief** (Finance Reports → Overview → Group Brief, for department managers): the same weekly brief about one manager's group only: its money per salary period and per person, its projects, the customers paying it, Watchlist findings about it, its people's bids and weekly reports. Never the company's figures. Made on Monday night after the Company Brief for each department manager with a sign-in who doesn't see the company's finances, and told to that manager alone (the email follows their *Company Brief* setting). The manager can *Make again* their own. Finance and administrators open any manager's Group Brief from the picker at the top of the Company Brief ("Group: Ana (Engineering)"), to see what each manager is told, and can make it again for them. Each one is a request to the AI, so it adds to the cost under Settings → AI → Usage (feature *Group Brief*).
- **Cash Forecast** (Finance Reports → Cash Forecast): money expected in from each customer's own payment rhythm, money out at the last three salary periods' rate, and the cash left week by week for the next 30 to 180 days. *Low* counts only steady customers, *expected* adds rough and overdue ones, *high* adds open bids at interview or offer at their usual hire rate. A customer two or more payments behind is not counted on: look at them on the Watchlist.
- **Watchlist → Explain with AI**: on any finding, asks the AI for the likely causes (with the evidence), next steps and questions to ask, from the payments, projects, milestones and weekly reports around it. The reading is kept on the finding and also feeds the Company Brief.
- **Ask the ERP** (the chat button in the bottom-right corner of every page, or Finance Reports → Ask the ERP for the full page): questions in plain words, answered by the AI with links to the pages: figures ("which customers paid less this quarter?", from the same figures the report pages show), using the ERP ("how do I record a payment?", from the menu pages the person can open), "this page" (the page it was opened on), or anything general. The chat stays as it was after a refresh, and the button and the page share the same conversations. It only looks up what the person asking may see. Administrators and finance get the company's figures: money, expenses by category, customers, the forecast and the Watchlist need *reports.financial* at "all" scope; bids, *platform_bids.read*; the team and weekly reports, *work_reports.review*. Projects need *projects.read*: all of them at "all" scope, otherwise only the projects the person manages or is on. Everyone else with *My Performance* (*reports.my_performance*) asks about their own figures only: the revenue credited to them and the expenses tagged to them per month and by customer, their projects, what to watch, their salary if they may see it, and their own weekly reports (with *work_reports.submit*). Hired managers don't have it. Follow-ups keep the conversation; each person sees only their own conversations. People are sent to the AI as numbers, never by name. Answers take up to a minute.
- **Rating AI answers**: the Company Brief, Group Briefs, Watchlist explanations and Ask answers have a thumbs up and down (with an optional note on what was wrong). **Settings → AI → Usage** shows every call to the AI by feature, with tokens, time, failures and an estimated cost from list prices, and the ratings by prompt version and model, so a prompt or model change can be compared with the one before.

## 3. Every month (salary month)

1. Check the **Salary board** (Employees → Salary): revenue, expenses, net, formula, calculated, paid, balance per employee.
2. Add bonuses or deductions as **adjustments** if needed.
3. **Pay salaries**: the Pay button opens a pre-filled salary payment. Salary cost is split across projects automatically.
4. After the month ends, **close the salary period**. Its figures freeze, and receipts or employee expenses dated in it can no longer be submitted or cancelled. Only an Administrator can reopen it (with a reason; audited).
5. **Close the accounting month** (Settings → Accounting Periods) once the books are checked.
6. Review **Reports**. Start with:
   - **Overview**: last month's income and profit against the month before, cash held now, and a short list of what changed and what needs attention, each linking to the report with the detail.
   - **Watchlist**: what left its usual pattern, up to today. "Now" is the last 30 days and "usual" the average 30 days over the six months before, and each employee, customer and project is compared with its own usual level, so small or new ones aren't flagged for being small. Three tabs: *Findings*, and *Customers* and *Projects*, which describe every customer who paid in the last 90 days and every active project: how often they pay (usual gap, and the last 3), how much (usual payment, and the last 3), the last 90 days against the 90 before, and when the next payment is expected.
     - *Employees*: revenue that stopped, fell below half of usual or rose to two and a half times it (worth checking it was credited to the right person); no revenue for 90 days; expenses tagged to them far above their usual, or over half of what they bring in; salary earned with no net revenue or above half of it (the last 3 finished salary periods, as salary is calculated per period); and net revenue under a quarter of the team's middle figure.
     - *Customers* (only those who paid in the last 90 days; anyone silent longer is gone, not an alert): no payment for over twice their usual gap (and at least 30 days); paying less often (the last 3 gaps over twice the usual) or much more often; the last 3 payments under half, or over two and a half times, their usual payment; a last payment under 40% of their usual one; and under half as much in the last 90 days as in the 90 before.
     - *Projects*: active with no income for 3 months; the same rhythm and amount checks as customers, on the project's own payments; losing money; over budget; past the deadline.
     - *Incidents* (last 30 days): a payment from or to someone at three times their usual one, and a cost category at twice its usual level.

     The Watchlist remembers what it finds: each finding says since when it has been there and whether it happened before. *Mark seen* (with a note on what you found out) or *Snooze* it for 7 to 90 days, and it leaves *Needs attention*; it comes back if it gets worse, or when the snooze ends. *History* lists everything it has found, including what has gone away. Every night new serious findings are sent to everyone who sees reports (the bell icon), once each.
   - **Brokers**: customers who introduced others (*Introduced by* on a customer): how many they brought (directly and at any depth), how many still pay, what their network paid month by month and in the last 90 days, and its share of all income. Expand a broker to see each customer they brought.
   - **Employee analysis** (an employee's profile → *Analysis*, or a Watchlist finding about them): their months (revenue, expenses, salary earned, contribution), what their revenue depends on (each project and its customer, the last 90 days against the 90 before, and how that customer is paying), and their Watchlist history.

   The other reports:
   - **Monthly Summary**: income, costs, profit and margin per month with a chart, change against the previous month, year to date, and cash in, out and held.
   - **Customer Analysis**: revenue per customer per month, how much depends on the biggest customers, and customers who have gone quiet (no payment for 60+ days).
   - **Income & Expense Trends**: per category and per supplier or customer, month by month, with the biggest changes between the last two full months.
   - **Employee Performance**: per person, revenue brought in (net of their tagged expenses), salary earned, what is left for the company, salary as a % of revenue, and revenue per hour logged.
   - **Income & Expenses by Category** and **Customer & Supplier Payments**: any date range, compared with the previous period.
   - **Project Financials**: profit per project with a chart, hours against estimate and revenue per hour; each project's Financials tab shows it month by month against its budget.
   - **Employee Salary Report** and **Revenue Contributions**.

   Months are salary periods. Amounts in tables open Payment Entries filtered to the payments behind them. Every report exports to CSV, Excel or PDF.

   Every report with a time range uses the same picker: This month, Last month, Last 3, 6 or 12 months, This year and All time, or any two dates from the calendar. Each report says how it counts time: reports by month show every salary period the dates touch, in full; the others use exactly the dates chosen. The presets are salary periods, so both kinds cover the same days. Salary is calculated per whole salary period, so Employee Performance, Employee Salary Report and Revenue Contributions show every period your dates touch, in full.

   An active project with no income in the last 3 months shows as **Lapsed**. It's worked out automatically and clears with the next receipt: the project's status stays Active until you change it. A new project has 3 months from its start date to receive its first payment. People with restricted access don't see this.

## 4. Checks and safety nets

- **Settings → System Checks**: run any time; also nightly, with a notification to administrators if anything fails.
- **Settings → Audit Log**: who changed what and when, for every financial and settings change.
- Posted payments are never edited or deleted: **cancel** (reversal on the same date) and **amend** (corrected copy).
- Changing a formula adds a version from a date; closed months keep the version they used.

## 5. Roles at a glance

| Role | Can |
|---|---|
| Administrator | Everything, including reopening closed periods, formulas, salary cycle, roles |
| Finance Manager | Payments, accounting, reports, salary board and closing salary periods, all projects' financials |
| Project Manager | Their projects: tasks, milestones, team calendar, approving their team's leave; everyone's bidding numbers |
| Employee | Own salary (read-only), own tasks (move, log time), comments, own calendar and leave requests; own bidding numbers and the shared job list; creating and running their own projects, and selecting a hire; recording their own customer payments and expenses, if you allow it |
| Hired managers, and employment types with Restricted access (Contractor and Freelancer by default) | Restricted access, whatever role their sign-in holds: only the projects they're connected to, managing those projects' tasks, and their own payments. They can't create or edit projects or milestones. No money fields, salary, revenue, bidding or other employees' details |
| Supervisor | Read-only view of every project and hired manager, including what hires are paid and managers' revenue, plus the audit log |
| Department manager (any staff role) | On top of their role, for everyone in the departments they manage: records, revenue, salary, formula, payments and analysis (read-only), their projects and tasks, team calendar and leave, and weekly report reviews. See section 7 |

Permissions can be adjusted per role (Settings → Roles & Permissions); scopes are *own*, *project* or *all*. Managing a department adds a fourth, *department*, which no role grants.

**Journal Entries and General Ledger for staff.** Finance and bookkeepers see every entry. Every other staff member sees the entries their own payments posted (revenue split to them, expenses tagged to or shared with them, their salary), the same payments Payment Entries shows them; a department manager also sees their group's. Their General Ledger has no account, party or project filters, and its balances count only those entries. Hired managers, contractors and freelancers don't see either page.

**Where access comes from.** Settings → Roles & Permissions lists, below the roles, the two kinds of access that come from the employee record instead: **Restricted access** and **Department manager**, with what each allows and who has it now. Each person's page (Employees → the person) has an **Access** card for administrators: their roles, whether their access is restricted and why, the departments they manage, whether they write weekly reports, and everything they can do. Which employment types are restricted is a setting of each type: Settings → Custom Categories → Employment types → **Restricted access** (on for Contractor and Freelancer).

**Weekly reports, one person at a time.** Who writes a weekly report comes from the role ("Write a weekly report every week": the Project Manager role by default). To make an exception for one person, edit them in **Employees** and set **Weekly report**: *Not required* (no reminders, never counted as missing one, whatever their role) or *Required* (they write one even if their role doesn't). *As their role says* is the default. Hired managers, contractors and freelancers never write them. A department manager can set it for their members.

## 6. Hired managers

An employee can hire someone to help run a project. The employee stays the project manager and earns the revenue, and what the hire is paid comes off the employee's revenue before their salary is calculated.

**Set up a hire**

1. **Settings → Users**: create their sign-in. It needs no role: their access comes from their employee record, whichever role it has. An administrator can't be a hire.
2. **Employees → Directory → New employee**: tick **Hired manager**, and choose their sign-in under **Sign-in account**. Without that link they can't see anything, and the Directory shows **Not linked**. The tick can't be changed later once they have projects or payments, and someone with a salary formula, payments or projects can't become a hire.
3. **Select them on a project**: a full-time employee creating the project picks them under **Hire**. Staff can also set **Hire** when editing a project, as long as the project manager is on the team with a revenue split. The hire sees a project only once they're selected on it, and loses it if they're removed.

**Pay a hire**

1. **Payment Entries → New payment**, choose **Pay**, then the purpose **Hired Manager Payment**.
2. Choose the **Project**. **Paid to** and **Charged to** fill in by themselves.
3. Fill in the account, method and amount, then submit. Work for two employees means two payments, one per project.

Only a project's current hire can be paid on it, so pay what's owed before replacing them. Cancelling the payment restores the employee's revenue.

**What restricted access can reach:** only their dashboard, connected projects (read-only) and those projects' tasks and task files, their own payments, and their own calendar. Everything else is refused, including screens opened by typing the address and anything added to the system later. Once marked **Left**, they lose access completely. This applies to anyone with the **Hired manager** tick, and to every **Contractor** and **Freelancer**. A Contractor on a salary formula is still paid as normal, but can't see their salary pages. Changing someone's employment type changes their access at once, and an administrator can't have one of these types.

**Monitor** on **Employees → Hired Managers**: management sees every hire, and each employee sees only their own projects. A hire with no activity for 7 days is flagged.

## 7. Departments and their managers

**Employees → Departments** holds the department tree. Each department can sit inside another, have one manager, and have a **department share formula**. One person can manage several departments. Place people in a department from their employee record.

**What a manager gets**, whatever their role, for everyone in their department and its sub-departments: the Directory, Revenue Contributions and the Salary board show those people. On each person's page they see salary, revenue, formula, payments and Analysis. They also get the projects those people run or work on (and can edit them and their tasks), their team calendars, and their leave requests to approve. A person with no **Reports to** has their weekly reports reviewed by their nearest department manager, and the manager of a group reads and reviews every report in it, nested departments included (notifications about a report still go only to its nearest reviewer). Money stays with finance: managers can't add salary adjustments, record payments, change formulas or close periods. Hires, contractors and freelancers can't manage a department. Access ends as soon as the manager is removed from the department.

**Changing or losing a manager.** In the department's Edit dialog, a new manager has a *Takes over on* date: today by default for a handover, the start of the salary period for a department's first manager. The month's department share is split by that date: the manager before keeps what they earned on the group's revenue until the day before, the new one earns from then. When a manager leaves (status *Terminated*), their management ends on their last day and the department has no manager until you choose one; what they earned stays in their salary, is frozen when the period closes, and stays owed until it is paid. The dialog lists the department's managers so far. Closed periods never change.

**Targets.** In the same dialog, a department can have a revenue target and a contribution target (net revenue less salary) per salary period, for the group under it, from this salary period on. The manager's Dashboard shows how far along the group is; the Watchlist flags a group behind the pace its target needs (once a third of the period has gone) or short of it in the period that just ended (*Group targets*); the Group Brief reads it.

**Group Month** (Finance Reports → Group Month): one salary period of a group on one page, to print or send: revenue, expenses, salary and what is left for the company, against the period before and the target, and each person's figures. A manager sees their own group; finance and administrators pick any group. When a salary period closes, each manager is told their group's month is ready (the email follows their *Company Brief* setting).

**How a manager is paid**: their own formula on their own revenue, as before, plus the department's share formula applied to the department's net revenue. That is everyone under the department, sub-departments included, except the manager. A sub-department's revenue earns a share for its own manager and for every manager above. Members' salaries don't change. Use any formula from Salary Formulas, for example a flat-tier formula with one tier at 0 and a 3% rate. The salary board and the person's salary page show the department share as its own line. Closing a salary period freezes it, so later changes to departments, managers or formulas affect open periods only.

**A manager runs their group as an administrator runs the company.** Their Dashboard shows the group: revenue, expenses, net, contribution, salary owed, twelve months, each member's figures and the group's projects. Payment Entries lists the group's entries, and they can record, submit, cancel and amend payments that involve only group members (never internal transfers, never a payment to themselves: Finance pays the manager). From the Salary board they can pay members. They see the profit of the group's projects (Projects, Project Financials, Project Effectiveness), the hires on them, a group version of Reports → Overview, the Watchlist for their group, and their group's share in Customer & Supplier Analysis and Income & Expenses. The Dashboard also counts the group's weekly reports: last week's missing ones, and the last four weeks' reports not reviewed yet and help requests still open, linking to Weekly Report → Team. The nightly Watchlist notification tells them about new serious findings about their group, and Ask the ERP answers them about their group (its figures, a member's, its income and expenses by customer and supplier, its Watchlist). In the Directory they can edit members' details (name, contact, department within their subtree, job title, status, dates, "Reports to"). Salary adjustments, formulas, employment type and access stay with Finance and administrators.

Details and the decisions behind them: [department-managers-plan.md](department-managers-plan.md).
