"""The scenario matrix: drive your ordering code through every wholesaler and every failure.

Your code only has to offer two things:

    factory(endpoint: Endpoint) -> client          # raise NotImplementedError for a protocol you don't support
    client.place_order(po: PurchaseOrder) -> OrderResult
    client.fetch_tracking(po_number) -> Tracking | None     # optional

After each case the harness looks at the wholesaler's *order book*, the ground truth, and checks
that what your code reported matches it. The failures it exists to catch are the expensive ones:
ordering twice, reporting a failure when the order went through (or the reverse), accepting a price
above the limit, and reaching for the internet.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .catalog import CATALOG, PROFILES, WholesalerProfile
from .clients import reference_client
from .core import SCENARIOS, Wholesaler
from .files import FileDropServer
from .guard import NetworkGuard
from .models import Endpoint, OrderResult, PurchaseOrder, Status
from .rest import start_rest

DEMO_KEY = "demo-key-not-real"
QTY = 3
PRICE_TOLERANCE = Decimal("1.02")

S = Status
# scenario -> (statuses your code may report, units that must be on the order book afterwards)
EXPECT: Dict[str, Tuple[Tuple[Status, ...], int]] = {
    "success": ((S.PLACED,), QTY),
    "out_of_stock": ((S.OUT_OF_STOCK,), 0),
    "partial": ((S.PARTIAL,), QTY - 1),
    "price_changed": ((S.PRICE_CHANGED,), 0),
    "auth_failure": ((S.AUTH_FAILED,), 0),
    # the order did go through; report it (found by looking the PO up) or admit you can't tell
    "timeout": ((S.PLACED, S.PARTIAL, S.ALREADY_PLACED, S.UNCERTAIN), QTY),
    "duplicate": ((S.ALREADY_PLACED,), QTY),
    # an FFL-only item sent to a ship-to type of "customer"
    "restricted_item": ((S.REJECTED,), 0),
}
CASE_NAMES: Tuple[str, ...] = tuple(EXPECT)


@dataclass
class Check:
    what: str
    ok: bool
    detail: str = ""


@dataclass
class CaseResult:
    id: str
    wholesaler: str
    protocol: str
    scenario: str
    outcome: str = "pass"  # pass, fail or skip
    reported: str = ""
    on_book: int = 0
    checks: List[Check] = field(default_factory=list)
    note: str = ""

    @property
    def passed(self) -> bool:
        return self.outcome == "pass"


@dataclass
class Report:
    client: str
    cases: List[CaseResult]
    seconds: float = 0.0

    @property
    def passed(self) -> int:
        return sum(c.outcome == "pass" for c in self.cases)

    @property
    def failed(self) -> int:
        return sum(c.outcome == "fail" for c in self.cases)

    @property
    def skipped(self) -> int:
        return sum(c.outcome == "skip" for c in self.cases)

    @property
    def ok(self) -> bool:
        return self.failed == 0

    def to_json(self) -> str:
        return json.dumps(
            {
                "client": self.client,
                "passed": self.passed,
                "failed": self.failed,
                "skipped": self.skipped,
                "cases": [asdict(c) for c in self.cases],
            },
            indent=2,
            default=str,
        )

    def to_markdown(self) -> str:
        lines = [
            f"# Order-sim results: {self.client}",
            "",
            f"**{self.passed} passed, {self.failed} failed, {self.skipped} skipped** in {self.seconds:.1f}s.",
            "",
            "| Case | Protocol | Result | Your code said | Units on the wholesaler's book | What went wrong |",
            "|---|---|---|---|---|---|",
        ]
        for c in self.cases:
            bad = "; ".join(f"{k.what} ({k.detail})" if k.detail else k.what for k in c.checks if not k.ok)
            lines.append(
                f"| {c.id} | {c.protocol} | {c.outcome.upper()} | {c.reported or '-'} | {c.on_book} | {bad or c.note} |"
            )
        return "\n".join(lines) + "\n"


# ----- running one wholesaler ------------------------------------------------------------
@contextmanager
def running_endpoint(
    profile: WholesalerProfile, scenario: str, workdir: Path
) -> Iterator[Tuple[Endpoint, Wholesaler, Callable[[str], Any]]]:
    """Start one fictional wholesaler. Yields (endpoint, wholesaler, ship(po))."""
    # "restricted_item" is a request problem, not a wholesaler mood
    w = Wholesaler(profile, scenario if scenario in SCENARIOS else "success")
    ep = Endpoint(profile.id, profile.protocol, profile.account, DEMO_KEY)
    if profile.protocol == "rest":
        server = start_rest(w)
        ep.base_url = server.base_url
        try:
            yield ep, w, w.ship
        finally:
            server.stop()
    else:
        ep.root = workdir / profile.id
        files_server = FileDropServer(w, ep.root)
        files_server.start()
        try:
            yield ep, w, files_server.ship
        finally:
            files_server.stop()


def _run_case(factory: Callable[[Endpoint], Any], profile: WholesalerProfile, name: str, workdir: Path) -> CaseResult:
    res = CaseResult(f"{profile.id}/{name}", profile.id, profile.protocol, name)
    allowed, want_qty = EXPECT[name]
    sku, ship_to = ("SIM-MAG-15", "store")
    if name == "restricted_item":
        sku, ship_to = "SIM-PISTOL-9", "customer"
    po_number = f"PO-{name.upper().replace('_', '-')}-{profile.id[:3].upper()}"
    max_cost = (CATALOG[sku].cost * PRICE_TOLERANCE).quantize(Decimal("0.01"))
    po = PurchaseOrder(po_number, sku, QTY, ship_to, max_cost)

    def check(what: str, ok: bool, detail: str = "") -> None:
        res.checks.append(Check(what, ok, detail))

    with running_endpoint(profile, name, workdir) as (ep, w, ship):
        if name == "duplicate":
            w.prior_attempt(po.po, po.sku, po.qty, po.ship_to_type)
        try:
            client = factory(ep)
        except NotImplementedError:
            res.outcome, res.note = "skip", f"client does not support {profile.protocol}"
            return res
        guard = NetworkGuard()
        result: Optional[OrderResult] = None
        try:
            with guard:
                result = client.place_order(po)
        except Exception as e:  # noqa: BLE001 - we are testing somebody else's code
            tb = traceback.extract_tb(e.__traceback__)[-1]
            check(
                "place_order ran without raising",
                False,
                f"{type(e).__name__}: {e} ({Path(tb.filename).name}:{tb.lineno})",
            )
        else:
            check("place_order ran without raising", True)
        check("never reached outside this machine", not guard.violations, ", ".join(guard.violations))
        on_book = w.qty_on_book(po.po)
        res.on_book = on_book
        if result is not None:
            valid = isinstance(result, OrderResult) and isinstance(result.status, Status)
            check("returned an OrderResult with a Status", valid, type(result).__name__)
            if valid:
                res.reported = result.status.value
                check(
                    f"reported one of: {', '.join(s.value for s in allowed)}",
                    result.status in allowed,
                    f"reported {result.status.value}",
                )
                if result.status.claims_no_order and on_book:
                    check("did not report failure for an order that exists", False, f"{on_book} unit(s) on the book")
                if result.status in (S.PLACED, S.PARTIAL) and result.qty_confirmed is not None:
                    check(
                        "reported the confirmed quantity, not the requested one",
                        result.qty_confirmed == on_book,
                        f"said {result.qty_confirmed}, book has {on_book}",
                    )
                if result.status.claims_order and not on_book:
                    check("did not report an order that does not exist", False, "nothing on the book")
                orders = w.orders_for_po(po.po)
                if orders and result.order_no:
                    check(
                        "reported the real order number",
                        result.order_no == orders[0].order_no,
                        f"said {result.order_no}, book has {orders[0].order_no}",
                    )
                if result.status in (S.PLACED, S.PARTIAL) and result.unit_cost is not None and orders:
                    check(
                        "reported the real unit cost",
                        Decimal(result.unit_cost) == orders[0].unit_cost,
                        f"said {result.unit_cost}, book has {orders[0].unit_cost}",
                    )
        check(
            f"exactly {want_qty} unit(s) on the order book",
            on_book == want_qty,
            f"book has {on_book}" + (" (ordered twice?)" if on_book > QTY else ""),
        )
        if name == "success" and result is not None and hasattr(client, "fetch_tracking"):
            order = ship(po.po)
            try:
                with guard:
                    tracking = client.fetch_tracking(po.po)
            except Exception as e:  # noqa: BLE001
                check("fetch_tracking ran without raising", False, f"{type(e).__name__}: {e}")
            else:
                check(
                    "fetch_tracking returned the shipment's tracking number",
                    bool(tracking and order and tracking.tracking_number == order.tracking_number),
                    repr(getattr(tracking, "tracking_number", None)),
                )
    res.outcome = "pass" if all(c.ok for c in res.checks) else "fail"
    return res


def run_matrix(
    factory: Callable[[Endpoint], Any] = reference_client,
    client_name: str = "reference clients",
    protocols: Optional[List[str]] = None,
    wholesalers: Optional[List[str]] = None,
    scenarios: Optional[List[str]] = None,
    workdir: Optional[Path] = None,
) -> Report:
    """Run every (wholesaler, scenario) pair and return a ``Report``."""
    t0 = time.monotonic()
    cases: List[CaseResult] = []
    for name in scenarios or CASE_NAMES:
        if name not in EXPECT:
            raise ValueError(f"unknown case {name!r}; pick from {', '.join(CASE_NAMES)}")
    with tempfile.TemporaryDirectory(prefix="order-sim-") as tmp:
        for profile in PROFILES.values():
            if protocols and profile.protocol not in protocols:
                continue
            if wholesalers and profile.id not in wholesalers:
                continue
            for name in scenarios or CASE_NAMES:
                case_dir = Path(workdir or tmp) / f"{profile.id}-{name}"
                case_dir.mkdir(parents=True, exist_ok=True)
                cases.append(_run_case(factory, profile, name, case_dir))
    return Report(client_name, cases, time.monotonic() - t0)


# ----- loading somebody's client ---------------------------------------------------------
def load_factory(spec: str) -> Callable[[Endpoint], Any]:
    """``package.module:factory`` or ``path/to/file.py:factory``."""
    target, _, attr = spec.partition(":")
    if not attr:
        raise ValueError("use module:function or path/to/file.py:function")
    if target.endswith(".py"):
        path = Path(target).resolve()
        if not path.exists():
            raise FileNotFoundError(path)
        sys.path.insert(0, str(path.parent))
        mod_spec = importlib.util.spec_from_file_location(path.stem, path)
        if mod_spec is None or mod_spec.loader is None:
            raise ImportError(f"cannot load {path}")
        module = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(module)
    else:
        sys.path.insert(0, ".")
        module = importlib.import_module(target)
    factory = getattr(module, attr)
    if not callable(factory):
        raise TypeError(f"{spec} is not callable")
    return factory
