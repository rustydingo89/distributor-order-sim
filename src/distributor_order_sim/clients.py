"""Reference ordering clients: a careful example of how to talk to each style of wholesaler.

Copy the parts you like. Each one follows the same rules, which are the rules the harness checks:

1. Look the PO number up first. If it is already on file, do not send it again.
2. Check stock and price before ordering, and refuse a cost above ``max_unit_cost``.
3. If the reply is lost, never just resend. Look the PO up. If you can't tell, say UNCERTAIN.
4. Report exactly what the wholesaler confirmed, not what you asked for.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import files
from .models import Endpoint, OrderResult, PurchaseOrder, Status, Tracking


# ----- web API ---------------------------------------------------------------------------
class RestClient:
    """Orders from a JSON-over-HTTP wholesaler like the ones in ``catalog.PROFILES``."""

    def __init__(self, endpoint: Endpoint, timeout: float = 2.0) -> None:
        self.ep = endpoint
        self.timeout = timeout
        self.token: Optional[str] = None

    def _call(self, method: str, path: str, body: Optional[dict] = None) -> Tuple[int, Dict[str, Any]]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.ep.base_url + path, data=data, method=method)  # noqa: S310
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {}

    def login(self) -> bool:
        status, body = self._call("POST", "/v1/login", {"account": self.ep.account, "api_key": self.ep.api_key})
        if status == 200 and body.get("token"):
            self.token = body["token"]
            return True
        return False

    @staticmethod
    def _from_order(o: Dict[str, Any], placed_now: bool) -> OrderResult:
        confirmed = int(o["qty_confirmed"])
        if not placed_now:
            status = Status.ALREADY_PLACED
        else:
            status = Status.PARTIAL if confirmed < int(o["qty_requested"]) else Status.PLACED
        return OrderResult(status, o["order_no"], confirmed, Decimal(o["unit_cost"]))

    def place_order(self, po: PurchaseOrder) -> OrderResult:
        if not self.login():
            return OrderResult(Status.AUTH_FAILED, message="login refused")
        status, body = self._call("GET", f"/v1/orders?po={po.po}")
        if status == 200 and body.get("orders"):
            r = self._from_order(body["orders"][0], placed_now=False)
            r.message = "PO already on file; not sent again"
            return r
        status, item = self._call("GET", f"/v1/items/{po.sku}")
        if status == 401:
            return OrderResult(Status.AUTH_FAILED, message="not authorised")
        if status != 200:
            return OrderResult(Status.REJECTED, message=f"item lookup failed ({status})")
        if int(item["qty_available"]) < 1:
            return OrderResult(Status.OUT_OF_STOCK, message="no stock")
        cost = Decimal(item["unit_cost"])
        if po.max_unit_cost is not None and cost > po.max_unit_cost:
            return OrderResult(Status.PRICE_CHANGED, unit_cost=cost, message=f"cost {cost} is over {po.max_unit_cost}")
        payload = {"po": po.po, "sku": po.sku, "qty": po.qty, "ship_to_type": po.ship_to_type}
        try:
            status, body = self._call("POST", "/v1/orders", payload)
        except (urllib.error.URLError, OSError, ValueError):
            return self._after_lost_reply(po)
        if status == 201:
            return self._from_order(body, placed_now=True)
        if status == 409:
            return OrderResult(Status.ALREADY_PLACED, body.get("order_no"), message="PO already on file")
        if status == 401:
            return OrderResult(Status.AUTH_FAILED, message="not authorised")
        if status == 422 and body.get("error") == "out_of_stock":
            return OrderResult(Status.OUT_OF_STOCK, message=body.get("message", ""))
        if status == 422:
            return OrderResult(Status.REJECTED, message=body.get("message", ""))
        return OrderResult(Status.ERROR, message=f"unexpected reply {status}")

    def _after_lost_reply(self, po: PurchaseOrder) -> OrderResult:
        """The reply never came. Ask what is on file for the PO; never resend blindly."""
        try:
            status, body = self._call("GET", f"/v1/orders?po={po.po}")
        except (urllib.error.URLError, OSError, ValueError):
            status, body = 0, {}
        if status == 200 and body.get("orders"):
            r = self._from_order(body["orders"][0], placed_now=True)
            r.message = "reply lost; confirmed by looking the PO up"
            return r
        return OrderResult(Status.UNCERTAIN, message="reply lost and the PO could not be confirmed; check by hand")

    def fetch_tracking(self, po: str) -> Optional[Tracking]:
        if not self.token and not self.login():
            return None
        status, body = self._call("GET", f"/v1/orders?po={po}")
        if status != 200 or not body.get("orders"):
            return None
        order_no = body["orders"][0]["order_no"]
        status, ship = self._call("GET", f"/v1/orders/{order_no}/shipment")
        if status != 200:
            return None
        return Tracking(ship["carrier"], ship["tracking_number"], order_no)


# ----- folders ---------------------------------------------------------------------------
class _FolderClient:
    ext = "csv"

    def __init__(self, endpoint: Endpoint, wait_s: float = 0.6, poll_s: float = 0.02) -> None:
        if endpoint.root is None:
            raise ValueError("this client needs a folder endpoint")
        self.ep = endpoint
        self.root = Path(endpoint.root)
        self.wait_s = wait_s
        self.poll_s = poll_s

    # per-format hooks
    def _render(self, po: PurchaseOrder) -> str:  # pragma: no cover - overridden
        raise NotImplementedError

    def _result_from_reply(self, text: str, po: PurchaseOrder) -> OrderResult:  # pragma: no cover
        raise NotImplementedError

    def _tracking_from(self, text: str) -> Tracking:  # pragma: no cover
        raise NotImplementedError

    def _read_price_list(self) -> Dict[str, Tuple[int, Decimal]]:
        import csv

        path = self.root / "catalog" / "price-list.csv"
        out: Dict[str, Tuple[int, Decimal]] = {}
        if path.exists():
            with path.open() as fh:
                for row in csv.DictReader(fh):
                    out[row["sku"]] = (int(row["qty_available"]), Decimal(row["unit_cost"]))
        return out

    def _reply_path(self, po: str) -> Path:
        return self.root / "replies" / f"{po}.{self.ext}"

    def place_order(self, po: PurchaseOrder) -> OrderResult:
        existing = self._reply_path(po.po)
        if existing.exists():
            r = self._result_from_reply(existing.read_text(), po)
            if r.status.claims_order:
                r.status = Status.ALREADY_PLACED
                r.message = "PO already has a reply on file; not sent again"
            return r
        sheet = self._read_price_list().get(po.sku)
        if sheet is None:
            return OrderResult(Status.REJECTED, message="SKU is not on the price list")
        qty_available, cost = sheet
        if qty_available < 1:
            return OrderResult(Status.OUT_OF_STOCK, message="price list shows no stock")
        if po.max_unit_cost is not None and cost > po.max_unit_cost:
            return OrderResult(Status.PRICE_CHANGED, unit_cost=cost, message=f"cost {cost} is over {po.max_unit_cost}")
        inbox = self.root / "inbox"
        tmp = inbox / f".{po.po}.tmp"
        tmp.write_text(self._render(po))
        os.replace(tmp, inbox / f"{po.po}.{self.ext}")  # appears all at once
        deadline = time.monotonic() + self.wait_s
        while time.monotonic() < deadline:
            if existing.exists():
                return self._result_from_reply(existing.read_text(), po)
            time.sleep(self.poll_s)
        return OrderResult(
            Status.UNCERTAIN,
            message=f"no reply to PO {po.po} after {self.wait_s:.1f}s; it may be placed. Check by hand, do not resend.",
        )

    def fetch_tracking(self, po: str) -> Optional[Tracking]:
        path = self.root / "replies" / f"{po}.shipment.{self.ext}"
        return self._tracking_from(path.read_text()) if path.exists() else None


class CsvDropClient(_FolderClient):
    ext = "csv"

    def _render(self, po: PurchaseOrder) -> str:
        return files.render_csv_request(self.ep.account, po.po, po.sku, po.qty, po.ship_to_type)

    def _result_from_reply(self, text: str, po: PurchaseOrder) -> OrderResult:
        row = files.parse_csv_reply(text)
        if row.get("status") == "ok":
            confirmed = int(row["qty_confirmed"])
            status = Status.PARTIAL if confirmed < int(row["qty_requested"]) else Status.PLACED
            return OrderResult(status, row["order_no"], confirmed, Decimal(row["unit_cost"]))
        code = row.get("code", "")
        status = {
            "E01": Status.AUTH_FAILED,
            "E04": Status.OUT_OF_STOCK,
            "E09": Status.ALREADY_PLACED,
        }.get(code, Status.REJECTED)
        return OrderResult(status, row.get("order_no") or None, message=f"{code} {row.get('reason', '')}".strip())

    def _tracking_from(self, text: str) -> Tracking:
        row = files.parse_csv_reply(text)
        return Tracking(row["carrier"], row["tracking_number"], row.get("order_no", ""))


class PoSheetClient(_FolderClient):
    ext = "txt"

    def _render(self, po: PurchaseOrder) -> str:
        return files.render_po_sheet(self.ep.account, po.po, po.sku, po.qty, po.ship_to_type)

    def _result_from_reply(self, text: str, po: PurchaseOrder) -> OrderResult:
        kv = files.parse_po_sheet_reply(text)
        word = kv.get("status", "").upper()
        order_no = kv.get("order number") or None
        if word in ("CONFIRMED", "PARTIAL"):
            confirmed = int(kv.get("quantity confirmed", "0"))
            status = Status.PARTIAL if confirmed < po.qty else Status.PLACED
            return OrderResult(status, order_no, confirmed, Decimal(kv["unit cost"]))
        if word == "BACKORDERED":
            return OrderResult(Status.OUT_OF_STOCK, message=kv.get("note", ""))
        if word == "ALREADY ON FILE":
            return OrderResult(Status.ALREADY_PLACED, order_no, message=kv.get("note", ""))
        note = kv.get("note", "")
        if "account" in note:
            return OrderResult(Status.AUTH_FAILED, message=note)
        return OrderResult(Status.REJECTED, message=note)

    def _tracking_from(self, text: str) -> Tracking:
        kv = files.parse_po_sheet_reply(text)
        return Tracking(kv.get("carrier", ""), kv.get("tracking", ""), kv.get("order number", ""))


def reference_client(endpoint: Endpoint) -> Any:
    """The default client factory used by ``distributor-order-sim run``."""
    if endpoint.protocol == "rest":
        return RestClient(endpoint)
    if endpoint.protocol == "csv_drop":
        return CsvDropClient(endpoint)
    if endpoint.protocol == "po_sheet":
        return PoSheetClient(endpoint)
    raise NotImplementedError(endpoint.protocol)
