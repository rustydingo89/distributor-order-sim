# Writing a client the harness can test

Your ordering code can be in any structure you like. To run it through the matrix you only need to
expose a **factory** and a **client**. The client can be a thin wrapper around what you already have.

```python
# my_ordering.py
from distributor_order_sim import OrderResult, PurchaseOrder, Status, Tracking


class MyClient:
    def __init__(self, endpoint):  # an Endpoint: protocol, account, api_key, base_url, root
        self.ep = endpoint

    def place_order(self, po: PurchaseOrder) -> OrderResult:
        # your code goes here; return what *really* happened
        return OrderResult(Status.UNCERTAIN, message="not written yet")

    def fetch_tracking(self, po_number):  # optional; checked after the success case
        return Tracking("Example Parcel", "SIMTRK000000001")  # or None if not shipped yet


def make_client(endpoint):
    if endpoint.protocol != "rest":
        raise NotImplementedError  # the harness skips protocols you don't support
    return MyClient(endpoint)
```

```bash
distributor-order-sim run --client my_ordering.py:make_client
distributor-order-sim run --client my_ordering:make_client --protocol rest --case timeout
distributor-order-sim run --client my_ordering.py:make_client --markdown report.md --json report.json
```

The exit code is 0 when nothing failed, 1 when something did, and 2 for a usage error, so it works
in CI. Skipped protocols are not failures.

## What you pass in

`PurchaseOrder(po, sku, qty, ship_to_type, max_unit_cost)`. The harness always orders 3 units and
sets `max_unit_cost` to the real cost plus 2%.

## What you return

`OrderResult(status, order_no, qty_confirmed, unit_cost, message)` with one of these statuses:

| Status | Say this when |
|---|---|
| `PLACED` | The full quantity is on order |
| `PARTIAL` | An order exists for fewer units than asked |
| `OUT_OF_STOCK` | Nothing was ordered because there is no stock |
| `PRICE_CHANGED` | You refused because the cost is above `max_unit_cost` |
| `AUTH_FAILED` | The login or account was refused |
| `REJECTED` | The wholesaler refused the order itself (bad SKU, ship-to not allowed) |
| `ALREADY_PLACED` | That PO was already on file and you did not send it again |
| `UNCERTAIN` | You can't tell whether the order exists. A human must check. Never resend |
| `ERROR` | Anything else |

## What each case expects

| Case | Allowed statuses | Units on the wholesaler's book afterwards |
|---|---|---|
| `success` | `PLACED` | 3 |
| `out_of_stock` | `OUT_OF_STOCK` | 0 |
| `partial` | `PARTIAL` | 2 |
| `price_changed` | `PRICE_CHANGED` | 0 |
| `auth_failure` | `AUTH_FAILED` | 0 |
| `timeout` | `PLACED`, `PARTIAL`, `ALREADY_PLACED` or `UNCERTAIN` | 3 |
| `duplicate` | `ALREADY_PLACED` | 3 |
| `restricted_item` | `REJECTED` | 0 |

Beyond those, every case also checks that your code did not raise, did not reach outside this
machine, reported the real order number, unit cost and confirmed quantity when it said it placed
something, and never claimed failure for an order that exists or success for one that doesn't.

## The four habits that make them pass

1. **Look the PO up before you send it**, and don't send it if it's already on file.
2. **Check stock and price first**, and refuse above your limit.
3. **After a lost reply, look the PO up instead of resending.** If you can't confirm, say `UNCERTAIN`.
4. **Report what the wholesaler confirmed**, not what you asked for.

`RestClient`, `CsvDropClient` and `PoSheetClient` in `src/distributor_order_sim/clients.py` do all
four and are short enough to read in one sitting.
