import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed, field_error
from app.modules.audit import api as audit
from app.modules.auth import api as auth
from app.modules.categories import api as categories
from app.modules.employees.models import (
    Department,
    DepartmentManagerTerm,
    DepartmentTarget,
    Employee,
    EmployeeBiddingProfile,
)
from app.modules.parties import api as parties
from app.modules.rbac import api as rbac

EDITABLE = (
    "full_name",
    "email",
    "phone",
    "department_id",
    "job_title",
    "employment_type_category_id",
    "employment_type_other_text",
    "status",
    "start_date",
    "end_date",
    "timezone",
    "notes",
    "user_id",
    "is_hired_manager",
    "reports_to_id",
    "weekly_report",
)


def _snapshot(e: Employee) -> dict[str, Any]:
    return {k: getattr(e, k) for k in EDITABLE}


async def get(session: AsyncSession, employee_id: uuid.UUID) -> Employee:
    employee = await session.get(Employee, employee_id)
    if employee is None:
        raise NotFound("Employee not found")
    return employee


async def for_user(session: AsyncSession, user_id: uuid.UUID) -> Employee | None:
    return (await session.execute(select(Employee).where(Employee.user_id == user_id))).scalar_one_or_none()


async def by_party(session: AsyncSession, party_id: uuid.UUID) -> Employee | None:
    return (await session.execute(select(Employee).where(Employee.party_id == party_id))).scalar_one_or_none()


async def _employment_type(session: AsyncSession, category_id: uuid.UUID | None) -> str | None:
    return (await categories.get(session, category_id)).system_key if category_id else None


async def restricted_type(session: AsyncSession, category_id: uuid.UUID | None) -> bool:
    """Whether an employment type gives restricted access (its "Restricted access" setting in Settings → Custom
    Categories → Employment types: on for Contractor and Freelancer by default). People outside the company's staff:
    their sign-ins get the restricted access in auth/deps.py, whatever role they hold."""
    if category_id is None:
        return False
    return bool((await categories.get(session, category_id)).config.get("restricted_access"))


async def is_restricted(session: AsyncSession, employee: Employee) -> bool:
    """Hired managers, and anyone engaged on an employment type with restricted access."""
    if employee.is_hired_manager:
        return True
    return await restricted_type(session, employee.employment_type_category_id)


async def is_full_time(session: AsyncSession, employee: Employee) -> bool:
    return not employee.is_hired_manager and (
        await _employment_type(session, employee.employment_type_category_id) == "full_time"
    )


