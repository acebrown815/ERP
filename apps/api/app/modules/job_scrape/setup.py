"""Registrations this module makes with shared services at startup."""

from app.core.db import SessionLocal
from app.modules.bidding import api as bidding
from app.modules.job_scrape import service


async def _jobs() -> list[bidding.JobTab] | None:
    """Bidding -> Jobs: the saved jobs, as the job-list sheet's tabs. None until the scraper has saved any."""
    async with SessionLocal() as session:
        by_tab = await service.jobs_by_tab(session)
    if by_tab is None:
        return None
    return [bidding.JobTab(name=tab, header=list(service.JOB_COLUMNS), rows=rows) for tab, rows in by_tab.items()]


def setup() -> None:
    bidding.register_jobs_source(_jobs)
