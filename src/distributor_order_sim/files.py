"""File-based wholesalers: a CSV drop folder and an emailed PO sheet (both are just folders here).

Layout under the wholesaler's folder::

    catalog/price-list.csv     the daily price and stock feed (sku, description, qty_available, unit_cost)
    inbox/<po>.csv|.txt        what your code sends
    replies/<po>.csv|.txt      the wholesaler's answer (never written when a reply is "lost")
    replies/<po>.shipment.*    the ship confirmation, after ``Wholesaler.ship``

A background thread plays the wholesaler: it polls ``inbox/`` and writes ``replies/``. No email is
sent and no FTP server is started; "email" and "FTP" are folders, so nothing can leave the box.
"""

from __future__ import annotations

import csv
import io
import threading
import time
from pathlib import Path
from typing import Dict, Optional

from . import core
from .core import Order, Wholesaler

CSV_REQUEST_FIELDS = ["account", "po", "sku", "qty", "ship_to_type"]
CSV_REPLY_FIELDS = ["status", "po", "sku", "qty_requested", "qty_confirmed", "unit_cost", "order_no", "code", "reason"]
CSV_SHIP_FIELDS = ["po", "order_no", "carrier", "tracking_number"]

# error codes for the CSV style
CODES = {
    core.AUTH_FAILED: "E01",
    core.UNKNOWN_SKU: "E02",
    core.BAD_REQUEST: "E03",
    core.OUT_OF_STOCK: "E04",
    core.DUPLICATE: "E09",
    core.NOT_ALLOWED: "E12",
}


# ----- CSV style -------------------------------------------------------------------------
def render_csv_request(account: str, po: str, sku: str, qty: int, ship_to_type: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_REQUEST_FIELDS)
    w.writerow([account, po, sku, qty, ship_to_type])
    return buf.getvalue()


def parse_csv_request(text: str) -> Dict[str, str]:
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise ValueError("no order line")
    return {k: (v or "").strip() for k, v in rows[0].items() if k}


def _csv_reply(reply: core.Reply, po: str, sku: str, qty: int) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_REPLY_FIELDS)
    o = reply.order
    if reply.ok and o is not None:
        w.writerow(["ok", po, sku, o.qty_requested, o.qty_confirmed, o.unit_cost, o.order_no, "", ""])
    else:
        w.writerow(["error", po, sku, qty, 0, "", o.order_no if o else "", CODES.get(reply.kind, "E99"), reply.message])
    return buf.getvalue()


def parse_csv_reply(text: str) -> Dict[str, str]:
    rows = list(csv.DictReader(io.StringIO(text)))
    return {k: (v or "") for k, v in rows[0].items()} if rows else {}


# ----- PO sheet style --------------------------------------------------------------------
def render_po_sheet(account: str, po: str, sku: str, qty: int, ship_to_type: str) -> str:
    return f"PURCHASE ORDER\nAccount: {account}\nPO Number: {po}\nShip To Type: {ship_to_type}\nLine 1: {sku} x {qty}\n"


