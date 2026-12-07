"""distributor-order-sim: practice wholesale ordering offline, before you have a wholesaler account.

Fictional wholesalers ("Example Wholesale" and friends) speak three common ordering styles
(a JSON web API, a CSV file drop and an emailed PO sheet) and can be told to misbehave in the
ways real ones do: out of stock, short shipments, price changes, login failures, lost replies
and duplicate POs. A test harness drives *your* ordering code through every combination and
checks that it never orders twice, never lies about what was ordered and never touches the
internet.

Nothing here is a real wholesaler, and nothing talks to one.
"""

from .catalog import PROFILES, WholesalerProfile
from .core import SCENARIOS, Order, Reply, Wholesaler
from .models import Endpoint, OrderResult, PurchaseOrder, Status, Tracking

__version__ = "0.1.0"

__all__ = [
    "PROFILES",
    "SCENARIOS",
    "Endpoint",
    "Order",
    "OrderResult",
    "PurchaseOrder",
    "Reply",
    "Status",
    "Tracking",
    "Wholesaler",
    "WholesalerProfile",
    "__version__",
]
