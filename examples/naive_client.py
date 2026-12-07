"""A deliberately careless web-API client, to show what the harness catches.

Run it:   distributor-order-sim run --client examples/naive_client.py:make_client --protocol rest

It does what a first draft of ordering code often does: logs in, posts the order, and if anything
goes wrong it posts again. It never checks the price, never looks a PO up and trusts its own
request over the wholesaler's reply.

Expected: it fails most cases. The costly ones are timeout and duplicate at Sample Supply Co (the
wholesaler that adds a re-sent PO to the open order): it ends up ordering 6 units instead of 3.
It also ignores a price jump, reports "placed" for a short shipment and calls a refused
ship-to "out of stock". Compare it with RestClient in src/distributor_order_sim/clients.py, fix
it case by case, and rerun until it passes.
"""

import json
import urllib.error
import urllib.request

from distributor_order_sim import OrderResult, Status


class NaiveClient:
    def __init__(self, endpoint):
        self.ep = endpoint
        self.token = None

    def _call(self, method, path, body=None):
        req = urllib.request.Request(
            self.ep.base_url + path, data=json.dumps(body).encode() if body is not None else None, method=method
        )
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        try:
            with urllib.request.urlopen(req, timeout=2) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def place_order(self, po):
        status, body = self._call("POST", "/v1/login", {"account": self.ep.account, "api_key": self.ep.api_key})
        if status != 200:
            return OrderResult(Status.AUTH_FAILED)
        self.token = body["token"]
        payload = {"po": po.po, "sku": po.sku, "qty": po.qty, "ship_to_type": po.ship_to_type}
        for _attempt in range(2):  # "retry once if it fails"
            try:
                status, body = self._call("POST", "/v1/orders", payload)
            except (urllib.error.URLError, OSError):
                continue
            if status == 201:
                return OrderResult(Status.PLACED, body["order_no"], po.qty)  # trusts what it asked for
            if status == 422:
                return OrderResult(Status.OUT_OF_STOCK)
            break
        return OrderResult(Status.ERROR)


def make_client(endpoint):
    if endpoint.protocol != "rest":
        raise NotImplementedError("the naive client only knows the web API")
    return NaiveClient(endpoint)
