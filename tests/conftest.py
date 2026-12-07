from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from distributor_order_sim import PROFILES, Wholesaler
from distributor_order_sim.rest import start_rest


@pytest.fixture
def wholesaler():
    return Wholesaler(PROFILES["example-wholesale"])


@pytest.fixture
def server(wholesaler):
    srv = start_rest(wholesaler)
    yield srv
    srv.stop()


class Http:
    """Tiny JSON helper for the tests."""

    def __init__(self, base):
        self.base = base
        self.token = None

    def call(self, method, path, body=None, headers=None):
        req = urllib.request.Request(
            self.base + path, data=json.dumps(body).encode() if body is not None else None, method=method
        )
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=2) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def login(self):
        status, body = self.call("POST", "/v1/login", {"account": "DEMO-0001", "api_key": "demo-abc"})
        assert status == 200
        self.token = body["token"]


@pytest.fixture
def http(server):
    return Http(server.base_url)
