"""Where someone's access comes from, for administrators (Settings → Roles & Permissions, and each person's page).

Access is three layers (auth/deps.py user_grants): the roles of their sign-in; restricted access instead of the
roles for hired managers and people on an employment type with "Restricted access" (Contractor and Freelancer by
default); and what managing a department adds. The employee record's Weekly report setting adds or removes the duty
to write weekly reports. Someone who has left has none.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.modules.auth.api import CurrentUser, require_any, user_grants
from app.modules.categories import api as categories
from app.modules.employees import service
from app.modules.employees.models import Department
from app.modules.rbac import api as rbac

router = APIRouter(tags=["employees"])
Admins = Depends(require_any("roles.manage", "users.manage", "employees.manage"))


class GrantOut(BaseModel):
    key: str
    label: str
    group: str
    scope: str


class AutomaticAccessOut(BaseModel):
    key: Literal["restricted", "department_manager"]
    name: str
    description: str
    who: str  # what gives it
    people: list[str]  # who has it now
    grants: list[GrantOut]


class AccessOut(BaseModel):
    signed_in: bool  # a sign-in is linked
    roles: list[str]
    administrator: bool
    restricted: str | None  # why their access is restricted
    left: bool  # terminated: no access
    manages: list[str]  # departments
    weekly_report: str  # role / required / exempt
    writes_weekly_reports: bool
    grants: list[GrantOut]  # what they can do, all layers together


def _grants(grants: dict[str, rbac.Scope]) -> list[GrantOut]:
    out = []
    for key, scope in grants.items():
        p = rbac.PERMISSIONS.get(key)
        out.append(GrantOut(key=key, label=p.label if p else key, group=p.group if p else "", scope=scope.value))
    return sorted(out, key=lambda g: (g.group, g.label))


async def _restricted_types(session: AsyncSession) -> list[str]:
    rows = await categories.list_categories(session, group_key="employment_type", include_inactive=False, q=None)
    return [c.name for c in rows if c.config.get("restricted_access")]


@router.get("/access/automatic", response_model=list[AutomaticAccessOut])
async def automatic_access(
    _: CurrentUser = Admins, session: AsyncSession = Depends(get_session)
) -> list[AutomaticAccessOut]:
    """The access that comes from the employee record rather than a role."""
    staff = [e for e in await service.active_in(session) if e.user_id]
    restricted = [e.full_name for e in staff if await service.is_restricted(session, e)]
    managers = await service.department_managers(session)
    depts = list((await session.execute(select(Department))).scalars())
    by_manager: dict[uuid.UUID, list[str]] = {}
    for d in depts:
        if d.manager_employee_id:
            by_manager.setdefault(d.manager_employee_id, []).append(d.name)
    types = await _restricted_types(session)
    return [
        AutomaticAccessOut(
            key="restricted",
            name="Restricted access",
            description="Instead of their role: only the projects they're connected to (managing those projects' "
            "tasks) and the payments made to them. Selecting a bigger role can't widen it.",
            who="Hired managers, and employment types with Restricted access"
            + (f" ({', '.join(types)})" if types else "")
            + ": Settings → Custom Categories → Employment types.",
            people=sorted(restricted),
            grants=_grants(rbac.restricted_grants()),
        ),
        AutomaticAccessOut(
            key="department_manager",
            name="Department manager",
            description="On top of their role, for everyone in the departments they manage (sub-departments "
            "included): records, revenue, salary, payments, projects and their profit, the team calendar and leave, "
            "weekly report reviews, the group's reports and Watchlist.",
            who="Being a department's manager: Employees → Departments.",
            people=sorted(f"{m.full_name} ({', '.join(sorted(by_manager.get(m.id, [])))})" for m in managers),
            grants=_grants(rbac.with_department_manager({})),
        ),
    ]


@router.get("/employees/{employee_id}/access", response_model=AccessOut)
async def employee_access(
    employee_id: uuid.UUID, _: CurrentUser = Admins, session: AsyncSession = Depends(get_session)
) -> AccessOut:
    """What this person can do, and where each part comes from."""
    from app.modules.work_reports import api as work_reports  # work_reports depends on this module

    e = await service.get(session, employee_id)
    roles = (await rbac.roles_by_user(session, [e.user_id])).get(e.user_id, []) if e.user_id else []
    reason = None
    if e.is_hired_manager:
        reason = "Hired manager"
    elif await service.is_restricted(session, e):
        category = await categories.get(session, e.employment_type_category_id)
        reason = f"Employment type {category.name}"
    manages = [
        d.name
        for d in (await session.execute(select(Department).where(Department.manager_employee_id == e.id))).scalars()
    ]
    return AccessOut(
        signed_in=e.user_id is not None,
        roles=[r.name for r in roles],
        administrator=any(r.grants_all for r in roles),
        restricted=reason,
        left=e.status == "terminated",
        manages=sorted(manages) if await service.is_department_manager(session, e) else [],
        weekly_report=e.weekly_report,
        writes_weekly_reports=await work_reports.owes_reports(session, e),
        grants=_grants(await user_grants(session, e.user_id)) if e.user_id else [],
    )
