"""The wholesaler brain: a catalog, an order book and the ways ordering goes wrong.

Front ends (the web API, the file drop, the PO sheet) are thin translators around this class, so
every protocol misbehaves in exactly the same way for the same scenario.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional

from .catalog import CATALOG, Item, WholesalerProfile

# scenario id -> what it simulates
SCENARIOS: Dict[str, str] = {
    "success": "Everything works. The full quantity is ordered.",
    "out_of_stock": "The item has no stock. The price list shows 0 and orders are refused.",
    "partial": "The wholesaler confirms fewer units than you ordered.",
    "price_changed": "The cost is 12% higher than your last price list. Orders still go through at the new price.",
    "auth_failure": "Your login or account number is refused.",
    "timeout": "The order is placed, but the reply never arrives.",
    "duplicate": "A first attempt got through earlier and you never heard back. Now you send it again.",
}

PRICE_JUMP = Decimal("1.12")
CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Order:
    order_no: str
    po: str
    sku: str
    qty_requested: int
    qty_confirmed: int
    unit_cost: Decimal
    ship_to_type: str
    account: str
    carrier: str = ""
    tracking_number: str = ""

    @property
    def shipped(self) -> bool:
        return bool(self.tracking_number)


# Reply kinds
ACCEPTED = "accepted"
PARTIAL = "partial"
OUT_OF_STOCK = "out_of_stock"
DUPLICATE = "duplicate"
AUTH_FAILED = "auth_failed"
UNKNOWN_SKU = "unknown_sku"
NOT_ALLOWED = "ship_to_not_allowed"
BAD_REQUEST = "bad_request"
LOST = "lost"  # the order was handled, but the front end must not reply


@dataclass
class Reply:
    kind: str
    order: Optional[Order] = None
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.kind in (ACCEPTED, PARTIAL)


@dataclass
class Quote:
    sku: str
    description: str
    qty_available: int
    unit_cost: Decimal


@dataclass
class Wholesaler:
    profile: WholesalerProfile
    scenario: str = "success"
    catalog: Dict[str, Item] = field(default_factory=lambda: dict(CATALOG))
    book: Dict[str, Order] = field(default_factory=dict)  # PO number -> its one order
    calls: List[str] = field(default_factory=list)  # a plain log, handy in tests
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    _seq: int = 1000

    def __post_init__(self) -> None:
        self.set_scenario(self.scenario)

    # ----- configuration -------------------------------------------------------------
    def set_scenario(self, scenario: str) -> None:
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario {scenario!r}; pick one of {', '.join(SCENARIOS)}")
        self.scenario = scenario

    def valid_account(self, account: str) -> bool:
        return account == self.profile.account and self.scenario != "auth_failure"

    @staticmethod
    def valid_key(api_key: str) -> bool:
        """Any made-up key that starts with ``demo-`` works. Real keys never do."""
        return api_key.startswith("demo-") and len(api_key) > 5

    # ----- reads ---------------------------------------------------------------------
    def quote(self, sku: str, scenario: Optional[str] = None) -> Optional[Quote]:
        scenario = scenario or self.scenario
        item = self.catalog.get(sku)
        if item is None:
            return None
        cost = item.cost
        stock = item.stock
        if scenario == "out_of_stock":
            stock = 0
        if scenario == "price_changed":
            cost = money(cost * PRICE_JUMP)
        return Quote(sku, item.description, stock, money(cost))

    def orders_for_po(self, po: str) -> List[Order]:
        with self._lock:
            order = self.book.get(po)
            return [order] if order else []

    def qty_on_book(self, po: str) -> int:
        order = self.book.get(po)
        return order.qty_confirmed if order else 0

    # ----- writes --------------------------------------------------------------------
    def _new_order_no(self) -> str:
        self._seq += 1
        prefix = "".join(w[0] for w in self.profile.display_name.split()).upper()
        return f"{prefix}-{self._seq}"

    def _place(self, po: str, sku: str, qty: int, ship_to_type: str, account: str, confirm: int) -> Order:
        """Put ``confirm`` units on the book. A re-sent PO adds to the open order."""
        existing = self.book.get(po)
        if existing is not None:
            existing.qty_requested += qty
            existing.qty_confirmed += confirm
            return existing
        quote = self.quote(sku)
        assert quote is not None  # noqa: S101 - callers check the SKU first
        order = Order(self._new_order_no(), po, sku, qty, confirm, quote.unit_cost, ship_to_type, account)
        self.book[po] = order
        return order

    def place(
        self,
        po: str,
        sku: str,
        qty: int,
        ship_to_type: str = "store",
        account: Optional[str] = None,
        scenario: Optional[str] = None,
    ) -> Reply:
        """Handle one order request the way this wholesaler would under ``scenario``."""
        scenario = scenario or self.scenario
        account = account if account is not None else self.profile.account
        with self._lock:
            self.calls.append(f"place {po} {sku} x{qty}")
            if scenario == "auth_failure" or account != self.profile.account:
                return Reply(AUTH_FAILED, message="account or login not recognised")
            item = self.catalog.get(sku)
            if item is None:
                return Reply(UNKNOWN_SKU, message=f"unknown item {sku}")
            if not po or qty < 1:
                return Reply(BAD_REQUEST, message="a PO number and a quantity of at least 1 are required")
            if item.category == "ffl_item" and ship_to_type == "customer":
                return Reply(NOT_ALLOWED, message="this item ships to a licensed dealer only")
            if scenario == "out_of_stock":
                return Reply(OUT_OF_STOCK, message="item out of stock")
            if scenario == "duplicate" and po not in self.book:
                # the earlier attempt that the shop never heard back about
                self._place(po, sku, qty, ship_to_type, account, qty)
            existing = self.book.get(po)
            if existing is not None and self.profile.dedupes_po:
                return Reply(DUPLICATE, existing, f"PO {po} is already on file as order {existing.order_no}")
            confirm = qty
            if scenario == "partial" and qty > 1:
                confirm = qty - 1
            order = self._place(po, sku, qty, ship_to_type, account, confirm)
            if scenario == "timeout":
                return Reply(LOST, order, "order placed; reply lost")
            kind = PARTIAL if order.qty_confirmed < order.qty_requested else ACCEPTED
            return Reply(kind, order)

    def prior_attempt(self, po: str, sku: str, qty: int, ship_to_type: str = "store") -> Order:
        """Put an order on the book as if an earlier attempt got through (the ``duplicate`` setup)."""
        with self._lock:
            return self._place(po, sku, qty, ship_to_type, self.profile.account, qty)

    def ship(self, po: str) -> Optional[Order]:
        """Mark the PO's order shipped with a fake carrier and tracking number."""
        with self._lock:
            order = self.book.get(po)
            if order is None:
                return None
            if not order.shipped:
                order.carrier = "Example Parcel"
                order.tracking_number = f"SIMTRK{abs(hash_stable(order.order_no)) % 10**9:09d}"
            return order

    def reset(self) -> None:
        with self._lock:
            self.book.clear()
            self.calls.clear()


def hash_stable(text: str) -> int:
    """A tiny deterministic hash (Python's own ``hash`` changes every run)."""
    h = 5381
    for ch in text:
        h = ((h * 33) + ord(ch)) & 0xFFFFFFFF
    return h
