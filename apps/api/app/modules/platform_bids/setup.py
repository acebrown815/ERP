"""Registrations this module makes with shared services at startup."""

from app.core.db import SessionLocal
from app.modules.bidding import api as bidding
from app.modules.platform_bids import service


async def _take_tabs(tabs: list[bidding.BidTab]) -> set[str]:
    """Each time the bids sheet is read: the tabs assigned to a platform become that platform's bids."""
    async with SessionLocal() as session:
        keys = await service.sync_tabs(session, tabs)
        await session.commit()
    return keys


def setup() -> None:
    bidding.register_tab_consumer(_take_tabs)
