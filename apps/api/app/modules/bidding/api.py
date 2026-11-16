"""Public facade of the bidding module. It reads sheets and owns no bid data.

platform_bids uses it: it takes the tabs of the bids sheet assigned to a platform (register_tab_consumer), and lists
the job-board bids (the other tabs) next to its own.
"""

from app.modules.bidding.cache import TabConsumer, register_tab_consumer
from app.modules.bidding.deps import get_cache
from app.modules.bidding.normalize import name_key
from app.modules.bidding.sheets import BidTab
from app.modules.bidding.snapshot import Bid, Snapshot

__all__ = ["Bid", "BidTab", "Snapshot", "TabConsumer", "get_cache", "name_key", "register_tab_consumer"]
