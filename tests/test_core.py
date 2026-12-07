from decimal import Decimal

import pytest

from distributor_order_sim import PROFILES, SCENARIOS, Wholesaler, core


def make(scenario="success", profile="example-wholesale"):
    return Wholesaler(PROFILES[profile], scenario)


def test_every_scenario_has_a_description():
    assert set(SCENARIOS) == {
        "success",
        "out_of_stock",
        "partial",
        "price_changed",
        "auth_failure",
        "timeout",
        "duplicate",
    }
    assert all(SCENARIOS.values())


def test_unknown_scenario_is_refused():
    with pytest.raises(ValueError, match="unknown scenario"):
        make("meltdown")


def test_success_places_the_full_quantity():
    w = make()
    r = w.place("PO-1", "SIM-MAG-15", 3)
    assert r.kind == core.ACCEPTED
    assert r.order.qty_confirmed == 3
    assert w.qty_on_book("PO-1") == 3
    assert r.order.order_no.startswith("EW-")


def test_quote_scenarios():
    w = make()
    base = w.quote("SIM-MAG-15")
    assert base.unit_cost == Decimal("11.25") and base.qty_available == 12
    assert w.quote("SIM-MAG-15", "out_of_stock").qty_available == 0
    assert w.quote("SIM-MAG-15", "price_changed").unit_cost == Decimal("12.60")
    assert w.quote("NOPE") is None


def test_out_of_stock_places_nothing():
    w = make("out_of_stock")
    assert w.place("PO-1", "SIM-MAG-15", 3).kind == core.OUT_OF_STOCK
    assert w.qty_on_book("PO-1") == 0


def test_partial_confirms_one_fewer():
    w = make("partial")
    r = w.place("PO-1", "SIM-MAG-15", 3)
    assert r.kind == core.PARTIAL
    assert (r.order.qty_requested, r.order.qty_confirmed) == (3, 2)


def test_partial_of_one_unit_is_whole():
    r = make("partial").place("PO-1", "SIM-MAG-15", 1)
    assert r.kind == core.ACCEPTED


def test_price_changed_bills_the_new_price():
    r = make("price_changed").place("PO-1", "SIM-MAG-15", 1)
    assert r.order.unit_cost == Decimal("12.60")


def test_auth_failure_refuses_everything():
    w = make("auth_failure")
    assert w.place("PO-1", "SIM-MAG-15", 1).kind == core.AUTH_FAILED
    assert w.valid_account("DEMO-0001") is False
    assert w.book == {}


def test_wrong_account_is_refused_even_on_success():
    assert make().place("PO-1", "SIM-MAG-15", 1, account="DEMO-9999").kind == core.AUTH_FAILED


def test_timeout_places_the_order_but_signals_a_lost_reply():
    w = make("timeout")
    r = w.place("PO-1", "SIM-MAG-15", 3)
    assert r.kind == core.LOST
    assert w.qty_on_book("PO-1") == 3


def test_a_deduping_wholesaler_refuses_a_resent_po():
    w = make()
    w.place("PO-1", "SIM-MAG-15", 3)
    again = w.place("PO-1", "SIM-MAG-15", 3)
    assert again.kind == core.DUPLICATE
    assert again.order.order_no == w.book["PO-1"].order_no
    assert w.qty_on_book("PO-1") == 3


def test_a_non_deduping_wholesaler_adds_a_resent_po():
    w = make(profile="sample-supply")
    w.place("PO-1", "SIM-MAG-15", 3)
    w.place("PO-1", "SIM-MAG-15", 3)
    assert w.qty_on_book("PO-1") == 6


def test_duplicate_scenario_without_seeding_reports_a_duplicate_on_first_send():
    w = make("duplicate")
    r = w.place("PO-1", "SIM-MAG-15", 3)
    assert r.kind == core.DUPLICATE
    assert w.qty_on_book("PO-1") == 3


def test_prior_attempt_seeds_the_book():
    w = make("duplicate")
    w.prior_attempt("PO-1", "SIM-MAG-15", 3)
    assert w.orders_for_po("PO-1")[0].qty_confirmed == 3
    assert w.place("PO-1", "SIM-MAG-15", 3).kind == core.DUPLICATE
    assert w.qty_on_book("PO-1") == 3


def test_ffl_only_items_do_not_ship_to_a_customer():
    w = make()
    assert w.place("PO-1", "SIM-PISTOL-9", 1, "customer").kind == core.NOT_ALLOWED
    assert w.place("PO-2", "SIM-PISTOL-9", 1, "dealer").kind == core.ACCEPTED
    assert w.place("PO-3", "SIM-MAG-15", 1, "customer").kind == core.ACCEPTED


@pytest.mark.parametrize(
    ("po", "sku", "qty", "kind"),
    [
        ("", "SIM-MAG-15", 1, core.BAD_REQUEST),
        ("P", "SIM-MAG-15", 0, core.BAD_REQUEST),
        ("P", "NOPE", 1, core.UNKNOWN_SKU),
    ],
)
def test_bad_requests(po, sku, qty, kind):
    assert make().place(po, sku, qty).kind == kind


def test_ship_adds_a_fake_tracking_number_once():
    w = make()
    w.place("PO-1", "SIM-MAG-15", 1)
    first = w.ship("PO-1")
    assert first.tracking_number.startswith("SIMTRK")
    assert w.ship("PO-1").tracking_number == first.tracking_number
    assert w.ship("PO-404") is None


def test_tracking_numbers_are_stable_across_runs():
    a, b = make(), make()
    for w in (a, b):
        w.place("PO-1", "SIM-MAG-15", 1)
    assert a.ship("PO-1").tracking_number == b.ship("PO-1").tracking_number


def test_reset_clears_the_book():
    w = make()
    w.place("PO-1", "SIM-MAG-15", 1)
    w.reset()
    assert w.book == {} and w.calls == []


def test_demo_keys():
    assert Wholesaler.valid_key("demo-key")
    assert not Wholesaler.valid_key("demo-")
    assert not Wholesaler.valid_key("sk-live-1234")
