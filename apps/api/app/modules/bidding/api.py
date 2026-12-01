"""Public facade of the bidding module. It reads sheets and owns no bid data.

platform_bids uses it: it takes the tabs of the bids sheet assigned to a platform (register_tab_consumer), and lists
the job-board bids (the other tabs) next to its own. job_scrape uses it: the job list comes from its database once it
has saved jobs (register_jobs_source), and it writes to the job-list sheet configured here (job_sheet).
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.bidding import store
from app.modules.bidding.cache import register_jobs_source, register_tab_consumer
from app.modules.bidding.deps import get_cache
from app.modules.bidding.normalize import name_key
from app.modules.bidding.sheets import BidTab, JobTab
from app.modules.bidding.snapshot import Bid, Snapshot


async def job_sheet(session: AsyncSession) -> tuple[str, str] | None:
    """(web app URL, token) of the job-list sheet (Bidding -> Bidding Sheets), or None when it isn't set."""
    cfg = await store.load(session)
    return (cfg.jobs_url, cfg.jobs_token) if cfg.jobs_configured else None


__all__ = [
    "Bid",
    "BidTab",
    "JobTab",
    "Snapshot",
    "get_cache",
    "job_sheet",
    "name_key",
    "register_jobs_source",
    "register_tab_consumer",
]
