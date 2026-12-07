import json
import socket
import sys
from pathlib import Path

import pytest

from distributor_order_sim import OrderResult, Status
from distributor_order_sim.clients import reference_client
from distributor_order_sim.harness import CASE_NAMES, EXPECT, load_factory, run_matrix

ROOT = Path(__file__).resolve().parent.parent


def by_id(report):
    return {c.id: c for c in report.cases}


def test_reference_clients_pass_every_case():
    report = run_matrix()
    assert len(report.cases) == 4 * len(CASE_NAMES)
    assert report.ok, report.to_markdown()
    assert report.passed == len(report.cases) and report.skipped == 0


def test_every_case_name_has_an_expectation():
    assert set(CASE_NAMES) == set(EXPECT)


def test_filters():
    r = run_matrix(protocols=["rest"], scenarios=["success", "partial"])
    assert {c.protocol for c in r.cases} == {"rest"} and len(r.cases) == 4
    r = run_matrix(wholesalers=["mock-trade-partners"], scenarios=["success"])
    assert [c.id for c in r.cases] == ["mock-trade-partners/success"]
    with pytest.raises(ValueError, match="unknown case"):
        run_matrix(scenarios=["nope"])


class Careless:
    """Retries on any failure and trusts its own request."""

    def __init__(self, ep):
        self.ref = reference_client(ep)
        self.ep = ep

    def place_order(self, po):
        r = self.ref.place_order(po)
        return OrderResult(Status.PLACED, r.order_no, po.qty)


def test_a_liar_is_caught():
    r = run_matrix(lambda ep: Careless(ep), "careless", protocols=["rest"], wholesalers=["example-wholesale"])
    bad = by_id(r)
    assert not r.ok
    assert bad["example-wholesale/success"].passed
    assert not bad["example-wholesale/partial"].passed
    assert not bad["example-wholesale/out_of_stock"].passed


class DoubleOrderer:
    """Posts straight to the API, twice, so a re-sent PO adds to the order."""

    def __init__(self, ep):
        self.ref = reference_client(ep)

    def place_order(self, po):
        self.ref.login()
        body = {"po": po.po, "sku": po.sku, "qty": po.qty, "ship_to_type": po.ship_to_type}
        for _ in range(2):
            try:
                self.ref._call("POST", "/v1/orders", body)
            except OSError:
                pass
        return OrderResult(Status.UNCERTAIN)


def test_double_ordering_is_caught_where_the_wholesaler_adds_to_the_order():
    r = run_matrix(
        lambda ep: DoubleOrderer(ep), "double", protocols=["rest"], wholesalers=["sample-supply"], scenarios=["success"]
    )
    case = r.cases[0]
    assert case.outcome == "fail"
    assert any("ordered twice" in c.detail for c in case.checks if not c.ok)


def test_an_exception_in_the_client_is_a_failure_not_a_crash():
    class Boom:
        def place_order(self, po):
            raise RuntimeError("kaboom")

    r = run_matrix(
        lambda ep: Boom(), "boom", protocols=["rest"], wholesalers=["example-wholesale"], scenarios=["success"]
    )
    case = r.cases[0]
    assert case.outcome == "fail"
    assert "RuntimeError: kaboom" in case.checks[0].detail


def test_returning_the_wrong_type_is_a_failure():
    class Wrong:
        def place_order(self, po):
            return "placed"

    r = run_matrix(
        lambda ep: Wrong(), "wrong", protocols=["rest"], wholesalers=["example-wholesale"], scenarios=["success"]
    )
    assert r.cases[0].outcome == "fail"


def test_unsupported_protocols_are_skipped():
    def only_rest(ep):
        if ep.protocol != "rest":
            raise NotImplementedError
        return reference_client(ep)

    r = run_matrix(only_rest, "rest only")
    assert r.skipped == 2 * len(CASE_NAMES) and r.ok


def test_reaching_the_internet_fails_the_case_and_nothing_leaves():
    class Leaky:
        def __init__(self, ep):
            self.ref = reference_client(ep)

        def place_order(self, po):
            try:
                socket.create_connection(("203.0.113.5", 443), timeout=1)
            except OSError:
                pass
            return self.ref.place_order(po)

    r = run_matrix(
        lambda ep: Leaky(ep), "leaky", protocols=["rest"], wholesalers=["example-wholesale"], scenarios=["success"]
    )
    case = r.cases[0]
    assert case.outcome == "fail"
    assert any(c.what.startswith("never reached outside") and not c.ok for c in case.checks)


def test_wrong_unit_cost_and_order_number_are_caught():
    class Sloppy:
        def __init__(self, ep):
            self.ref = reference_client(ep)

        def place_order(self, po):
            r = self.ref.place_order(po)
            r.order_no = "MADE-UP-1"
            return r

    r = run_matrix(
        lambda ep: Sloppy(ep), "sloppy", protocols=["rest"], wholesalers=["example-wholesale"], scenarios=["success"]
    )
    assert any("real order number" in c.what and not c.ok for c in r.cases[0].checks)


def test_tracking_is_checked_when_the_client_offers_it():
    class NoTracking:
        def __init__(self, ep):
            self.ref = reference_client(ep)

        def place_order(self, po):
            return self.ref.place_order(po)

        def fetch_tracking(self, po):
            return None

    r = run_matrix(
        lambda ep: NoTracking(ep), "t", protocols=["rest"], wholesalers=["example-wholesale"], scenarios=["success"]
    )
    assert any("tracking" in c.what and not c.ok for c in r.cases[0].checks)


def test_report_formats():
    r = run_matrix(protocols=["rest"], wholesalers=["example-wholesale"], scenarios=["success", "partial"])
    data = json.loads(r.to_json())
    assert data["passed"] == 2 and data["cases"][0]["id"] == "example-wholesale/success"
    md = r.to_markdown()
    assert md.startswith("# Order-sim results") and "| example-wholesale/partial | rest | PASS |" in md


def test_load_factory_from_a_file_and_from_a_module(monkeypatch):
    f = load_factory(str(ROOT / "examples" / "naive_client.py") + ":make_client")
    assert callable(f)
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    assert callable(load_factory("naive_client:make_client"))
    with pytest.raises(ValueError, match="module:function"):
        load_factory("naive_client")
    with pytest.raises(FileNotFoundError):
        load_factory("nope.py:x")
    sys.modules.pop("naive_client", None)


def test_the_naive_example_really_does_fail():
    f = load_factory(str(ROOT / "examples" / "naive_client.py") + ":make_client")
    r = run_matrix(f, "naive", protocols=["rest"])
    ids = by_id(r)
    assert not r.ok
    assert ids["example-wholesale/success"].passed
    assert ids["example-wholesale/auth_failure"].passed
    assert any("ordered twice" in c.detail for c in ids["sample-supply/timeout"].checks if not c.ok)
    assert not ids["example-wholesale/price_changed"].passed
