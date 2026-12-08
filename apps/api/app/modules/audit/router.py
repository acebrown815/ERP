import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.core.pagination import Page, PageParams, page_params, paginate
from app.core.sorting import DescParam, SortParam, apply_sort
from app.modules.audit.models import AuditLog
from app.modules.audit.service import verify_chain
from app.modules.auth.api import CurrentUser, require, user_name_sql
from app.modules.rbac.api import Scope

router = APIRouter(prefix="/audit-logs", tags=["audit"])


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    at: datetime
    actor_user_id: uuid.UUID | None
    actor_name: str | None = None  # for readers who can't list users
    action: str
    entity_type: str
    entity_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    request_id: str | None
    ip: str | None

    @field_validator("ip", mode="before")
    @classmethod
    def _ip_to_str(cls, value: object) -> str | None:  # INET comes back as an ipaddress object
        return None if value is None else str(value)


class ChainStatus(BaseModel):
    ok: bool
    first_broken_id: int | None
    rows_checked: int


@router.get("", response_model=Page[AuditLogOut])
async def list_audit_logs(
    params: PageParams = Depends(page_params),
    entity_type: str | None = None,
    entity_id: str | None = None,
    actor_user_id: uuid.UUID | None = None,
    action: Annotated[str | None, Query(description="Exact action or prefix ending in '.', e.g. 'category.'")] = None,
    date_from: datetime | None = Query(default=None, alias="from"),
    date_to: datetime | None = Query(default=None, alias="to"),
    sort: SortParam = None,
    desc: DescParam = False,
    user: CurrentUser = Depends(require("audit.read")),
    session: AsyncSession = Depends(get_session),
) -> Page[AuditLogOut]:
    """Everything, with audit.read for all. With "own": what they did, changes to their own records, and what their
    hired managers did on their projects (and their hired managers' sign-ins)."""
    stmt = select(AuditLog).order_by(AuditLog.id.desc())
    if user.scope_for("audit.read") != Scope.ALL:
        stmt = stmt.where(await _own(session, user))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if actor_user_id:
        stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action) if action.endswith(".") else AuditLog.action == action)
    if date_from:
        stmt = stmt.where(AuditLog.at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.at < date_to)
    stmt = apply_sort(
        stmt,
        sort,
        desc,
        {
            "at": AuditLog.at,
            "actor_user_id": user_name_sql(AuditLog.actor_user_id),
            "action": AuditLog.action,
            "ip": AuditLog.ip,
        },
    )
    rows, total = await paginate(session, stmt, params)
    names = await lookup.resolve(session, "user", (r.actor_user_id for r in rows))
    items = [AuditLogOut.model_validate(r).model_copy(update={"actor_name": names.get(r.actor_user_id)}) for r in rows]
    return Page(items=items, total=total, page=params.page, page_size=params.page_size)


HIRE_ENTITIES = ("project", "task", "payment_entry")


async def _own(session: AsyncSession, user: CurrentUser) -> ColumnElement[bool]:
    """The rows an "own" reader sees."""
    from app.modules.employees import api as employees
    from app.modules.payments import api as payments
    from app.modules.projects import api as projects
    from app.modules.tasks import api as tasks

    seen: list[ColumnElement[bool]] = [
        AuditLog.actor_user_id == user.id,
        and_(AuditLog.entity_type == "user", AuditLog.entity_id == str(user.id)),
    ]
    me = await employees.for_user(session, user.id)
    if me is None:
        return or_(*seen)
    seen.append(and_(AuditLog.entity_type == "employee", AuditLog.entity_id == str(me.id)))
    # Their hired managers: hires on projects they manage. A hire shared with another manager shows here only for
    # this one's projects; their sign-ins show too.
    mine: dict[uuid.UUID, set[uuid.UUID]] = {}
    for p in await projects.with_hires(session):
        if p.manager_employee_id == me.id and p.hire_employee_id is not None:
            mine.setdefault(p.hire_employee_id, set()).add(p.id)
    hire_users = {h.id: h.user_id for h in await employees.all_hires(session) if h.user_id is not None}
    for hire_id, project_ids in mine.items():
        hire_user = hire_users.get(hire_id)
        if hire_user is None:
            continue
        ids = [
            *project_ids,
            *await tasks.ids_in_projects(session, project_ids),
            *await payments.ids_in_projects(session, project_ids),
        ]
        seen.append(
            and_(
                AuditLog.actor_user_id == hire_user,
                or_(
                    AuditLog.action.startswith("auth."),
                    and_(AuditLog.entity_type.in_(HIRE_ENTITIES), AuditLog.entity_id.in_([str(i) for i in ids])),
                ),
            )
        )
    return or_(*seen)


@router.get("/verify", response_model=ChainStatus)
async def verify(
    _: CurrentUser = Depends(require("audit.read", Scope.ALL)), session: AsyncSession = Depends(get_session)
) -> ChainStatus:
    ok, broken, checked = await verify_chain(session)
    return ChainStatus(ok=ok, first_broken_id=broken, rows_checked=checked)
