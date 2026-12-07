import socket

import pytest

from distributor_order_sim.guard import NetworkBlocked, NetworkGuard


def test_non_loopback_connect_is_blocked_and_logged():
    s = socket.socket()
    try:
        with NetworkGuard() as g, pytest.raises(NetworkBlocked):
            s.connect(("203.0.113.9", 80))  # TEST-NET-3, never routable
    finally:
        s.close()
    assert g.violations == ["connect ('203.0.113.9', 80)"]


def test_dns_lookup_of_a_real_name_is_blocked():
    with NetworkGuard() as g, pytest.raises(NetworkBlocked):
        socket.getaddrinfo("example.com", 443)
    assert g.violations == ["dns lookup 'example.com'"]


def test_loopback_still_works():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    with NetworkGuard() as g:
        c = socket.create_connection(srv.getsockname(), timeout=2)
        c.close()
    srv.close()
    assert g.violations == []


def test_guard_restores_the_sockets_on_exit():
    before = (socket.socket.connect, socket.getaddrinfo)
    with NetworkGuard():
        assert socket.socket.connect is not before[0]
    assert (socket.socket.connect, socket.getaddrinfo) == before
