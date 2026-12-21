# Department Managers — Plan (v0.1, 2026-12-09)

**Status: built, not yet committed.** Code: `employees/service.py` (tree, team, reviewer), `salary/service.py` (`department_shares`), `rbac/defaults.py` (`DEPARTMENT_MANAGER_GRANTS`). Tests: `tests/test_department_managers.py`.

A department can have a manager. The manager sees their members' data as an administrator does, but only for their members, and manages them as people: weekly reviews, leave, the team calendar, tasks and projects. Money stays with finance. The manager's salary has two parts: their own revenue through their usual formula, and a department share, which is a second formula applied to their members' revenue.

## 1. Decisions (answered 2026-12-09)

| # | Question | Decision |
|---|---|---|
| 1 | How is a manager's salary made up? | **Their own formula on their own revenue, plus a department share**: a formula chosen on the department (any formula in Compensation Rules: flat %, curve or tiers) applied to the department's revenue. The statement shows the two parts separately. **Members' salaries don't change.** |
| 2 | What can a manager do for members? | **See everything, and manage them as people.** They see members' profiles, revenue, salary, formula, payments, projects and calendars. They review weekly reports, approve leave, manage the team calendar, and edit members' projects and tasks. **Not money:** salary adjustments, payments, formulas, closing periods and employee records stay with finance and administrators. |
| 3 | Structure | **Nested departments.** A department may have a parent. Each department has at most one manager, and one person may manage several departments. |
| 4 | With nesting, whose revenue counts? | **The whole subtree, stacked.** A manager's department revenue is everyone under their department, sub-departments included, except the manager themselves. A sub-department's revenue therefore earns a share for its own manager *and* for every manager above. Visibility follows the same subtree. |
| 5 | "Reports to" vs department manager | **The department manager is the default reviewer.** An explicit "Reports to" still wins. Without one, the nearest department manager above the employee reviews their weekly reports: their own department's manager, or the parent's when they manage their own department. Administrators review when there's no one. |
| 6 | How far does a manager act like an administrator? (asked 2026-12-09) | **An administrator for their group only.** "The admin is the manager of the company; a group manager is the manager of their group." Beyond seeing everything, a manager **records payments** for the group and **edits members' employee records**. Salary adjustments and salary formulas stay with Finance and administrators. |

## 2. Rules I chose (tell me if any are wrong)

1. **Department revenue is net**: each member's gross revenue minus their tagged expenses, the same figure their own salary uses. Members' figures are added together, and a negative total counts as zero. One member's losses therefore reduce the department's revenue.
2. **Managing a parent and its child**: if one person manages both, the child's revenue counts once, through the topmost department they manage, at that department's formula.
3. **No formula, no share**: a department without a share formula shows its revenue on the manager's statement but pays nothing.
4. **Version and history**: the share formula uses the version in effect on the period's last day, as own formulas do. Closing a period freezes the department part with the rest of the statement and locks the formula version. Open periods use today's departments and members, so moving someone between departments changes open periods only. Managers are dated (2026-12-10): each department keeps its managers' terms (`department_manager_terms`), and in an open period each manager earns the share on the revenue dated within their own term and employment. A manager replaced mid-period keeps their part; one who leaves stops earning on their last day, their departments lose them as manager, and what they earned is frozen into their statement when the period closes and stays owed until paid. A department's first manager starts with the salary period unless another day is given; a handover takes effect today unless another day is given (never ahead, never in a closed period).
5. **Who can't manage**: hires, contractors, freelancers (restricted access) and people who have left. A department's manager doesn't have to be one of its members.
6. **No cycles**: a department can't be its own ancestor.
7. **Access comes from the connection, not a role**, as with hires. Being a department's manager grants the department-scoped permissions below. A role that already grants more (Administrator, Finance Manager) keeps its wider scope.
8. **Project cost (Section 10.4)**: a manager's salary payment is still split across projects by the manager's *own* project revenue. The department share isn't spread over members' projects yet.
9. **Project edits**: with `projects.manage` at department scope, a manager may create projects, as a Project Manager can.
10. **Deleting a department** is allowed only when it has no members, no sub-departments and no team calendar events.

## 3. Access: the `department` scope

A new scope sits between `project` and `all`: **own + projects the user is connected to + everyone in the departments they manage (subtrees)**, and the projects those people manage, are hired on or belong to. It is never granted through a role. Being a manager adds it to these permissions:

