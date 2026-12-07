# Roadmap

A short backlog for people who build ordering code for a small shop and want to test it before they
have wholesale accounts. Work ships weekly (by Thursday), with tests. Publishing to PyPI is the
maintainer's call and is not planned yet.

## Now (next week)

- **A PHP and a Node example client.** Most small-shop stores are WordPress/WooCommerce or Node.
  Both examples talk to `distributor-order-sim serve` over HTTP and pass the same eight cases, so
  non-Python shops can copy a working pattern. (The harness is Python, but `serve` is not.)
- **Multi-line POs.** Real orders have more than one line. Add a second line to the CSV and PO
  sheet formats and the web API, and a case where one line is out of stock and one isn't.
- **Windows check** of the CLI, the folder protocols and the temp-folder cleanup.

## Next

- A `429 Too Many Requests` scenario with a `Retry-After` header, to check backoff.
- Ship-confirmation lag: tracking appears minutes later, and a partial order ships in two boxes.
- `backorder` as its own status (confirmed now, ships later) separate from out of stock.
- Order cancel and change calls, and a "too late to cancel, already picked" reply.
- `distributor-order-sim run --watch` to rerun when your client file changes.

## Later

- A pytest plugin so the matrix can be a normal `pytest` run in your own repo.
- A small Docker image for `serve`.
- A stricter "cost of a mistake" report that adds up the dollars from double orders and bad prices.

## Done this week (Dec 6-10, 2026)

- v0.1.0: four fictional wholesalers in three ordering styles (web API, CSV folder, PO sheet),
  seven failure scenarios plus a ship-to rule, a harness with 32 cases that checks your code against
  the wholesaler's order book, a network guard, reference clients, a deliberately careless example
  client, and `demo`, `serve`, `run` and `list` commands.
