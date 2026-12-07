import socket

import pytest

from distributor_order_sim import PROFILES, Wholesaler
from distributor_order_sim.rest import start_rest


def test_login_item_order_shipment_flow(http, wholesaler):
    http.login()
    status, item = http.call("GET", "/v1/items/SIM-MAG-15")
    assert status == 200 and item["unit_cost"] == "11.25" and item["qty_available"] == 12
    status, order = http.call("POST", "/v1/orders", {"po": "PO-1", "sku": "SIM-MAG-15", "qty": 3})
    assert status == 201 and order["qty_confirmed"] == 3
    status, found = http.call("GET", "/v1/orders?po=PO-1")
    assert found["orders"][0]["order_no"] == order["order_no"]
    assert http.call("GET", f"/v1/orders/{order['order_no']}/shipment")[0] == 404
    assert http.call("POST", "/_sim/ship", {"po": "PO-1"})[0] == 200
    status, ship = http.call("GET", f"/v1/orders/{order['order_no']}/shipment")
    assert status == 200 and ship["tracking_number"].startswith("SIMTRK")


def test_orders_need_a_token(http):
    assert http.call("GET", "/v1/items/SIM-MAG-15")[0] == 401
    assert http.call("POST", "/v1/orders", {"po": "P", "sku": "SIM-MAG-15", "qty": 1})[0] == 401


def test_bad_login(http):
    assert http.call("POST", "/v1/login", {"account": "DEMO-0001", "api_key": "real-looking-key"})[0] == 401
    assert http.call("POST", "/v1/login", {"account": "NOPE", "api_key": "demo-abc"})[0] == 401


def test_header_overrides_scenario_for_one_request(http):
    http.login()
    status, _ = http.call(
        "POST", "/v1/orders", {"po": "A", "sku": "SIM-MAG-15", "qty": 3}, {"X-Sim-Scenario": "out_of_stock"}
    )
    assert status == 422
    status, body = http.call(
        "POST", "/v1/orders", {"po": "B", "sku": "SIM-MAG-15", "qty": 3}, {"X-Sim-Scenario": "partial"}
    )
    assert status == 201 and body["qty_confirmed"] == 2 and body["status"] == "partial"
    status, body = http.call("POST", "/v1/orders", {"po": "C", "sku": "SIM-MAG-15", "qty": 3})
    assert status == 201 and body["qty_confirmed"] == 3


def test_duplicate_is_409_with_the_existing_order(http):
    http.login()
    first = http.call("POST", "/v1/orders", {"po": "P", "sku": "SIM-MAG-15", "qty": 1})[1]
    status, body = http.call("POST", "/v1/orders", {"po": "P", "sku": "SIM-MAG-15", "qty": 1})
    assert status == 409 and body["order_no"] == first["order_no"]


def test_restricted_item_is_422(http):
    http.login()
    status, body = http.call(
        "POST", "/v1/orders", {"po": "P", "sku": "SIM-RIFLE-22", "qty": 1, "ship_to_type": "customer"}
    )
    assert status == 422 and body["error"] == "ship_to_not_allowed"


def test_unknown_routes_and_skus(http):
    http.login()
    assert http.call("GET", "/v1/items/NOPE")[0] == 404
    assert http.call("GET", "/nothing")[0] == 404
    assert http.call("POST", "/v1/nothing", {})[0] == 404
    assert http.call("POST", "/_sim/ship", {"po": "none"})[0] == 404


def test_lost_reply_hangs_up_but_the_order_is_on_file():
    w = Wholesaler(PROFILES["example-wholesale"], "timeout")
    srv = start_rest(w)
    try:
        import json
        import urllib.error
        import urllib.request

        def post(path, body, token=None):
            req = urllib.request.Request(srv.base_url + path, data=json.dumps(body).encode(), method="POST")
            if token:
                req.add_header("Authorization", "Bearer " + token)
            return urllib.request.urlopen(req, timeout=2)  # noqa: S310

        # the timeout scenario still lets you log in
        token = json.loads(post("/v1/login", {"account": "DEMO-0001", "api_key": "demo-x"}).read())["token"]
        with pytest.raises((urllib.error.URLError, ConnectionError, OSError)):
            post("/v1/orders", {"po": "P", "sku": "SIM-MAG-15", "qty": 3}, token)
        assert w.qty_on_book("P") == 3
    finally:
        srv.stop()


def test_server_listens_on_loopback_only(server):
    assert server.server_address[0] == "127.0.0.1"
    assert server.base_url.startswith("http://127.0.0.1:")


def test_bad_json_is_400(server):
    import urllib.error
    import urllib.request

    req = urllib.request.Request(server.base_url + "/v1/login", data=b"{nope", method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=2)  # noqa: S310
    assert e.value.code == 400


def test_port_is_free_after_stop():
    srv = start_rest(Wholesaler(PROFILES["example-wholesale"]))
    port = srv.server_address[1]
    srv.stop()
    s = socket.socket()
    s.bind(("127.0.0.1", port))
    s.close()