| Permission | What the manager gets |
|---|---|
| `employees.read`, `employees.read_compensation` | Members' records and compensation fields |
| `revenue.read`, `salary.read`, `comp_formulas.read` | Members' revenue, salary statements and formula; the salary board and employee revenue/salary reports, filtered to members |
| `projects.read`, `projects.manage`, `tasks.manage`, `tasks.update_own` | Projects that members manage, are hired on or belong to |
| `parties.read` | Those projects' customers |
| `calendar.manage.team`, `leave.approve` | Team events of the departments they manage; leave requests from members |
| `work_reports.review` | Members' weekly reports (decision 5) and their group's progress, even when they don't write reports themselves (added 2026-12-21: without it the Weekly Report menu was hidden from them) |

| `payments.create`, `payments.submit`, `payments.cancel` | Record, submit, cancel and amend payment entries that involve only group members (see 3.1) |
| `employees.read` + department | Edit members' records, limited fields (see 3.2) |

They also get: members' payments (their revenue splits, salary and tagged expenses), members' performance analysis, and weekly report reviews (decision 5).

### 3.1 Group payments

- **Payment Entries** opens on the group: every entry that involves the manager or a member (revenue splits, salary, tagged expenses, payments to a member), with a filter for one member and a "group's share" column for the part that belongs to the group.
- A manager may record a payment only when **everyone it involves is in the group** (split employees, the tagged employee, an employee payee, the project manager of a hire's payment) and someone is. Internal transfers are out, and a manager can't record a payment to themselves: Finance pays the manager.
- Editing, submitting, cancelling and amending follow the same rule. Entries outside the group answer "not found".
- On the Salary board a manager can pay members their salary, but not themselves.

### 3.2 Editing members' records

A manager edits members (not themselves) and only these fields: name, email, phone, department, job title, status, start and end dates, timezone, notes and "Reports to". The department must be inside the subtree they manage, and "Reports to" must be someone in the group. Employment type, compensation, the hire's manager and access stay with administrators.

### 3.3 The group dashboard

`GET /dashboard/department` and the **Dashboard** for a manager: the group's revenue, expenses and net for this month and last, its contribution and salary owed, twelve months of history, each member's figures (the manager first), task counts and at-risk and upcoming projects of the group.

### 3.4 The group's finances (added 2026-12-10)

| Permission | What the manager gets |
|---|---|
| `projects.read_financials` | Profit on **Projects**, **Project Financials** and each project's Financials tab, for the group's projects; **Project Effectiveness** over the group's projects (each project's whole income and everyone's time on it) |
| `hired_managers.read` | **Hired Managers**: the hires on projects that the manager or a member manages |
| (salary.read at department) | **Reports → Overview** in a group version: contribution, people, salary owed, active projects, the group's months and findings. **Employee Performance** for the group. |
| (salary.read at department) | **Watchlist** for the group: findings about its people (including possible unrecorded income from their work), their projects and those projects' customers; the manager may mark them seen, snooze and reopen them. Naming unknown clients, the not-clients list and the AI's reading stay with finance. |
| (reports.my_performance, as a manager) | **Customer & Supplier Analysis** and **Income & Expenses** show the group's share: the revenue credited to the manager and members, and the expenses tagged to or split with them (`scope: "group"`, reporting/own.py). |

Accounting menu, for a manager: Payment Entries, Journal Entries and General Ledger show the group's payments and what they posted (accounting/router.py `_payments_seen`); every staff member sees their own the same way.

Reports menu, for a manager: Weekly Report, My Performance, Employee Performance, Project Effectiveness, Watchlist, Overview, Monthly Summary, Customer & Supplier Analysis and Income & Expenses all cover the group. Cash Forecast, Financial Statements and the Company Brief are about the company's accounts and stay with finance; Ask the ERP answers a manager about their own figures.

Every place that checked `projects.read_financials` without a scope now asks for `all` or filters to the group, so a manager never gets the company view.

Not included: `reports.financial` (the company's accounts, cash flow and forecast, financial statements and the Company Brief), the audit log, bidding analytics and AI answers about members. These can follow.

## 4. Data model (migration 0053)

| Change | Purpose |
|---|---|
| `departments.parent_id` → departments (RESTRICT) | Nesting |
| `departments.manager_employee_id` → employees (SET NULL) | The manager |
| `departments.share_formula_id` → comp_formulas (RESTRICT) | The department share formula |
| `salary_statements.department_revenue`, `department_amount` (default 0) | Frozen department part |

The department part is also in the statement's `breakdown`, with one `department_share` component per department.

## 5. Screens

- **Employees → Departments**: a tree of departments, each with its parent, manager, share formula, and members count. Administrators edit it.
- **Salary statement**: own formula, department share (department, revenue, rate, amount), adjustments, total.
- **Managers' menu**: Employees, Salary and the employee reports appear, filtered to members.
- **Dashboard**: the group overview (3.3). **Payment Entries**: the group's entries (3.1). **Directory**: an Edit button on members' rows.
