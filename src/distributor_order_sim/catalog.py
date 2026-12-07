"""Fictional wholesalers and a fake catalog. Every name, SKU, price and account here is invented."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, Tuple


@dataclass(frozen=True)
class Item:
    sku: str
    description: str
    cost: Decimal
    stock: int = 12
    # "ffl_item" stands for goods a real wholesaler only ships to a licensed dealer. The simulator
    # refuses to send those to a ship-to type of "customer", so you can test that you never ask.
    category: str = "general"


@dataclass(frozen=True)
class WholesalerProfile:
    id: str
    display_name: str
    protocol: str  # "rest", "csv_drop" or "po_sheet"
    account: str
    dedupes_po: bool  # True: a re-sent PO number is refused. False: it quietly adds to the order.
    blurb: str


def _items(*rows: Tuple[str, str, str, str]) -> Dict[str, Item]:
    return {sku: Item(sku, desc, Decimal(cost), category=cat) for sku, desc, cost, cat in rows}


# Fake SKUs. "SIM-" keeps them from ever being mistaken for a real part number.
CATALOG: Dict[str, Item] = _items(
    ("SIM-PISTOL-9", "Sample 9mm pistol (demo)", "412.50", "ffl_item"),
    ("SIM-RIFLE-22", "Sample .22 rifle (demo)", "198.00", "ffl_item"),
    ("SIM-MAG-15", "Sample 15-round magazine (demo)", "11.25", "general"),
    ("SIM-HOLSTER-A", "Sample belt holster (demo)", "24.80", "general"),
    ("SIM-CLEAN-KIT", "Sample cleaning kit (demo)", "9.40", "general"),
    ("SIM-OPTIC-RD", "Sample red-dot optic (demo)", "86.00", "general"),
)

PROFILES: Dict[str, WholesalerProfile] = {
    p.id: p
    for p in (
        WholesalerProfile(
            "example-wholesale",
            "Example Wholesale",
            "rest",
            "DEMO-0001",
            True,
            "A tidy JSON web API. Refuses a re-sent PO number.",
        ),
        WholesalerProfile(
            "sample-supply",
            "Sample Supply Co",
            "rest",
            "DEMO-0002",
            False,
            "A JSON web API with a nasty quirk: re-sending a PO number adds to the open order.",
        ),
        WholesalerProfile(
            "demo-distributing",
            "Demo Distributing",
            "csv_drop",
            "DEMO-0003",
            True,
            "Drop a CSV in a folder; a reply CSV appears a moment later (think FTP/SFTP).",
        ),
        WholesalerProfile(
            "mock-trade-partners",
            "Mock Trade Partners",
            "po_sheet",
            "DEMO-0004",
            True,
            "No API. You send a PO sheet by email and a rep replies by email.",
        ),
    )
}

DEFAULT_PROFILE = "example-wholesale"
