from decimal import Decimal

import pytest

from distributor_order_sim import PROFILES, Endpoint, PurchaseOrder, Status
from distributor_order_sim.clients import CsvDropClient, PoSheetClient, RestClient, reference_client
from distributor_order_sim.harness import DEMO_KEY, running_endpoint


def po(**kw):
    base = {"po": "PO-1", "sku": "SIM-MAG-15", "qty": 3, "ship_to_type": "store", "max_unit_cost": Decimal("11.48")}
    base.update(kw)
    return PurchaseOrder(**base)


def test_rest_client_places_and_reports_tracking(tmp_path):
    with running_endpoint(PROFILES["example-wholesale"], "success", tmp_path) as (ep, _w, ship):
        c = RestClient(ep)
        r = c.place_order(po())
        assert (r.status, r.qty_confirmed, r.unit_cost) == (Status.PLACED, 3, Decimal("11.25"))
        assert c.fetch_tracking("PO-1") is None  # not shipped yet
        ship("PO-1")
        assert c.fetch_tracking("PO-1").tracking_number.startswith("SIMTRK")


def test_rest_client_does_not_resend_a_po(tmp_path):
    with running_endpoint(PROFILES["sample-supply"], "success", tmp_path) as (ep, w, _):
        c = RestClient(ep)
        c.place_order(po())
        again = c.place_order(po())
        assert again.status is Status.ALREADY_PLACED
        assert w.qty_on_book("PO-1") == 3


def test_rest_client_without_a_price_limit_accepts_any_price(tmp_path):
    with running_endpoint(PROFILES["example-wholesale"], "price_changed", tmp_path) as (ep, _w, _):
        r = RestClient(ep).place_order(po(max_unit_cost=None))
        assert r.status is Status.PLACED and r.unit_cost == Decimal("12.60")


def test_rest_client_unknown_sku(tmp_path):
    with running_endpoint(PROFILES["example-wholesale"], "success", tmp_path) as (ep, _w, _):
        assert RestClient(ep).place_order(po(sku="NOPE")).status is Status.REJECTED


def test_csv_client_waits_then_says_uncertain_on_silence(tmp_path):
    with running_endpoint(PROFILES["demo-distributing"], "timeout", tmp_path) as (ep, w, _):
        r = CsvDropClient(ep, wait_s=0.2).place_order(po())
        assert r.status is Status.UNCERTAIN and "do not resend" in r.message
        assert w.qty_on_book("PO-1") == 3


def test_csv_client_does_not_resend_when_a_reply_exists(tmp_path):
    with running_endpoint(PROFILES["demo-distributing"], "success", tmp_path) as (ep, w, _):
        c = CsvDropClient(ep)
        assert c.place_order(po()).status is Status.PLACED
        assert c.place_order(po()).status is Status.ALREADY_PLACED
        assert w.calls == ["place PO-1 SIM-MAG-15 x3"]


def test_csv_client_sku_not_on_price_list(tmp_path):
    with running_endpoint(PROFILES["demo-distributing"], "success", tmp_path) as (ep, _w, _):
        assert CsvDropClient(ep).place_order(po(sku="NOPE")).status is Status.REJECTED


def test_sheet_client_partial_and_tracking(tmp_path):
    with running_endpoint(PROFILES["mock-trade-partners"], "partial", tmp_path) as (ep, _w, ship):
        c = PoSheetClient(ep)
        r = c.place_order(po())
        assert (r.status, r.qty_confirmed) == (Status.PARTIAL, 2)
        ship("PO-1")
        assert c.fetch_tracking("PO-1").order_no == r.order_no


def test_reference_client_picks_by_protocol(tmp_path):
    kinds = {}
    for pid, p in PROFILES.items():
        with running_endpoint(p, "success", tmp_path / pid) as (ep, _w, _):
            kinds[pid] = type(reference_client(ep)).__name__
    assert kinds == {
        "example-wholesale": "RestClient",
        "sample-supply": "RestClient",
        "demo-distributing": "CsvDropClient",
        "mock-trade-partners": "PoSheetClient",
    }
    with pytest.raises(NotImplementedError):
        reference_client(Endpoint("x", "carrier-pigeon", "A", DEMO_KEY))


def test_folder_clients_need_a_folder():
    with pytest.raises(ValueError, match="folder"):
        CsvDropClient(Endpoint("x", "csv_drop", "A", DEMO_KEY))