def _kv(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            out[k.strip().lower()] = v.strip()
    return out


def parse_po_sheet(text: str) -> Dict[str, str]:
    kv = _kv(text)
    line = kv.get("line 1", "")
    sku, _, qty = line.partition(" x ")
    return {
        "account": kv.get("account", ""),
        "po": kv.get("po number", ""),
        "sku": sku.strip(),
        "qty": qty.strip(),
        "ship_to_type": kv.get("ship to type", "store"),
    }


_SHEET_STATUS = {
    core.ACCEPTED: "CONFIRMED",
    core.PARTIAL: "PARTIAL",
    core.OUT_OF_STOCK: "BACKORDERED",
    core.DUPLICATE: "ALREADY ON FILE",
}


def _sheet_reply(reply: core.Reply, po: str, sku: str, qty: int) -> str:
    status = _SHEET_STATUS.get(reply.kind, "REJECTED")
    o = reply.order
    lines = [f"RE: PO {po}", f"Status: {status}"]
    if o is not None:
        lines += [f"Order Number: {o.order_no}", f"Quantity Confirmed: {o.qty_confirmed if reply.ok else 0}"]
        if reply.ok:
            lines.append(f"Unit Cost: {o.unit_cost}")
    else:
        lines.append("Quantity Confirmed: 0")
    if not reply.ok:
        lines.append(f"Note: {reply.message}")
    return "\n".join(lines) + "\n"


def parse_po_sheet_reply(text: str) -> Dict[str, str]:
    return _kv(text)


# ----- the watcher -----------------------------------------------------------------------
class FileDropServer:
    """Plays a file-based wholesaler. Use ``start()`` / ``stop()`` or as a context manager."""

    def __init__(self, wholesaler: Wholesaler, root: Path, poll_s: float = 0.02) -> None:
        if wholesaler.profile.protocol not in ("csv_drop", "po_sheet"):
            raise ValueError("FileDropServer needs a csv_drop or po_sheet wholesaler")
        self.wholesaler = wholesaler
        self.root = Path(root)
        self.poll_s = poll_s
        self.ext = "csv" if wholesaler.profile.protocol == "csv_drop" else "txt"
        for sub in ("catalog", "inbox", "replies"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        self._seen: set = set()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.write_price_list()

    # folders
    @property
    def inbox(self) -> Path:
        return self.root / "inbox"

    @property
    def replies(self) -> Path:
        return self.root / "replies"

    @property
    def price_list(self) -> Path:
        return self.root / "catalog" / "price-list.csv"

    def write_price_list(self) -> None:
        """(Re)publish the price feed. It reflects the scenario at the moment it is written."""
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["sku", "description", "qty_available", "unit_cost"])
        for sku in self.wholesaler.catalog:
            q = self.wholesaler.quote(sku)
            if q:
                w.writerow([q.sku, q.description, q.qty_available, q.unit_cost])
        self.price_list.write_text(buf.getvalue())

    # work
    def process_once(self) -> int:
        n = 0
        for ctl in sorted(self.inbox.glob("*.ship")):  # simulator control: "ship this PO now"
            if ctl.name not in self._seen:
                self._seen.add(ctl.name)
                self.ship(ctl.stem)
                n += 1
        for path in sorted(self.inbox.glob(f"*.{self.ext}")):
            if path.name in self._seen:
                continue
            text = path.read_text()
            if not text.endswith("\n"):  # still being written
                continue
            self._seen.add(path.name)
            self._handle(text)
            n += 1
        return n

    def _handle(self, text: str) -> None:
        try:
            req = parse_csv_request(text) if self.ext == "csv" else parse_po_sheet(text)
            qty = int(req["qty"])
        except (ValueError, KeyError):
            return  # a real wholesaler would bounce it; here it just never answers
        po, sku = req["po"], req["sku"]
        reply = self.wholesaler.place(po, sku, qty, req.get("ship_to_type", "store") or "store", req.get("account", ""))
        if reply.kind == core.LOST:
            return
        body = _csv_reply(reply, po, sku, qty) if self.ext == "csv" else _sheet_reply(reply, po, sku, qty)
        (self.replies / f"{po}.{self.ext}").write_text(body)

    def ship(self, po: str) -> Optional[Order]:
        """Ship the PO's order and write the ship confirmation file."""
        order = self.wholesaler.ship(po)
        if order is None:
            return None
        if self.ext == "csv":
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\n")
            w.writerow(CSV_SHIP_FIELDS)
            w.writerow([po, order.order_no, order.carrier, order.tracking_number])
            text = buf.getvalue()
        else:
            text = (
                f"RE: PO {po}\nStatus: SHIPPED\nOrder Number: {order.order_no}\n"
                f"Carrier: {order.carrier}\nTracking: {order.tracking_number}\n"
            )
        (self.replies / f"{po}.shipment.{self.ext}").write_text(text)
        return order

    # lifecycle
    def _run(self) -> None:
        while not self._stop.is_set():
            self.process_once()
            time.sleep(self.poll_s)

    def start(self) -> FileDropServer:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def __enter__(self) -> FileDropServer:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()
