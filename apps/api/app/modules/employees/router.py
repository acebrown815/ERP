import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import Forbidden, NotFound
from app.core.pagination import Page, PageParams, page_params, paginate
from app.core.sorting import DescParam, SortParam, apply_sort
from app.modules.auth.api import CurrentUser, current_user, require, require_any
from app.modules.categories import api as categories
from app.modules.employees import service
from app.modules.employees.models import Department, Employee
from app.modules.rbac.api import Scope

router = APIRouter(tags=["employees"])

Status = Literal["active", "on_leave", "terminated"]


# Weekly reports: as their role says, required of them anyway, or not required (work_reports module).
WeeklyReport = Literal["role", "required", "exempt"]


class EmployeeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    number: str
    party_id: uuid.UUID
    user_id: uuid.UUID | None
    full_name: str
    email: str | None
    phone: str | None
    department_id: uuid.UUID | None
    job_title: str | None
    employment_type_category_id: uuid.UUID
    employment_type_other_text: str | None
    status: str
    start_date: date
    end_date: date | None
    timezone: str | None
    notes: str | None
    is_hired_manager: bool
    reports_to_id: uuid.UUID | None
    weekly_report: WeeklyReport = "role"
    created_at: datetime
    version: int


class EmployeeDetailOut(EmployeeOut):
    bidding_profile_names: list[str]
    # The viewer is a department manager above them, so sees their pay, revenue and payments.
    managed_by_me: bool = False
    # The viewer reviews their weekly reports: "Reports to", or their nearest department manager.
    reviewed_by_me: bool = False


class HireOptionOut(BaseModel):
    """All an employee learns about hires when picking one for their project."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str


class EmployeeCreateIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    department_id: uuid.UUID | None = None
    job_title: str | None = Field(default=None, max_length=120)
    employment_type_category_id: uuid.UUID
    employment_type_other_text: str | None = Field(default=None, max_length=120)
    status: Status = "active"
    start_date: date
    end_date: date | None = None
    timezone: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=5000)
    user_id: uuid.UUID | None = None
    is_hired_manager: bool = False
    reports_to_id: uuid.UUID | None = None
    weekly_report: WeeklyReport = "role"


class EmployeeUpdateIn(BaseModel):
    version: int
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    department_id: uuid.UUID | None = None
    job_title: str | None = Field(default=None, max_length=120)
    employment_type_category_id: uuid.UUID | None = None
    employment_type_other_text: str | None = Field(default=None, max_length=120)
    status: Status | None = None
    start_date: date | None = None
    end_date: date | None = None
    timezone: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=5000)
    user_id: uuid.UUID | None = None
    is_hired_manager: bool | None = None
    reports_to_id: uuid.UUID | None = None
    weekly_report: WeeklyReport | None = None


class DepartmentOut(BaseModel):
    id: uuid.UUID
    name: str
    parent_id: uuid.UUID | None = None
    manager_employee_id: uuid.UUID | None = None
    manager_name: str | None = None
    # Only for those who manage employees or read every formula: what the manager is paid on the department.
    share_formula_id: uuid.UUID | None = None
    share_formula_name: str | None = None
    members: int = 0  # placed directly in this department
    members_total: int = 0  # in it or any sub-department
    # This salary period's target for the group under it (those who see formulas only); empty: none.
    target_revenue: Decimal | None = None
    target_contribution: Decimal | None = None


class DepartmentIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    parent_id: uuid.UUID | None = None
    manager_employee_id: uuid.UUID | None = None
    share_formula_id: uuid.UUID | None = None
    # When the manager takes over (their department share is earned from then). Default: the start of this salary
    # period for a department's first manager, today for a handover.
    manager_from: date | None = None


class DepartmentPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: uuid.UUID | None = None
    manager_employee_id: uuid.UUID | None = None
    share_formula_id: uuid.UUID | None = None
    manager_from: date | None = None  # with a new manager: see DepartmentIn


class ManagerTermOut(BaseModel):
    manager_employee_id: uuid.UUID
    manager_name: str
    start_date: date
    end_date: date | None  # None: manages it now


class TargetIn(BaseModel):
    """The group's target per salary period, from this salary period on. Both empty: no target from now on."""

    revenue: Decimal | None = Field(default=None, ge=0)
    contribution: Decimal | None = None


async def _scope_filter(session: AsyncSession, user: CurrentUser) -> tuple[uuid.UUID | None, set[uuid.UUID] | None]:
    """(only this user's record, or only these employee ids) depending on the employees.read scope."""
    if user.scope_for("employees.read") == Scope.OWN:
        return user.id, None
    return None, await service.visible_ids(session, user, "employees.read")


