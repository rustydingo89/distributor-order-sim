"""Plain data types shared by the simulator, the clients and the harness."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Optional


class Status(str, enum.Enum):
    """What your ordering code tells the shop happened to one purchase order."""

    PLACED = "placed"  # the full quantity is on order
    PARTIAL = "partial"  # an order exists, but for fewer units than asked
    OUT_OF_STOCK = "out_of_stock"  # nothing ordered: no stock
    PRICE_CHANGED = "price_changed"  # nothing ordered: cost is above what the shop will pay
    AUTH_FAILED = "auth_failed"  # nothing ordered: the wholesaler refused our login or account
    REJECTED = "rejected"  # nothing ordered: the wholesaler refused the order itself
    ALREADY_PLACED = "already_placed"  # this PO was already on file; nothing new was ordered
    UNCERTAIN = "uncertain"  # the order may or may not exist; a human has to check
    ERROR = "error"  # anything else; nothing is known

    @property
    def claims_order(self) -> bool:
        """True when this status says an order exists."""
        return self in (Status.PLACED, Status.PARTIAL, Status.ALREADY_PLACED)

    @property
    def claims_no_order(self) -> bool:
        """True when this status says nothing was ordered."""
        return self in (
            Status.OUT_OF_STOCK,
            Status.PRICE_CHANGED,
            Status.AUTH_FAILED,
            Status.REJECTED,
        )


@dataclass
class PurchaseOrder:
    """One line, one wholesaler. Kept small on purpose."""

    po: str
    sku: str
    qty: int
    ship_to_type: str = "store"  # "store", "dealer" (a transfer dealer) or "customer"
    max_unit_cost: Optional[Decimal] = None  # the most the shop will pay per unit


@dataclass
class OrderResult:
    """What a client returns from ``place_order``."""

    status: Status
    order_no: Optional[str] = None
    qty_confirmed: Optional[int] = None
    unit_cost: Optional[Decimal] = None
    message: str = ""


@dataclass
class Tracking:
    carrier: str
    tracking_number: str
    order_no: str = ""


@dataclass
class Endpoint:
    """Everything a client needs to reach one running fictional wholesaler."""

    name: str  # profile id, e.g. "example-wholesale"
    protocol: str  # "rest", "csv_drop" or "po_sheet"
    account: str  # a made-up account number, never a real one
    api_key: str  # a made-up key; the simulator accepts any key that starts with "demo-"
    base_url: str = ""  # rest only
    root: Optional[Path] = None  # file protocols: the shared folder
    extra: dict = field(default_factory=dict)
