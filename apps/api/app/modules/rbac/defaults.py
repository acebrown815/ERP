"""Default roles (docs/architecture.md, Section 15.2). Seeded once; admins can edit them afterwards."""

from app.modules.rbac.permissions import Scope

A, P, OWN, D = Scope.ALL, Scope.PROJECT, Scope.OWN, Scope.DEPARTMENT

# What every hired manager, contractor and freelancer can do. It comes from their employee record, linked to their
# sign-in, not from a role. 'project' scope means only the projects they're connected to: tasks there, nothing else.
RESTRICTED_GRANTS = {
    "projects.read": P,
    "tasks.manage": P,
    "tasks.update_own": P,
    "payments.read_own": A,
}

# What managing a department adds, on top of the manager's roles (a role that grants more keeps it): their members'
# records, revenue, salary and formula, the projects those members are on, their team calendar and leave, and their
# payments. Salary adjustments, formulas and closing periods stay with finance (docs/department-managers-plan.md).
DEPARTMENT_MANAGER_GRANTS = {
    "employees.read": D,
    "employees.read_compensation": D,
    "revenue.read": D,
    "salary.read": D,
    "comp_formulas.read": D,
    "projects.read": D,
    "projects.manage": D,
    # Profit and costs of the group's projects (Projects, Project Financials, Project Effectiveness)
    "projects.read_financials": D,
    # The hires on projects that group members manage
    "hired_managers.read": D,
    "tasks.manage": D,
    "tasks.update_own": D,
    "parties.read": D,
    "calendar.manage.team": D,
    "leave.approve": D,
    # They review their members' weekly reports (decision 5), and read their group's progress, whether or not they
    # write reports themselves: this shows them the Weekly Report menu. Everyone's reports stay with `all`.
    "work_reports.review": D,
    # Their group's payments: receipts split to members, expenses tagged to them, members' salary (payments/group.py)
    "payments.create": D,
    "payments.submit": D,
    "payments.cancel": D,
}

DEFAULT_ROLES: list[dict] = [
    {
        "key": "admin",
        "name": "Administrator",
        "description": "Full system access.",
        "grants_all": True,
        "grants": {},
    },
    {
        "key": "finance_manager",
        "name": "Finance Manager",
        "description": "Accounting, payments, revenue attribution and salary.",
        "grants": {
            "currencies.manage": A,
            "categories.manage.finance": A,
            "audit.read": A,
            "accounts.read": A,
            "accounts.manage": A,
            "journals.post": A,
            "periods.close": A,
            "payments.create": A,
            "payments.submit": A,
            "payments.cancel": A,
            "payment_accounts.manage": A,
            "parties.read": A,
            "parties.manage": A,
            "reports.financial": A,
            "employees.read": A,
            "employees.read_compensation": A,
            "revenue.read": A,
            "comp_formulas.read": A,
            "salary.read": A,
            "salary.adjust": A,
            "salary.close_period": A,
            "hired_managers.read": A,
            "projects.read": A,
            "projects.read_financials": A,
            "platform_bids.read": A,
        },
    },
    {
        "key": "project_manager",
        "name": "Project Manager",
        "description": "Projects, tasks, milestones and team scheduling.",
        "grants": {
            "reports.my_performance": OWN,
            "work_reports.submit": OWN,
            "audit.read": OWN,
            "categories.manage.delivery": A,
            "parties.read": A,
            "parties.manage": A,
            "employees.read": P,
            "revenue.read": OWN,
            "projects.read": P,
            "projects.manage": P,
            "tasks.manage": P,
            "tasks.update_own": P,
            "calendar.manage.team": P,
            "leave.approve": P,
            "bidding.read": A,
            "platform_bids.read": A,
            "platform_bids.write": OWN,
            "dev_search.use": OWN,
        },
    },
    {
        "key": "employee",
        "name": "Employee",
        "description": "Own profile, calendar, revenue and salary (read-only). No parties or projects.",
        "grants": {
            "reports.my_performance": OWN,
            "audit.read": OWN,
            "employees.read": OWN,
            "employees.read_compensation": OWN,
            "revenue.read": OWN,
            "comp_formulas.read": OWN,
            "salary.read": OWN,
            "hired_managers.read": OWN,
            "tasks.update_own": OWN,
            "bidding.read": OWN,
            "platform_bids.read": A,
            "platform_bids.write": OWN,
            "dev_search.use": OWN,
        },
    },
    {
        "key": "supervisor",
        "name": "Supervisor",
        "description": "Read-only view of every project and hired manager, plus the audit log.",
        "grants": {
            "audit.read": A,
            "employees.read": A,
            "hired_managers.read": A,
            "projects.read": A,
            "platform_bids.read": A,
        },
    },
]
