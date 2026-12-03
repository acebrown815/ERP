"""Public facade of the job scraper module (Bidding -> Job scraper). The scrapes run in their own process
(app/job_scraper.py); Bidding -> Jobs reads what they saved through the source registered in setup.py."""

from app.modules.job_scrape.service import ProxyTraffic, jobs_by_tab, proxy_traffic, tab_names

__all__ = ["ProxyTraffic", "jobs_by_tab", "proxy_traffic", "tab_names"]
