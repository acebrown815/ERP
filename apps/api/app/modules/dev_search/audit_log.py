"""Audit-log entries for GitHub operations (Settings -> Audit logs, "GitHub"): a search started, developers exported
to a sheet, and developers downloaded as CSV."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit import api as audit
from app.modules.auth.api import CurrentUser


async def record(
    session: AsyncSession,
    user: CurrentUser,
    action: str,
    entity_type: str,
    entity_id: Any = None,
    after: dict[str, Any] | None = None,
) -> None:
    """One entry, "github." + action, in the caller's transaction."""
    await audit.record(
        session,
        actor_id=user.id,
        action=f"github.{action}",
        entity_type=entity_type,
        entity_id=entity_id,
        after=after,
    )