@router.get("/employees", response_model=Page[EmployeeOut])
async def list_employees(
    params: PageParams = Depends(page_params),
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: Status | None = None,
    department_id: uuid.UUID | None = None,
    hired: bool | None = None,
    sort: SortParam = None,
    desc: DescParam = False,
    user: CurrentUser = Depends(require("employees.read")),
    session: AsyncSession = Depends(get_session),
) -> Page[EmployeeOut]:
    only_user, only_ids = await _scope_filter(session, user)
    stmt = service.list_stmt(q=q, status=status, department_id=department_id, only_user_id=only_user, hired=hired)
    department = select(func.lower(Department.name)).where(Department.id == Employee.department_id).scalar_subquery()
    stmt = apply_sort(
        stmt,
        sort,
        desc,
        {
            "full_name": func.lower(Employee.full_name),
            "number": Employee.number,
            "dept": department,
            "type": categories.name_sql(Employee.employment_type_category_id),
            "start_date": Employee.start_date,
            "status": Employee.status,
            "user": Employee.user_id.is_not(None),
        },
        unique=Employee.id,
    )
    if only_ids is not None:
        stmt = stmt.where(Employee.id.in_(only_ids))
    rows, total = await paginate(session, stmt, params)
    return Page(
        items=[EmployeeOut.model_validate(r) for r in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


@router.get("/hires/options", response_model=list[HireOptionOut])
async def hire_options(
    user: CurrentUser = Depends(require_any("projects.create_own", "projects.manage")),
    session: AsyncSession = Depends(get_session),
) -> Any:
    """Active hires to pick from on a project: for staff, and for full-time employees on their own projects."""
    if not user.can("projects.manage"):
        own = await service.for_user(session, user.id)
        if own is None or not await service.is_full_time(session, own):
            raise Forbidden("Only full-time employees can select a hire")
    return await service.active_hires(session)


@router.get("/employees/me", response_model=EmployeeOut)
async def my_employee(user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)) -> Any:
    employee = await service.for_user(session, user.id)
    if employee is None:
        raise NotFound("Your user is not linked to an employee record")
    return employee


@router.get("/employees/{employee_id}", response_model=EmployeeDetailOut)
async def get_employee(
    employee_id: uuid.UUID,
    user: CurrentUser = Depends(require("employees.read")),
    session: AsyncSession = Depends(get_session),
) -> Any:
    employee = await service.get(session, employee_id)
    only_user, only_ids = await _scope_filter(session, user)
    if (only_user and employee.user_id != only_user) or (only_ids is not None and employee.id not in only_ids):
        raise NotFound("Employee not found")
    me = await service.for_user(session, user.id)
    return EmployeeDetailOut(
        **EmployeeOut.model_validate(employee).model_dump(),
        bidding_profile_names=await service.profile_names(session, employee.id),
        managed_by_me=employee.id in await service.team_ids_for_user(session, user.id),
        reviewed_by_me=me is not None
        and employee.id in (await service.direct_report_ids(session, me.id) | await service.team_ids(session, me.id)),
    )


@router.post("/employees", response_model=EmployeeOut, status_code=201)
async def create_employee(
    body: EmployeeCreateIn,
    actor: CurrentUser = Depends(require("employees.manage")),
    session: AsyncSession = Depends(get_session),
) -> Any:
    employee = await service.create(session, actor_id=actor.id, data=body.model_dump())
    await session.commit()
    return employee


@router.patch("/employees/{employee_id}", response_model=EmployeeOut)
async def update_employee(
    employee_id: uuid.UUID,
    body: EmployeeUpdateIn,
    actor: CurrentUser = Depends(require_any("employees.manage", "employees.read")),
    session: AsyncSession = Depends(get_session),
) -> Any:
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    if not actor.can("employees.manage"):
        await _check_manager_edit(session, actor, employee_id, changes)
    employee = await service.update(
        session, actor_id=actor.id, employee_id=employee_id, version=body.version, changes=changes
    )
    await session.commit()
    return employee


# What a department manager may change on a member's record: not their sign-in, employment type or hire status,
# which decide access and pay (docs/department-managers-plan.md).
MANAGER_EDITABLE = {
    "full_name",
    "email",
    "phone",
    "department_id",
    "job_title",
    "status",
    "start_date",
    "end_date",
    "timezone",
    "notes",
    "reports_to_id",
    "weekly_report",
}


async def _check_manager_edit(
    session: AsyncSession, actor: CurrentUser, employee_id: uuid.UUID, changes: dict[str, Any]
) -> None:
    """A department manager edits the records of their members (not their own), within their departments."""
    if actor.scope_for("employees.read") != Scope.DEPARTMENT:
        raise Forbidden("Requires permission employees.manage")
    own = await service.for_user(session, actor.id)
    team = await service.team_ids(session, own.id) if own else set()
    if employee_id not in team:
        raise NotFound("Employee not found")
    refused = sorted(set(changes) - MANAGER_EDITABLE)
    if refused:
        raise Forbidden(f"Only an administrator changes {', '.join(refused)}")
    if changes.get("department_id") is not None:
        tree = await service.department_tree(session)
        mine = set().union(*(tree.subtree(d.id) for d in tree.topmost_managed(own.id)))  # type: ignore[union-attr]
        if changes["department_id"] not in mine:
            raise Forbidden("Choose one of the departments you manage")
    if "department_id" in changes and changes["department_id"] is None:
        raise Forbidden("Choose one of the departments you manage")
    if changes.get("reports_to_id") is not None and changes["reports_to_id"] not in team | {own.id}:  # type: ignore[union-attr]
        raise Forbidden("Choose someone in your group, or leave it empty")


async def _departments_out(session: AsyncSession, user: CurrentUser) -> list[DepartmentOut]:
    from app.modules.compensation import api as compensation  # compensation depends on this module

    tree = await service.department_tree(session)
    depts = list(tree.by_id.values())
    managers = await service.names(session, [d.manager_employee_id for d in depts if d.manager_employee_id])
    sees_formula = user.can("employees.manage") or user.can("comp_formulas.read", Scope.ALL)
    formulas: dict[uuid.UUID, str] = {}
    targets = await service.targets_on(session, await _period_end(session)) if sees_formula else {}
    if sees_formula:
        for fid in {d.share_formula_id for d in depts if d.share_formula_id}:
            formulas[fid] = (await compensation.get_formula(session, fid)).name
    return [
        DepartmentOut(
            id=d.id,
            name=d.name,
            parent_id=d.parent_id,
            manager_employee_id=d.manager_employee_id,
            manager_name=managers.get(d.manager_employee_id) if d.manager_employee_id else None,
            share_formula_id=d.share_formula_id if sees_formula else None,
            share_formula_name=formulas.get(d.share_formula_id) if d.share_formula_id else None,
            members=len(tree.members.get(d.id, set())),
            members_total=len(tree.people_under(d.id)),
            target_revenue=targets[d.id].revenue if d.id in targets else None,
            target_contribution=targets[d.id].contribution if d.id in targets else None,
        )
        for d in sorted(depts, key=lambda x: x.name.lower())
    ]


async def _period_end(session: AsyncSession) -> date:
    """The last day of the salary period today is in."""
    from app.modules.salary import api as salary  # salary depends on this module
    from app.modules.settings import api as settings

    return (await salary.period_for(session, await settings.today(session))).end_date


async def _department_out(session: AsyncSession, user: CurrentUser, department_id: uuid.UUID) -> DepartmentOut:
    return next(d for d in await _departments_out(session, user) if d.id == department_id)


@router.get("/departments", response_model=list[DepartmentOut])
async def list_departments(
    user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> Any:
    return await _departments_out(session, user)


@router.post("/departments", response_model=DepartmentOut, status_code=201)
async def create_department(
    body: DepartmentIn,
    actor: CurrentUser = Depends(require("employees.manage")),
    session: AsyncSession = Depends(get_session),
) -> Any:
    dept = await service.create_department(session, actor_id=actor.id, **body.model_dump())
    await session.commit()
    return await _department_out(session, actor, dept.id)


@router.patch("/departments/{department_id}", response_model=DepartmentOut)
async def update_department(
    department_id: uuid.UUID,
    body: DepartmentPatch,
    actor: CurrentUser = Depends(require("employees.manage")),
    session: AsyncSession = Depends(get_session),
) -> Any:
    """Only the fields sent change; send null to clear the parent, manager or share formula."""
    await service.update_department(
        session, actor_id=actor.id, department_id=department_id, changes=body.model_dump(exclude_unset=True)
    )
    await session.commit()
    return await _department_out(session, actor, department_id)


@router.get("/departments/{department_id}/managers", response_model=list[ManagerTermOut])
async def department_managers_history(
    department_id: uuid.UUID,
    _: CurrentUser = Depends(require("employees.manage")),
    session: AsyncSession = Depends(get_session),
) -> list[ManagerTermOut]:
    """Who managed this department from when to when, newest first: each earned its department share for their
    own dates."""
    await service.get_department(session, department_id)
    terms = await service.term_history(session, department_id)
    names = await service.names(session, [t.manager_employee_id for t in terms])
    return [
        ManagerTermOut(
            manager_employee_id=t.manager_employee_id,
            manager_name=names.get(t.manager_employee_id, "?"),
            start_date=t.start_date,
            end_date=t.end_date,
        )
        for t in terms
    ]


@router.put("/departments/{department_id}/target", response_model=DepartmentOut)
async def set_department_target(
    department_id: uuid.UUID,
    body: TargetIn,
    actor: CurrentUser = Depends(require("employees.manage")),
    session: AsyncSession = Depends(get_session),
) -> Any:
    """The group's revenue and contribution target per salary period, from this salary period on; earlier periods
    keep theirs."""
    from app.modules.salary import api as salary  # salary depends on this module
    from app.modules.settings import api as settings

    await service.get_department(session, department_id)
    period = await salary.period_for(session, await settings.today(session))
    await service.set_target(
        session,
        actor_id=actor.id,
        department_id=department_id,
        effective_from=period.start_date,
        revenue=body.revenue,
        contribution=body.contribution,
    )
    await session.commit()
    return await _department_out(session, actor, department_id)


@router.delete("/departments/{department_id}", status_code=204)
async def delete_department(
    department_id: uuid.UUID,
    actor: CurrentUser = Depends(require("employees.manage")),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await service.delete_department(session, actor_id=actor.id, department_id=department_id)
    await session.commit()
    return Response(status_code=204)