async def hire_ids(session: AsyncSession, ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these employees are hired managers (they earn no revenue and get no salary)."""
    if not ids:
        return set()
    rows = await session.execute(select(Employee.id).where(Employee.id.in_(ids), Employee.is_hired_manager))
    return set(rows.scalars())


async def assert_not_hire(session: AsyncSession, employee_id: uuid.UUID, field: str = "employee_id") -> None:
    if await hire_ids(session, [employee_id]):
        raise ValidationFailed(
            "Not available for hired managers",
            errors=[field_error(field, "Hired managers earn no revenue or salary", "hired_manager")],
        )


async def active_hires(session: AsyncSession) -> list[Employee]:
    rows = await session.execute(
        select(Employee)
        .where(Employee.is_hired_manager, Employee.status != "terminated")
        .order_by(func.lower(Employee.full_name))
    )
    return list(rows.scalars())


async def all_hires(session: AsyncSession) -> list[Employee]:
    rows = await session.execute(
        select(Employee).where(Employee.is_hired_manager).order_by(func.lower(Employee.full_name))
    )
    return list(rows.scalars())


async def _check_hire_change(session: AsyncSession, employee: Employee) -> None:
    """An employee with money or project history can't become a hired manager, or stop being one: their past
    salary, revenue and payments only make sense as the type they had. Imported here because those modules
    depend on this one."""
    from app.modules.attribution import api as attribution
    from app.modules.compensation import api as compensation
    from app.modules.payments import api as payments
    from app.modules.projects import api as projects
    from app.modules.salary import api as salary

    reasons = []
    if await compensation.has_assignments(session, employee.id):
        reasons.append("a salary formula")
    if await attribution.has_allocations(session, employee.id):
        reasons.append("revenue or expense splits")
    if await salary.has_adjustments(session, employee.id):
        reasons.append("salary adjustments")
    if await payments.has_employee_payments(session, employee_id=employee.id, party_id=employee.party_id):
        reasons.append("payments")
    if await projects.is_on_any_project(session, employee.id):
        reasons.append("projects")
    if reasons:
        raise ValidationFailed(
            "Can't change whether this person is a hired manager",
            errors=[field_error("is_hired_manager", f"{employee.full_name} already has {', '.join(reasons)}")],
        )


async def names(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    return dict((await session.execute(select(Employee.id, Employee.full_name).where(Employee.id.in_(ids)))).all())


async def active_ids(session: AsyncSession, ids: list[uuid.UUID], on: date) -> set[uuid.UUID]:
    """Employees employed (not terminated, started, not ended) on `on`."""
    rows = await session.execute(
        select(Employee.id).where(
            Employee.id.in_(ids),
            Employee.status != "terminated",
            Employee.start_date <= on,
            or_(Employee.end_date.is_(None), Employee.end_date >= on),
        )
    )
    return set(rows.scalars())


def list_stmt(
    *,
    q: str | None,
    status: str | None,
    department_id: uuid.UUID | None,
    only_user_id: uuid.UUID | None = None,
    hired: bool | None = None,
) -> Select[Employee]:
    stmt = select(Employee).order_by(func.lower(Employee.full_name))
    if hired is not None:
        stmt = stmt.where(Employee.is_hired_manager.is_(hired))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Employee.full_name.ilike(like),
                Employee.email.ilike(like),
                Employee.number.ilike(like),
                Employee.job_title.ilike(like),
            )
        )
    if status:
        stmt = stmt.where(Employee.status == status)
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    if only_user_id is not None:
        stmt = stmt.where(Employee.user_id == only_user_id)
    return stmt


async def _validate(session: AsyncSession, data: dict[str, Any], employee_id: uuid.UUID | None = None) -> None:
    await categories.validate_choice(
        session,
        group_key="employment_type",
        category_id=data.get("employment_type_category_id"),
        other_text=data.get("employment_type_other_text"),
        field="employment_type_category_id",
        other_field="employment_type_other_text",
    )
    if data.get("department_id") and await session.get(Department, data["department_id"]) is None:
        raise ValidationFailed("Unknown department", errors=[field_error("department_id", "Not found")])
    if data.get("reports_to_id"):
        if employee_id is not None and data["reports_to_id"] == employee_id:
            raise ValidationFailed(
                "Invalid manager", errors=[field_error("reports_to_id", "Someone can't report to themselves")]
            )
        if await session.get(Employee, data["reports_to_id"]) is None:
            raise ValidationFailed("Unknown manager", errors=[field_error("reports_to_id", "Not found")])
    if data.get("end_date") and data.get("start_date") and data["end_date"] < data["start_date"]:
        raise ValidationFailed("Invalid dates", errors=[field_error("end_date", "Must be on or after the start date")])
    if data.get("user_id"):
        try:
            await auth.get_user(session, data["user_id"])
        except NotFound:
            raise ValidationFailed("Unknown user", errors=[field_error("user_id", "User not found")]) from None
        # Restricted access is fixed, so this would silently take an administrator's away.
        restricted = bool(data.get("is_hired_manager")) or await restricted_type(
            session, data.get("employment_type_category_id")
        )
        if restricted and data["user_id"] in await rbac.admin_user_ids(session):
            field = "is_hired_manager" if data.get("is_hired_manager") else "employment_type_category_id"
            raise ValidationFailed(
                "An administrator can't have restricted access",
                errors=[field_error(field, "This sign-in is an administrator")],
            )
        other = await for_user(session, data["user_id"])
        if other and other.id != employee_id:
            raise ValidationFailed(
                "User already linked", errors=[field_error("user_id", f"Already linked to {other.full_name}")]
            )


async def create(session: AsyncSession, *, actor_id: uuid.UUID | None, data: dict[str, Any]) -> Employee:
    await _validate(session, data)
    party = await parties.create(
        session,
        actor_id=actor_id,
        kind="employee",
        data={"name": data["full_name"], "email": data.get("email"), "phone": data.get("phone")},
    )
    employee = Employee(
        number=party.number,
        party_id=party.id,
        created_by=actor_id,
        updated_by=actor_id,
        **{k: v for k, v in data.items() if k in EDITABLE},
    )
    session.add(employee)
    await session.flush()
    await audit.record(
        session,
        actor_id=actor_id,
        action="employee.created",
        entity_type="employee",
        entity_id=employee.id,
        after=_snapshot(employee),
    )
    return employee


async def update(
    session: AsyncSession, *, actor_id: uuid.UUID, employee_id: uuid.UUID, version: int, changes: dict[str, Any]
) -> Employee:
    employee = await get(session, employee_id)
    if employee.version != version:
        raise PreconditionFailed()
    before = _snapshot(employee)
    merged = {**before, **changes}
    merged["is_hired_manager"] = bool(merged["is_hired_manager"])
    await _validate(session, merged, employee.id)
    if merged["is_hired_manager"] != before["is_hired_manager"]:
        await _check_hire_change(session, employee)
    for k in EDITABLE:
        setattr(employee, k, merged[k])
    if await is_restricted(session, employee):
        managed = await session.execute(select(Department.name).where(Department.manager_employee_id == employee.id))
        names_ = sorted(managed.scalars())
        if names_:
            raise ValidationFailed(
                "Manages a department",
                errors=[
                    field_error(
                        "employment_type_category_id",
                        f"Choose another manager for {', '.join(names_)} first: hires, contractors and freelancers "
                        "can't manage a department",
                    )
                ],
            )
    employee.version += 1
    employee.updated_by = actor_id
    if employee.status == "terminated" and before["status"] != "terminated":
        await _leaves_departments(session, actor_id, employee)
    # Keep the financial party in sync with the person's name and contact details.
    await parties.update(
        session,
        actor_id=actor_id,
        party_id=employee.party_id,
        version=None,
        changes={
            "name": employee.full_name,
            "email": employee.email,
            "phone": employee.phone,
            "is_active": employee.status != "terminated",
        },
        kinds=("employee",),
    )
    await session.flush()
    b, a = audit.diff(before, _snapshot(employee))
    if a:
        await audit.record(
            session,
            actor_id=actor_id,
            action="employee.updated",
            entity_type="employee",
            entity_id=employee.id,
            before=b,
            after=a,
        )
    return employee


# ---- bidding profile names (an employee's tabs in the bids spreadsheet) --------------------------------------


def normalize_profile_name(name: str | None) -> str | None:
    """Trim and collapse inner spaces; blank means "not set"."""
    cleaned = " ".join((name or "").split())
    return cleaned or None


async def profile_names(session: AsyncSession, employee_id: uuid.UUID) -> list[str]:
    rows = await session.execute(
        select(EmployeeBiddingProfile.name)
        .where(EmployeeBiddingProfile.employee_id == employee_id)
        .order_by(func.lower(EmployeeBiddingProfile.name))
    )
    return list(rows.scalars())


def _profile_name_taken(message: str) -> ValidationFailed:
    return ValidationFailed(
        "Bidding profile name in use", errors=[field_error("bidding_profile_names", message, "duplicate")]
    )


async def set_bidding_profile_names(
    session: AsyncSession, *, actor_id: uuid.UUID, employee_id: uuid.UUID, names: list[str]
) -> Employee:
    """Replace the employee's profile names (employees may set their own without employees.manage). Names are
    normalized and de-duplicated ignoring case; a name another employee already uses is rejected."""
    employee = await get(session, employee_id)
    wanted: dict[str, str] = {}
    for raw in names:
        name = normalize_profile_name(raw)
        if name:
            wanted.setdefault(name.lower(), name)

    if wanted:
        clash = (
            await session.execute(
                select(EmployeeBiddingProfile.name, Employee.full_name)
                .join(Employee, Employee.id == EmployeeBiddingProfile.employee_id)
                .where(
                    func.lower(EmployeeBiddingProfile.name).in_(wanted),
                    EmployeeBiddingProfile.employee_id != employee.id,
                )
                .order_by(func.lower(EmployeeBiddingProfile.name))
                .limit(1)
            )
        ).first()
        if clash:
            raise _profile_name_taken(f"“{clash[0]}” is already used by {clash[1]}")

    current = list(
        (
            await session.execute(
                select(EmployeeBiddingProfile).where(EmployeeBiddingProfile.employee_id == employee.id)
            )
        ).scalars()
    )
    before = sorted((row.name for row in current), key=str.lower)
    after = sorted(wanted.values(), key=str.lower)
    if before == after:
        return employee

    existing = {row.name.lower() for row in current}
    for row in current:
        key = row.name.lower()
        if key not in wanted:
            await session.delete(row)
        elif row.name != wanted[key]:
            row.name, row.updated_by = wanted[key], actor_id
    for key, name in wanted.items():
        if key not in existing:
            session.add(
                EmployeeBiddingProfile(employee_id=employee.id, name=name, created_by=actor_id, updated_by=actor_id)
            )
    employee.version += 1
    employee.updated_by = actor_id
    try:
        await session.flush()
    except IntegrityError as e:  # someone else claimed the same tab between the check above and this save
        raise _profile_name_taken("One of these names was just taken by another employee") from e
    await audit.record(
        session,
        actor_id=actor_id,
        action="employee.bidding_profiles_set",
        entity_type="employee",
        entity_id=employee.id,
        before={"bidding_profile_names": before},
        after={"bidding_profile_names": after},
    )
    return employee


async def bidding_profiles(session: AsyncSession) -> list[tuple[Employee, list[str]]]:
    """Every employee that is not terminated, plus terminated ones that still have profile names, with those names."""
    names: dict[uuid.UUID, list[str]] = {}
    rows = await session.execute(
        select(EmployeeBiddingProfile.employee_id, EmployeeBiddingProfile.name).order_by(
            func.lower(EmployeeBiddingProfile.name)
        )
    )
    for employee_id, name in rows:
        names.setdefault(employee_id, []).append(name)
    employees = await session.execute(
        select(Employee)
        .where(or_(Employee.status != "terminated", Employee.id.in_(select(EmployeeBiddingProfile.employee_id))))
        .order_by(func.lower(Employee.full_name))
    )
    return [(e, names.get(e.id, [])) for e in employees.scalars()]


# ---- departments -----------------------------------------------------------------------------------


async def list_departments(session: AsyncSession) -> list[Department]:
    return list((await session.execute(select(Department).order_by(func.lower(Department.name)))).scalars())


DEPARTMENT_FIELDS = ("name", "parent_id", "manager_employee_id", "share_formula_id")


def _department_snapshot(d: Department) -> dict[str, Any]:
    return {k: getattr(d, k) for k in DEPARTMENT_FIELDS}


async def get_department(session: AsyncSession, department_id: uuid.UUID) -> Department:
    dept = await session.get(Department, department_id)
    if dept is None:
        raise NotFound("Department not found")
    return dept


async def _validate_department(session: AsyncSession, data: dict[str, Any], department_id: uuid.UUID | None) -> None:
    name = (data.get("name") or "").strip()
    if not name:
        raise ValidationFailed("Name required", errors=[field_error("name", "Enter a name", "required")])
    clash = select(Department.id).where(func.lower(Department.name) == name.lower())
    if department_id is not None:
        clash = clash.where(Department.id != department_id)
    if (await session.execute(clash)).first():
        raise Conflict("A department with this name already exists")

    parent_id = data.get("parent_id")
    if parent_id is not None:
        parents = {d.id: d.parent_id for d in await list_departments(session)}
        if parent_id not in parents:
            raise ValidationFailed("Unknown department", errors=[field_error("parent_id", "Not found")])
        seen: set[uuid.UUID] = set()
        at: uuid.UUID | None = parent_id
        while at is not None and at not in seen:  # walk up from the new parent; meeting ourselves is a cycle
            if at == department_id:
                raise ValidationFailed(
                    "Invalid parent",
                    errors=[field_error("parent_id", "A department can't sit inside itself or its own sub-department")],
                )
            seen.add(at)
            at = parents.get(at)

    manager_id = data.get("manager_employee_id")
    if manager_id is not None:
        manager = await session.get(Employee, manager_id)
        if manager is None:
            raise ValidationFailed("Unknown employee", errors=[field_error("manager_employee_id", "Not found")])
        if manager.status == "terminated":
            raise ValidationFailed(
                "Invalid manager", errors=[field_error("manager_employee_id", f"{manager.full_name} has left")]
            )
        if await is_restricted(session, manager):
            raise ValidationFailed(
                "Invalid manager",
                errors=[
                    field_error("manager_employee_id", "Hires, contractors and freelancers can't manage a department")
                ],
            )

    formula_id = data.get("share_formula_id")
    if formula_id is not None:
        from app.modules.compensation import api as compensation  # compensation depends on this module

        await compensation.get_formula(session, formula_id)


# ---- managers over time -----------------------------------------------------------------------------


@dataclass(frozen=True)
class ManagerTerm:
    """A manager's time at a department, cut to their employment: the dates the department share is earned in."""

    department_id: uuid.UUID
    manager_id: uuid.UUID
    start: date
    end: date | None


async def manager_terms(session: AsyncSession, start: date, end: date) -> list[ManagerTerm]:
    """Every manager's term overlapping these dates, cut to these dates and to the manager's employment."""
    rows = (
        await session.execute(
            select(DepartmentManagerTerm, Employee.start_date, Employee.end_date)
            .join(Employee, Employee.id == DepartmentManagerTerm.manager_employee_id)
            .where(
                DepartmentManagerTerm.start_date <= end,
                or_(DepartmentManagerTerm.end_date.is_(None), DepartmentManagerTerm.end_date >= start),
            )
        )
    ).all()
    out = []
    for t, employed_from, employed_to in rows:
        a = max(t.start_date, employed_from, start)
        b = min(x for x in (t.end_date, employed_to, end) if x is not None)
        if a <= b:
            out.append(ManagerTerm(t.department_id, t.manager_employee_id, a, b))
    return out


async def term_history(session: AsyncSession, department_id: uuid.UUID) -> list[DepartmentManagerTerm]:
    """A department's managers, newest first."""
    return list(
        (
            await session.execute(
                select(DepartmentManagerTerm)
                .where(DepartmentManagerTerm.department_id == department_id)
                .order_by(DepartmentManagerTerm.start_date.desc())
            )
        ).scalars()
    )


async def _today(session: AsyncSession) -> date:
    from app.modules.settings import api as settings  # settings may depend on this module

    return await settings.today(session)


async def _default_from(session: AsyncSession, dept: Department | None, today: date) -> date:
    """When a manager change takes effect unless a day is given: today when someone hands over; for a department's
    first manager (nobody earned its share), the start of the salary period today is in."""
    from app.modules.salary import api as salary  # salary depends on this module

    if dept is not None and dept.manager_employee_id is not None:
        return today
    period = await salary.period_for(session, today)
    return period.start_date if period.status != "closed" else today


async def _check_change_date(session: AsyncSession, day: date, today: date) -> None:
    """A manager change takes effect on `day`: not in the future, and not in a closed salary period (that one froze
    its department shares)."""
    from app.modules.salary import api as salary  # salary depends on this module

    if day > today:
        raise ValidationFailed("Invalid date", errors=[field_error("manager_from", "Can't be in the future")])
    if (await salary.period_for(session, day)).status == "closed":
        raise ValidationFailed(
            "Invalid date",
            errors=[field_error("manager_from", "That salary period is closed: choose a day in an open one")],
        )


async def _change_manager(
    session: AsyncSession, actor_id: uuid.UUID, dept: Department, manager_id: uuid.UUID | None, day: date
) -> None:
    """The current term ends the day before `day` (or goes, if it started that day or later); a new one starts on
    `day`."""
    for t in await term_history(session, dept.id):
        if t.end_date is not None and t.end_date < day:
            continue
        if t.start_date >= day:
            await session.delete(t)
        else:
            t.end_date = day - timedelta(days=1)
            t.updated_by = actor_id
    if manager_id is not None:
        session.add(
            DepartmentManagerTerm(
                department_id=dept.id,
                manager_employee_id=manager_id,
                start_date=day,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
    await session.flush()


async def _leaves_departments(session: AsyncSession, actor_id: uuid.UUID, employee: Employee) -> None:
    """Someone who left manages nothing: their terms end on their last day (today when none is set) and their
    departments have no manager until another is chosen. What they earned stays theirs."""
    last = employee.end_date or await _today(session)
    for dept in (
        await session.execute(select(Department).where(Department.manager_employee_id == employee.id))
    ).scalars():
        dept.manager_employee_id = None
        dept.updated_by = actor_id
        await audit.record(
            session,
            actor_id=actor_id,
            action="department.updated",
            entity_type="department",
            entity_id=dept.id,
            before={"manager_employee_id": str(employee.id)},
            after={"manager_employee_id": None, "reason": f"{employee.full_name} left"},
        )
    for t in (
        await session.execute(
            select(DepartmentManagerTerm).where(
                DepartmentManagerTerm.manager_employee_id == employee.id,
                or_(DepartmentManagerTerm.end_date.is_(None), DepartmentManagerTerm.end_date > last),
            )
        )
    ).scalars():
        if t.start_date > last:
            await session.delete(t)
        else:
            t.end_date = last
            t.updated_by = actor_id
    await session.flush()


# ---- targets -----------------------------------------------------------------------------------------


async def targets_on(session: AsyncSession, day: date) -> dict[uuid.UUID, DepartmentTarget]:
    """Each department's target in force on `day` (a salary period's last day), when it has one."""
    rows = (
        await session.execute(
            select(DepartmentTarget)
            .where(DepartmentTarget.effective_from <= day)
            .order_by(DepartmentTarget.department_id, DepartmentTarget.effective_from.desc())
        )
    ).scalars()
    out: dict[uuid.UUID, DepartmentTarget] = {}
    for t in rows:
        out.setdefault(t.department_id, t)
    return {d: t for d, t in out.items() if t.revenue is not None or t.contribution is not None}


async def set_target(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    department_id: uuid.UUID,
    effective_from: date,
    revenue: Decimal | None,
    contribution: Decimal | None,
) -> None:
    """The department's target from `effective_from` on (both empty: no target from then)."""
    if revenue is not None and revenue < 0:
        raise ValidationFailed("Invalid target", errors=[field_error("target_revenue", "Can't be negative")])
    row = (
        await session.execute(
            select(DepartmentTarget).where(
                DepartmentTarget.department_id == department_id, DepartmentTarget.effective_from == effective_from
            )
        )
    ).scalar_one_or_none()
    before = {"revenue": str(row.revenue), "contribution": str(row.contribution)} if row else {}
    if row is None:
        row = DepartmentTarget(department_id=department_id, effective_from=effective_from, created_by=actor_id)
        session.add(row)
    row.revenue, row.contribution, row.updated_by = revenue, contribution, actor_id
    await session.flush()
    await audit.record(
        session,
        actor_id=actor_id,
        action="department.target_set",
        entity_type="department",
        entity_id=department_id,
        before=before or None,
        after={"from": effective_from.isoformat(), "revenue": str(revenue), "contribution": str(contribution)},
    )


async def create_department(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    name: str,
    parent_id: uuid.UUID | None = None,
    manager_employee_id: uuid.UUID | None = None,
    share_formula_id: uuid.UUID | None = None,
    manager_from: date | None = None,
) -> Department:
    data = {
        "name": name.strip(),
        "parent_id": parent_id,
        "manager_employee_id": manager_employee_id,
        "share_formula_id": share_formula_id,
    }
    await _validate_department(session, data, None)
    dept = Department(**data, created_by=actor_id, updated_by=actor_id)
    session.add(dept)
    await session.flush()
    if manager_employee_id is not None:
        today = await _today(session)
        day = manager_from or await _default_from(session, None, today)
        await _check_change_date(session, day, today)
        await _change_manager(session, actor_id, dept, manager_employee_id, day)
    await audit.record(
        session,
        actor_id=actor_id,
        action="department.created",
        entity_type="department",
        entity_id=dept.id,
        after={k: v for k, v in _department_snapshot(dept).items() if v is not None},
    )
    return dept


async def update_department(
    session: AsyncSession, *, actor_id: uuid.UUID, department_id: uuid.UUID, changes: dict[str, Any]
) -> Department:
    """Change any of DEPARTMENT_FIELDS. A new manager takes over on `manager_from` (today when not given): the one
    before earns the department share until the day before, so a change mid-month splits the open period's share by
    those dates. The share formula takes effect on open salary periods at once; closed periods keep what they froze."""
    dept = await get_department(session, department_id)
    before = _department_snapshot(dept)
    merged = {**before, **{k: v for k, v in changes.items() if k in DEPARTMENT_FIELDS}}
    if isinstance(merged["name"], str):
        merged["name"] = merged["name"].strip()
    await _validate_department(session, merged, dept.id)
    if merged["manager_employee_id"] != before["manager_employee_id"]:
        today = await _today(session)
        day = changes.get("manager_from") or await _default_from(session, dept, today)
        await _check_change_date(session, day, today)
        await _change_manager(session, actor_id, dept, merged["manager_employee_id"], day)
    for k in DEPARTMENT_FIELDS:
        setattr(dept, k, merged[k])
    dept.updated_by = actor_id
    await session.flush()
    b, a = audit.diff(before, _department_snapshot(dept))
    if a:
        await audit.record(
            session,
            actor_id=actor_id,
            action="department.updated",
            entity_type="department",
            entity_id=dept.id,
            before=b,
            after=a,
        )
    return dept


async def rename_department(
    session: AsyncSession, *, actor_id: uuid.UUID, department_id: uuid.UUID, name: str
) -> Department:
    return await update_department(session, actor_id=actor_id, department_id=department_id, changes={"name": name})


async def delete_department(session: AsyncSession, *, actor_id: uuid.UUID, department_id: uuid.UUID) -> None:
    dept = await get_department(session, department_id)
    if (await session.execute(select(Department.id).where(Department.parent_id == dept.id).limit(1))).first():
        raise Conflict(f"Move or delete {dept.name}'s sub-departments first")
    if (await session.execute(select(Employee.id).where(Employee.department_id == dept.id).limit(1))).first():
        raise Conflict(f"Move {dept.name}'s members to another department first")
    if await _used_by_calendar(session, dept.id):
        raise Conflict(f"{dept.name} has team calendar events")
    before = _department_snapshot(dept)
    await session.delete(dept)
    await session.flush()
    await audit.record(
        session,
        actor_id=actor_id,
        action="department.deleted",
        entity_type="department",
        entity_id=department_id,
        before=before,
    )


async def _used_by_calendar(session: AsyncSession, department_id: uuid.UUID) -> bool:
    from sqlalchemy import text as sql

    row = await session.execute(
        sql("SELECT 1 FROM calendar_events WHERE department_id = :d LIMIT 1"), {"d": department_id}
    )
    return row.first() is not None


# ---- department managers (docs/department-managers-plan.md) ----------------------------------------------


@dataclass
class Tree:
    """All departments, for walking up and down. Small: a company has tens of departments, not thousands."""

    by_id: dict[uuid.UUID, Department]
    children: dict[uuid.UUID, list[uuid.UUID]]
    members: dict[uuid.UUID, set[uuid.UUID]]  # department -> employees placed directly in it

    def subtree(self, department_id: uuid.UUID) -> set[uuid.UUID]:
        """The department and every department below it."""
        out: set[uuid.UUID] = set()
        stack = [department_id]
        while stack:
            d = stack.pop()
            if d not in out:
                out.add(d)
                stack.extend(self.children.get(d, []))
        return out

    def ancestors(self, department_id: uuid.UUID) -> list[uuid.UUID]:
        """Parent first, then up to the root."""
        out: list[uuid.UUID] = []
        at = self.by_id[department_id].parent_id if department_id in self.by_id else None
        while at is not None and at not in out and at in self.by_id:
            out.append(at)
            at = self.by_id[at].parent_id
        return out

    def people_under(self, department_id: uuid.UUID) -> set[uuid.UUID]:
        return set().union(*(self.members.get(d, set()) for d in self.subtree(department_id)))

    def topmost_managed(self, manager_id: uuid.UUID) -> list[Department]:
        """The departments this person manages, leaving out any that sit under another they also manage (those
        are already counted in the higher one)."""
        managed = {d.id for d in self.by_id.values() if d.manager_employee_id == manager_id}
        return [
            self.by_id[d]
            for d in sorted(managed, key=lambda i: self.by_id[i].name.lower())
            if not managed.intersection(self.ancestors(d))
        ]

    def team(self, manager_id: uuid.UUID) -> set[uuid.UUID]:
        """Everyone in the departments this person manages, sub-departments included, but not themselves."""
        out: set[uuid.UUID] = set()
        for d in self.topmost_managed(manager_id):
            out |= self.people_under(d.id)
        out.discard(manager_id)
        return out


async def department_tree(session: AsyncSession) -> Tree:
    depts = await list_departments(session)
    children: dict[uuid.UUID, list[uuid.UUID]] = {}
    for d in depts:
        if d.parent_id is not None:
            children.setdefault(d.parent_id, []).append(d.id)
    members: dict[uuid.UUID, set[uuid.UUID]] = {}
    rows = await session.execute(select(Employee.department_id, Employee.id).where(Employee.department_id.is_not(None)))
    for dept_id, emp_id in rows.all():
        if dept_id is not None:
            members.setdefault(dept_id, set()).add(emp_id)

    return Tree({d.id: d for d in depts}, children, members)


async def is_department_manager(session: AsyncSession, employee: Employee) -> bool:
    """Whether this person manages a department and may act as its manager (staff who haven't left)."""
    if employee.status == "terminated":
        return False
    managed = await session.execute(select(Department.id).where(Department.manager_employee_id == employee.id).limit(1))
    return managed.first() is not None and not await is_restricted(session, employee)


async def department_managers(session: AsyncSession) -> list[Employee]:
    """Everyone who manages a department and may act as its manager."""
    ids = (
        await session.execute(
            select(Department.manager_employee_id).where(Department.manager_employee_id.is_not(None)).distinct()
        )
    ).scalars()
    out = []
    for employee_id in ids:
        e = await session.get(Employee, employee_id)
        if e is not None and await is_department_manager(session, e):
            out.append(e)
    return out


async def team_ids(session: AsyncSession, manager_id: uuid.UUID) -> set[uuid.UUID]:
    """The members a department manager sees: everyone under the departments they manage, except themselves."""
    if not (
        await session.execute(select(Department.id).where(Department.manager_employee_id == manager_id).limit(1))
    ).first():
        return set()
    return (await department_tree(session)).team(manager_id)


async def team_ids_for_user(session: AsyncSession, user_id: uuid.UUID) -> set[uuid.UUID]:
    own = await for_user(session, user_id)
    if own is None or not await is_department_manager(session, own):
        return set()
    return await team_ids(session, own.id)


async def visible_ids(session: AsyncSession, user: Any, permission: str) -> set[uuid.UUID] | None:
    """Employee ids `user` may see under `permission`; None = everyone. Own: themselves. Project: also the teams of
    their projects. Department: also everyone in the departments they manage (docs/department-managers-plan.md)."""
    scope = user.scope_for(permission)
    if scope == rbac.Scope.ALL:
        return None
    if scope is None:
        return set()
    own = await for_user(session, user.id)
    if own is None:
        return set()
    ids = {own.id}
    if scope.rank >= rbac.Scope.PROJECT.rank and rbac.Scope.PROJECT in rbac.get_permission(permission).scopes:
        from app.modules.projects import api as projects  # projects depends on this module

        ids |= await projects.team_ids(session, await projects.connected_project_ids(session, {own.id}))
    if scope == rbac.Scope.DEPARTMENT:
        ids |= await team_ids(session, own.id)
    return ids


async def _nearest_manager_id(
    session: AsyncSession, tree: Tree, employee: Employee, eligible: dict[uuid.UUID, bool]
) -> uuid.UUID | None:
    """The nearest department manager above this employee other than themselves, among staff who haven't left.
    `eligible` caches who qualifies, across calls."""
    if employee.department_id is None or employee.department_id not in tree.by_id:
        return None
    for dept_id in [employee.department_id, *tree.ancestors(employee.department_id)]:
        manager_id = tree.by_id[dept_id].manager_employee_id
        if manager_id is None or manager_id == employee.id:
            continue
        if manager_id not in eligible:
            manager = await session.get(Employee, manager_id)
            eligible[manager_id] = manager is not None and await is_department_manager(session, manager)
        if eligible[manager_id]:
            return manager_id
    return None


async def department_manager_of(session: AsyncSession, employee: Employee) -> Employee | None:
    """The nearest department manager above this employee: their own department's, or, when they manage that
    one themselves, the next one up with a manager. Only staff who haven't left."""
    manager_id = await _nearest_manager_id(session, await department_tree(session), employee, {})
    return await session.get(Employee, manager_id) if manager_id else None


async def find_by_email(session: AsyncSession, email: str) -> Employee | None:
    return (
        await session.execute(select(Employee).where(func.lower(Employee.email) == email.strip().lower()).limit(1))
    ).scalar_one_or_none()


async def department_by_name(session: AsyncSession, name: str) -> Department | None:
    return (
        await session.execute(select(Department).where(func.lower(Department.name) == name.strip().lower()))
    ).scalar_one_or_none()


async def by_ids(session: AsyncSession, ids: list[uuid.UUID]) -> list[Employee]:
    if not ids:
        return []
    return list((await session.execute(select(Employee).where(Employee.id.in_(ids)))).scalars())


async def active_in(
    session: AsyncSession, *, department_id: uuid.UUID | None = None, on: date | None = None
) -> list[Employee]:
    """Current staff (not terminated), optionally of one department."""
    stmt = select(Employee).where(Employee.status != "terminated").order_by(Employee.full_name)
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    if on:
        stmt = stmt.where(Employee.start_date <= on, or_(Employee.end_date.is_(None), Employee.end_date >= on))
    return list((await session.execute(stmt)).scalars())


async def direct_report_ids(session: AsyncSession, manager_id: uuid.UUID) -> set[uuid.UUID]:
    """The people whose weekly reports this employee reviews: those who report to them ("Reports to"), and those
    with no "Reports to" whose nearest department manager they are (docs/department-managers-plan.md, decision 5)."""
    out = set((await session.execute(select(Employee.id).where(Employee.reports_to_id == manager_id))).scalars())
    tree = await department_tree(session)
    members = tree.team(manager_id)
    if not members:
        return out
    eligible: dict[uuid.UUID, bool] = {}
    for e in await by_ids(session, list(members)):
        if e.reports_to_id is None and await _nearest_manager_id(session, tree, e, eligible) == manager_id:
            out.add(e.id)
    return out
