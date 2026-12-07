# Changelog

## 0.1.0 - 2026-12-06

First release.

- Four fictional wholesalers (Example Wholesale, Sample Supply Co, Demo Distributing, Mock Trade
  Partners) in three ordering styles: a JSON web API on `127.0.0.1`, a CSV file drop and an emailed
  PO sheet (both are folders; no FTP or SMTP server is started).
- Seven scenarios: `success`, `out_of_stock`, `partial`, `price_changed`, `auth_failure`,
  `timeout` (placed, reply lost) and `duplicate` (an earlier attempt got through). Plus a ship-to
  rule: FFL-only SKUs are refused for ship-to type `customer`.
- Sample Supply Co quietly adds a re-sent PO to the open order, to catch code that retries blindly.
- The harness: `distributor-order-sim run` drives your client through 4 wholesalers x 8 cases and
  checks its answers against the wholesaler's order book. Text, JSON and Markdown reports, exit
  code 1 on failure.
- Network guard that blocks and logs any connection beyond this machine while your code runs.
- Reference clients for all three styles, and `examples/naive_client.py`, a careless client that the
  harness rejects.
- Commands: `demo`, `list`, `serve`, `run`.
- Fake catalog of `SIM-` SKUs. Any API key that starts with `demo-` is accepted; others are refused.
- 79 tests; CI on Python 3.9 to 3.13.
