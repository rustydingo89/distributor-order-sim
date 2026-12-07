"""A network guard: while it is active, any connection that is not to this machine is blocked and logged.

It is a safety net for *your* code under test. If your ordering code ever tries to reach a real
host while it is being tested, the test fails and nothing leaves the box.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any, List, Optional


class NetworkBlocked(OSError):
    """Raised instead of connecting to a non-loopback address."""


def _is_loopback(address: Any) -> bool:
    if isinstance(address, (str, bytes)):  # a unix socket path
        return True
    try:
        host = address[0]
    except (TypeError, IndexError):
        return False
    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class NetworkGuard:
    """Context manager. ``violations`` lists every blocked attempt."""

    def __init__(self) -> None:
        self.violations: List[str] = []
        self._orig_connect: Optional[Any] = None
        self._orig_connect_ex: Optional[Any] = None
        self._orig_getaddrinfo: Optional[Any] = None

    def __enter__(self) -> NetworkGuard:
        guard = self
        self._orig_connect = socket.socket.connect
        self._orig_connect_ex = socket.socket.connect_ex
        self._orig_getaddrinfo = socket.getaddrinfo
        orig_connect, orig_connect_ex, orig_gai = self._orig_connect, self._orig_connect_ex, self._orig_getaddrinfo

        def connect(sock: socket.socket, address: Any) -> Any:
            if not _is_loopback(address):
                guard.violations.append(f"connect {address!r}")
                raise NetworkBlocked(f"blocked connection to {address!r}")
            return orig_connect(sock, address)

        def connect_ex(sock: socket.socket, address: Any) -> Any:
            if not _is_loopback(address):
                guard.violations.append(f"connect {address!r}")
                raise NetworkBlocked(f"blocked connection to {address!r}")
            return orig_connect_ex(sock, address)

        def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(host, bytes):
                host = host.decode(errors="replace")
            if host not in (None, "", "localhost", "127.0.0.1", "::1"):
                try:
                    is_ip = ipaddress.ip_address(host).is_loopback
                except ValueError:
                    is_ip = False
                if not is_ip:
                    guard.violations.append(f"dns lookup {host!r}")
                    raise NetworkBlocked(f"blocked DNS lookup for {host!r}")
            return orig_gai(host, *args, **kwargs)

        socket.socket.connect = connect  # type: ignore[assignment]
        socket.socket.connect_ex = connect_ex  # type: ignore[assignment]
        socket.getaddrinfo = getaddrinfo  # type: ignore[assignment]
        return self

    def __exit__(self, *exc: object) -> None:
        socket.socket.connect = self._orig_connect  # type: ignore[method-assign]
        socket.socket.connect_ex = self._orig_connect_ex  # type: ignore[method-assign]
        socket.getaddrinfo = self._orig_getaddrinfo  # type: ignore[assignment]
