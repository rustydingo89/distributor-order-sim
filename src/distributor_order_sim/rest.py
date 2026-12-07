"""A fictional wholesaler's JSON web API, served on localhost with the standard library only.

Endpoints (all under ``/v1``; the body and the replies are JSON):

    POST /v1/login                    {"account": "...", "api_key": "demo-..."}  -> {"token": "..."}
    GET  /v1/items/<sku>              -> {"sku", "description", "qty_available", "unit_cost"}
    GET  /v1/orders?po=<po>           -> {"orders": [...]}
    POST /v1/orders                   {"po", "sku", "qty", "ship_to_type"}  -> 201 / 409 / 422 / 401
    GET  /v1/orders/<order_no>/shipment -> {"carrier", "tracking_number"}  (404 until shipped)

Simulator controls (never part of a real API):

    POST /_sim/ship                   {"po": "..."}   mark that PO's order shipped
    GET  /_sim/book                   everything on the order book
    header  X-Sim-Scenario: <name>    use this scenario for one request
"""

from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from . import core
from .core import SCENARIOS, Order, Wholesaler


def order_json(o: Order) -> Dict[str, Any]:
    return {
        "order_no": o.order_no,
        "po": o.po,
        "sku": o.sku,
        "qty_requested": o.qty_requested,
        "qty_confirmed": o.qty_confirmed,
        "unit_cost": str(o.unit_cost),
        "status": "partial" if o.qty_confirmed < o.qty_requested else "accepted",
        "shipped": o.shipped,
    }


class _Handler(BaseHTTPRequestHandler):
    server: SimHTTPServer  # type: ignore[assignment]
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        if self.server.verbose:
            super().log_message(format, *args)

    # ----- plumbing ---------------------------------------------------------------
    def _send(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> Optional[Dict[str, Any]]:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def _scenario(self) -> str:
        wanted = self.headers.get("X-Sim-Scenario")
        if wanted and wanted in SCENARIOS:
            return wanted
        return self.server.wholesaler.scenario

    def _authed(self, scenario: str) -> bool:
        if scenario == "auth_failure":
            return False
        header = self.headers.get("Authorization", "")
        return header.startswith("Bearer ") and header[7:] in self.server.tokens

    def _drop_connection(self) -> None:
        """Simulate a lost reply: say nothing and hang up."""
        self.close_connection = True
        try:
            self.connection.shutdown(2)
        except OSError:
            pass

    # ----- routes -----------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - stdlib name
        url = urlparse(self.path)
        parts = [p for p in url.path.split("/") if p]
        w = self.server.wholesaler
        scenario = self._scenario()
        if parts == ["_sim", "book"]:
            self._send(200, {"orders": [order_json(o) for o in w.book.values()], "calls": w.calls})
            return
        if parts[:1] != ["v1"]:
            self._send(404, {"error": "not_found"})
            return
        if not self._authed(scenario):
            self._send(401, {"error": "unauthorized"})
            return
        if len(parts) == 3 and parts[1] == "items":
            q = w.quote(parts[2], scenario)
            if q is None:
                self._send(404, {"error": "unknown_sku"})
            else:
                self._send(
                    200,
                    {
                        "sku": q.sku,
                        "description": q.description,
                        "qty_available": q.qty_available,
                        "unit_cost": str(q.unit_cost),
                        "currency": "USD",
                    },
                )
            return
        if parts == ["v1", "orders"]:
            po = parse_qs(url.query).get("po", [""])[0]
            self._send(200, {"orders": [order_json(o) for o in w.orders_for_po(po)]})
            return
        if len(parts) == 4 and parts[1] == "orders" and parts[3] == "shipment":
            for o in list(w.book.values()):
                if o.order_no == parts[2] and o.shipped:
                    self._send(
                        200, {"order_no": o.order_no, "carrier": o.carrier, "tracking_number": o.tracking_number}
                    )
                    return
            self._send(404, {"error": "not_shipped"})
            return
        self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802 - stdlib name
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        w = self.server.wholesaler
        scenario = self._scenario()
        data = self._body()
        if data is None:
            self._send(400, {"error": "bad_json"})
            return
        if parts == ["_sim", "ship"]:
            order = w.ship(str(data.get("po", "")))
            self._send(200 if order else 404, order_json(order) if order else {"error": "no_such_po"})
            return
        if parts == ["v1", "login"]:
            ok = (
                scenario != "auth_failure"
                and w.valid_account(str(data.get("account", "")))
                and w.valid_key(str(data.get("api_key", "")))
            )
            if not ok:
                self._send(401, {"error": "login_failed"})
                return
            token = "tok-" + secrets.token_hex(8)
            self.server.tokens.add(token)
            self._send(200, {"token": token})
            return
        if parts == ["v1", "orders"]:
            if not self._authed(scenario):
                self._send(401, {"error": "unauthorized"})
                return
            try:
                qty = int(data.get("qty", 0))
            except (TypeError, ValueError):
                qty = 0
            reply = w.place(
                str(data.get("po", "")),
                str(data.get("sku", "")),
                qty,
                str(data.get("ship_to_type", "store")),
                scenario=scenario,
            )
            self._reply(reply)
            return
        self._send(404, {"error": "not_found"})

    def _reply(self, reply: core.Reply) -> None:
        if reply.kind == core.LOST:
            self._drop_connection()
        elif reply.ok and reply.order is not None:
            self._send(201, order_json(reply.order))
        elif reply.kind == core.DUPLICATE and reply.order is not None:
            self._send(409, {"error": "duplicate_po", "order_no": reply.order.order_no, "message": reply.message})
        elif reply.kind == core.OUT_OF_STOCK:
            self._send(422, {"error": "out_of_stock", "message": reply.message})
        elif reply.kind == core.AUTH_FAILED:
            self._send(401, {"error": "unauthorized", "message": reply.message})
        elif reply.kind == core.UNKNOWN_SKU:
            self._send(404, {"error": "unknown_sku", "message": reply.message})
        else:
            self._send(422, {"error": reply.kind, "message": reply.message})


class SimHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr: Tuple[str, int], wholesaler: Wholesaler, verbose: bool = False) -> None:
        super().__init__(addr, _Handler)
        self.wholesaler = wholesaler
        self.tokens: set = set()
        self.verbose = verbose
        self._thread: Optional[threading.Thread] = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def start(self) -> SimHTTPServer:
        self._thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self.shutdown()
        self.server_close()
        if self._thread:
            self._thread.join(timeout=5)


def start_rest(wholesaler: Wholesaler, port: int = 0, verbose: bool = False) -> SimHTTPServer:
    """Serve ``wholesaler`` on 127.0.0.1 (port 0 picks a free one). Loopback only, on purpose."""
    return SimHTTPServer(("127.0.0.1", port), wholesaler, verbose).start()
