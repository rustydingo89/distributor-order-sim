# distributor-order-sim

[![CI](https://github.com/rustydingo89/distributor-order-sim/actions/workflows/ci.yml/badge.svg)](https://github.com/rustydingo89/distributor-order-sim/actions/workflows/ci.yml)

**Practice wholesale ordering before you have a wholesaler.** Fictional distributors that misbehave
the way real ones do, and a test harness that checks your ordering code survives them. Pure Python
standard library, nothing to install but this package, nothing ever leaves your machine.

> **Not affiliated with any distributor.** "Example Wholesale", "Sample Supply Co", "Demo
> Distributing" and "Mock Trade Partners" are made up. They do not copy, call or imitate any real
> company's API, and every SKU, price and account number is invented. **This is software for testing,
> not legal or compliance advice.** The SKU categories are toy labels. Whatever you sell, the rules
> that apply to you, your licenses and your orders are yours to know and follow. Read each real
> wholesaler's own documentation before you trust anything they send.

## The new-shop story

You've opened a small shop. The web store is up. You've applied for your wholesale accounts, and
that paperwork can take a while. Meanwhile you (or the developer helping you) need to build the
part that actually orders stock when a customer buys something:

- What happens when the wholesaler is **out of stock** after your customer already paid?
- What if they **ship fewer** than you ordered?
- What if the **price jumped** since you last looked?
- What if your **login stops working** at 4:55 on a Friday?
- What if you send the order and the **reply never comes back**? Do you resend? (If you do, some
  wholesalers will quietly order a second one.)
- What if the same PO shows up twice?

You don't want to find out on live orders with real money. So test against something that fails on
purpose. That's this.

## Quickstart

Python 3.9 or newer.

```bash
pip install git+https://github.com/rustydingo89/distributor-order-sim.git
distributor-order-sim demo
```

`demo` places one normal order at each fake wholesaler, ships it, reads the tracking number, then
runs the full scenario matrix against the built-in example clients. Expected ending:

```
Scenario matrix with the reference clients: 32 passed, 0 failed
```

Then try it on code that doesn't pass yet:

```bash
git clone https://github.com/rustydingo89/distributor-order-sim.git && cd distributor-order-sim
distributor-order-sim run --client examples/naive_client.py:make_client --protocol rest
```

That client is the kind of first draft most of us write. It fails, with reasons:

```
FAIL  sample-supply/timeout                    error
        x reported one of: placed, partial, already_placed, uncertain [reported error]
        x exactly 3 unit(s) on the order book [book has 6 (ordered twice?)]
```

It ordered twice, because it retried a lost reply instead of looking the PO up. Fix it, rerun,
repeat until green. `src/distributor_order_sim/clients.py` has a client that passes, written to be
copied from.

## What's in the box

**Four fictional wholesalers, three ordering styles.** Real wholesalers differ a lot, so the
simulator speaks the three common shapes.

| Wholesaler | Style | How you order | Quirk |
|---|---|---|---|
| Example Wholesale | `rest` | JSON web API on `127.0.0.1` | Refuses a re-sent PO number |
| Sample Supply Co | `rest` | JSON web API on `127.0.0.1` | Re-sending a PO number **adds to the open order** |
| Demo Distributing | `csv_drop` | Drop a CSV in a folder, a reply CSV appears | Think FTP or SFTP, but it is only a folder |
| Mock Trade Partners | `po_sheet` | A text PO sheet in a folder, a "rep" replies | Think email, but it is only a folder |

**Seven ways ordering goes wrong**, same for every style:

| Scenario | What the wholesaler does |
|---|---|
| `success` | Orders the full quantity |
| `out_of_stock` | Price list shows 0 stock, orders refused |
| `partial` | Confirms one unit fewer than you asked for |
| `price_changed` | Costs are 12% higher than your last price list |
| `auth_failure` | Refuses your login or account number |
| `timeout` | Places the order, then the reply never arrives |
| `duplicate` | An earlier attempt got through and you never heard back; you send it again |

Plus one request rule: an `ffl_item` SKU sent with a ship-to type of `customer` is refused, so you
can test that your code never asks for it.

**A harness** (`distributor-order-sim run`) that drives your code through all four wholesalers x
eight cases (32 in total) and compares what your code *said* with the wholesaler's order book, which
is the ground truth. It fails your code if it:

- orders more units than asked, or orders at all when it shouldn't have
- reports success for an order that doesn't exist, or failure for one that does
- reports the requested quantity, price or order number instead of the confirmed one
- accepts a price above your limit
- loses track of a shipment (tracking number mismatch)
- touches the network beyond this machine (a built-in guard blocks and logs it)

See [docs/writing-a-client.md](docs/writing-a-client.md) for the two-method interface your code
needs to offer, and [docs/how-it-works.md](docs/how-it-works.md) for the protocols.

## Run a fake wholesaler yourself

Point your real code at it, from any language:

```bash
distributor-order-sim serve --wholesaler example-wholesale --scenario partial
# Example Wholesale (fake) listening on http://127.0.0.1:8787  scenario=partial
curl -s -X POST http://127.0.0.1:8787/v1/login -d '{"account":"DEMO-0001","api_key":"demo-1"}'
```

Any API key that starts with `demo-` works, and real-looking keys are refused on purpose. You can
also send an `X-Sim-Scenario: out_of_stock` header on a single request. `distributor-order-sim
list` shows every wholesaler, scenario and the fake catalog.

## What it is not

- Not a model of any real distributor. Their formats, rules and quirks are theirs. Use this to prove
  your *handling* of the common failure shapes, then test against each real wholesaler's own sandbox
  or test mode when you get an account.
- Not a payment, tax, inventory or compliance system.
- Not a replacement for reading a wholesaler's terms.

## Development

```bash
pip install -e '.[dev]'
pytest
ruff check . && ruff format --check .
```

Roadmap: [ROADMAP.md](ROADMAP.md). History: [CHANGELOG.md](CHANGELOG.md). How it was built:
[BUILT-WITH-GROK.md](BUILT-WITH-GROK.md). Contributions welcome: please keep it fake-data-only
(see [CONTRIBUTING.md](CONTRIBUTING.md)).

MIT licensed. Copyright (c) 2026 Rusty Dingo Arms LLC contributors.
