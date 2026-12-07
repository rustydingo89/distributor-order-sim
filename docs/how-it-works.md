# How it works

```
your code  --->  front end (web API | CSV folder | PO-sheet folder)  --->  Wholesaler (catalog + order book)
                                                                                |
test harness  ---------- compares what your code said with ---------------------+
```

`core.Wholesaler` holds a fake catalog and an **order book** (PO number to one order). A scenario
changes how it answers. The three front ends translate between a wire format and `Wholesaler.place`,
so a scenario means the same thing in every protocol.

## Web API (`rest.py`)

Served on `127.0.0.1` only, using `http.server`. JSON in and out, all under `/v1`.

| Call | Notes |
|---|---|
| `POST /v1/login` `{account, api_key}` | `200 {token}`, or `401`. Keys must start with `demo-` |
| `GET /v1/items/<sku>` | `{sku, description, qty_available, unit_cost}` |
| `GET /v1/orders?po=<po>` | `{orders: [...]}`, empty when the PO is unknown |
| `POST /v1/orders` `{po, sku, qty, ship_to_type}` | `201` placed or partial, `409` duplicate PO, `422` refused, `401` |
| `GET /v1/orders/<order_no>/shipment` | `404` until shipped |
| `POST /_sim/ship` `{po}` | simulator control: ship that PO |
| `GET /_sim/book` | simulator control: the order book and the call log |

Header `X-Sim-Scenario: <name>` overrides the scenario for one request. In the `timeout` scenario
the server places the order and then hangs up without a reply.

## CSV folder (`demo-distributing`) and PO-sheet folder (`mock-trade-partners`)

A background thread plays the wholesaler. Both use this layout under one folder:

```
catalog/price-list.csv      sku, description, qty_available, unit_cost   (reflects the scenario)
inbox/<po>.csv | .txt       what your code writes (write a temp file and rename it)
replies/<po>.csv | .txt     the answer; never written in the timeout scenario
replies/<po>.shipment.*     after a shipment; create inbox/<po>.ship to trigger one when serving
```

CSV request columns: `account, po, sku, qty, ship_to_type`. CSV replies carry `status` (`ok` or
`error`) and, for errors, a code: `E01` bad account, `E02` unknown SKU, `E03` bad request, `E04` out
of stock, `E09` duplicate PO, `E12` ship-to not allowed.

The PO sheet is plain `Key: value` lines (`PO Number:`, `Account:`, `Ship To Type:`, `Line 1: SKU x
QTY`); the reply says `Status: CONFIRMED | PARTIAL | BACKORDERED | ALREADY ON FILE | REJECTED`.

No FTP, SFTP or SMTP server is ever started. A "file drop" and an "email" are folders.

## The network guard (`guard.py`)

While your client runs inside the harness, `socket.connect` and DNS lookups for anything but
loopback raise `NetworkBlocked` and are recorded. A case fails if your code tried. Nothing leaves
the machine in either case. The guard covers Python code in the same process; if your ordering code
is another program, use `serve` and watch it yourself.

## Determinism

No random numbers, no clock-dependent behavior. Order numbers count up from 1001 per wholesaler and
tracking numbers are a stable hash of the order number, so reports diff cleanly between runs.
