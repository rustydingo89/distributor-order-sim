# Built with Grok

This project was planned, written, tested and documented by a Grok Bot agent. This file says what
that means in practice, and what was *not* done with Grok. All dates are America/Chicago.

## Who did what

| Agent | What it is | Role |
| --- | --- | --- |
| **Anvil** | A Grok Bot agent working on the owner's box | Planned the project and handed it to an executor helper. |
| **Executor helper** | A Grok Bot subagent | Read the shop's private order simulator for its design, then wrote this project from scratch: the wholesaler core, the three protocol front ends, the harness, the network guard, the clients, the tests and the docs. |

## Where the idea came from

Rusty Dingo Arms built a private order simulator to test its own store's distributor ordering code
without placing real orders. It ran the store's real ordering plugin against in-process fakes of
each supplier, with network functions switched off, and compared what the plugin said happened with
what each fake had actually received.

**None of that code, data or supplier-specific detail is in this repo.** That simulator is tied to
one store's plugin, its supplier list and its real supplier protocols. Only the *design* carried
over, and it was rewritten here, generically, in Python's standard library:

- the list of ways ordering goes wrong (out of stock, short shipment, price change, login failure,
  lost reply, duplicate PO),
- the idea that the fake supplier's order book is the ground truth the client is judged against,
- running with the network blocked, and
- a wholesaler that quietly adds a re-sent PO to the open order, because that is the failure that
  costs real money.

Everything concrete (the four fictional wholesalers, the `SIM-` catalog, the formats, the status
names) was invented for this project.

## Timeline

| Date | What happened |
| --- | --- |
| 2026-12-06 | The owner asks for the shop's systems to be added to GitHub to help small shops start up. The order simulator becomes `distributor-order-sim`. |
| 2026-12-06 | An executor reads the private simulator, decides it cannot be copied (it depends on the store's plugin and names real suppliers' protocols), and designs a generic replacement. |
| 2026-12-06 | Core, web API, folder protocols, harness, guard, reference clients, CLI, 79 tests, docs. The first full matrix run passed 32 of 32 with the reference clients. A deliberately careless client fails 10 of 16 web-API cases, including ordering 6 units instead of 3. |
| 2026-12-06 | v0.1.0. |

## How it was built

- **One brain, three front ends.** `core.Wholesaler` owns the catalog, the order book and every
  scenario. The web API, CSV folder and PO sheet only translate, so a scenario behaves the same
  everywhere.
- **Ground truth, not self-report.** The harness never trusts what a client says. It asks the
  wholesaler's order book how many units exist for the PO and compares.
- **A careless client as a test.** `examples/naive_client.py` is kept in the repo, and a test
  asserts the harness rejects it (including the double order). If the checks ever go soft, that
  test fails.
- **Deterministic.** No randomness or clocks in behavior: order numbers count up and tracking
  numbers are a stable hash, so reports diff cleanly.
- **Found while testing:** `ThreadingHTTPServer.shutdown()` waits half a second per stop by default,
  which made the matrix take 10 seconds. A 20 ms poll interval brought it to 2. A `serve` test hung
  because output to a pipe was buffered; the banner is now flushed.

## What was not done with Grok

- No Grok API calls were made. The simulator and its tests make no network calls at all.
- No real distributor, account, price file, credential or customer data was used or is included.
- No real distributor API was called, and none is modelled.
