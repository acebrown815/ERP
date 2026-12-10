"""Permission registry. Permissions are code-defined; roles grant them with a data scope.

Keys for later phases are registered now so roles can be configured once and the matrix in
docs/architecture.md (Section 15.2) stays the single reference.
"""

from dataclasses import dataclass
from enum import StrEnum


class Scope(StrEnum):
    OWN = "own"
    PROJECT = "project"
    # Own + project, plus everyone in the departments the user manages and their projects. Never granted through a
    # role: managing a department gives it (DEPARTMENT_MANAGER_GRANTS; docs/department-managers-plan.md).
    DEPARTMENT = "department"
    ALL = "all"

    @property
    def rank(self) -> int:
        return {"own": 1, "project": 2, "department": 3, "all": 4}[self.value]


@dataclass(frozen=True)
class Permission:
    key: str
    label: str
    group: str
    scopes: tuple[Scope, ...] = (Scope.ALL,)
    # False: given automatically, never through a role, so Settings → Roles doesn't list it.
    assignable: bool = True


ALL_ONLY = (Scope.ALL,)
OWN_OR_ALL = (Scope.OWN, Scope.ALL)
SCOPED = (Scope.OWN, Scope.PROJECT, Scope.ALL)
PROJECT_OR_ALL = (Scope.PROJECT, Scope.ALL)

_DEFINITIONS: list[Permission] = [
    # Administration
    Permission("settings.manage", "Manage company settings", "Administration"),
    Permission("users.manage", "Manage users", "Administration"),
    Permission("roles.manage", "Manage roles and permissions", "Administration"),
    Permission("imports.manage", "Run data imports", "Administration"),
    # Own: what they did, changes to their own records, and their hired managers' work on their projects.
    Permission("audit.read", "Read audit log", "Administration", OWN_OR_ALL),
    Permission("backups.manage", "Create, download and restore backups", "Administration"),
    Permission("currencies.manage", "Manage currencies and exchange rates", "Administration"),
    # Categories
    Permission("categories.manage.finance", "Manage finance categories", "Categories"),
    Permission("categories.manage.people", "Manage people categories", "Categories"),
    Permission("categories.manage.delivery", "Manage project, task and event categories", "Categories"),
    Permission("categories.manage.general", "Manage document categories", "Categories"),
    # Accounting & payments (Phase 2)
    Permission("accounts.read", "View chart of accounts and balances", "Accounting"),
    Permission("accounts.manage", "Manage chart of accounts", "Accounting"),
    Permission("journals.post", "Post manual journal entries", "Accounting"),
    Permission("periods.close", "Close accounting periods", "Accounting"),
    Permission("periods.reopen", "Reopen accounting periods", "Accounting"),
    # Own records: the customer payments and expenses an employee records for themselves (payments/own.py).
    Permission("payments.create", "Create payment entries", "Payments", OWN_OR_ALL),
    Permission("payments.submit", "Submit payment entries", "Payments", OWN_OR_ALL),
    Permission("payments.cancel", "Cancel and amend payment entries", "Payments", OWN_OR_ALL),
    # Restricted access (hired managers, contractors, freelancers) always has it, from their employee record.
    Permission("payments.read_own", "View payments made to them", "Payments", assignable=False),
    Permission("payment_accounts.manage", "Manage payment accounts", "Payments"),
    Permission("parties.read", "View parties", "Parties", PROJECT_OR_ALL),
    Permission("parties.manage", "Manage parties", "Parties"),
    Permission("reports.financial", "View financial reports", "Reports"),
    # Their own revenue, customers, projects and Watchlist findings, without colleagues' or company totals.
    Permission("reports.my_performance", "View their own performance report", "Reports", (Scope.OWN,)),
    # People (Phase 2-3)
    Permission("employees.read", "View employees", "People", SCOPED),
    Permission("employees.manage", "Manage employees", "People"),
    Permission("employees.read_compensation", "View compensation data", "People", (Scope.OWN, Scope.ALL)),
    Permission("revenue.read", "View attributed revenue", "People", (Scope.OWN, Scope.ALL)),
    Permission("comp_formulas.read", "View salary formulas", "People", (Scope.OWN, Scope.ALL)),
    Permission("comp_formulas.manage", "Manage salary formulas", "People"),
    Permission("salary.read", "View salary statements", "People", (Scope.OWN, Scope.ALL)),
    Permission("salary.adjust", "Add salary adjustments", "People"),
    Permission("salary.close_period", "Close salary periods", "People"),
    Permission("salary.reopen_period", "Reopen salary periods", "People"),
    Permission("salary.configure_cycle", "Configure salary cycle", "People"),
    Permission("hired_managers.read", "Monitor hired managers", "People", (Scope.OWN, Scope.ALL)),
    # A manager reviews the people who report to them without it; this is everyone's, e.g. for administrators.
    Permission("work_reports.review", "Read and review everyone's weekly reports", "People"),
    # Who owes a weekly report each week (reminded on Friday, flagged when missing). Only through a role's own
    # grant: an administrator's "everything" doesn't make them write one.
    Permission("work_reports.submit", "Write a weekly report every week", "People", (Scope.OWN,)),
    # Delivery (Phase 4-5)
    Permission("projects.read", "View projects", "Projects", PROJECT_OR_ALL),
    Permission("projects.manage", "Manage projects", "Projects", PROJECT_OR_ALL),
    Permission("projects.create_own", "Create and run own projects, and select a hire", "Projects", (Scope.OWN,)),
    Permission("projects.read_financials", "View project financials", "Projects", ALL_ONLY),
    Permission("tasks.manage", "Manage tasks", "Projects", PROJECT_OR_ALL),
    Permission("tasks.update_own", "Update own tasks", "Projects", SCOPED),
    Permission("calendar.manage.company", "Manage company calendar", "Calendar"),
    Permission("calendar.manage.team", "Manage team calendars", "Calendar", PROJECT_OR_ALL),
    Permission("leave.approve", "Approve leave", "Calendar", PROJECT_OR_ALL),
    # Bidding analytics (read live from the Google Sheets; docs/bidding-analytics-plan.md)
    Permission("bidding.read", "View bidding analytics and job list", "Bidding", (Scope.OWN, Scope.ALL)),
    Permission("bidding.manage", "Manage bidding sources and profile names", "Bidding"),
    # Platform bids (Upwork, micro1, ...): everyone reads all of them; own = record and change one's own.
    Permission("platform_bids.read", "View platform bids (everyone's)", "Bidding"),
    Permission("platform_bids.write", "Record platform bids", "Bidding", OWN_OR_ALL),
    Permission("platform_bids.manage", "Manage the list of bid platforms", "Bidding"),
    # Developer search (GitHub): the developers found are shared with everyone who has it; own = one's own searches,
    # all = everyone's searches too.
    Permission("dev_search.use", "Search GitHub for developers", "GitHub", (Scope.OWN, Scope.ALL)),
]

PERMISSIONS: dict[str, Permission] = {p.key: p for p in _DEFINITIONS}


def get_permission(key: str) -> Permission:
    try:
        return PERMISSIONS[key]
    except KeyError as exc:  # programming error, not user input
        raise KeyError(f"Unknown permission {key!r}") from exc
