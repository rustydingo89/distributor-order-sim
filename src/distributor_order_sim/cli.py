"""distributor-order-sim command line."""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Optional

from . import __version__
from .catalog import CATALOG, DEFAULT_PROFILE, PROFILES
from .clients import reference_client
from .core import SCENARIOS, Wholesaler
from .files import FileDropServer
from .harness import CASE_NAMES, DEMO_KEY, load_factory, run_matrix, running_endpoint
from .models import PurchaseOrder
from .rest import start_rest


def cmd_list(_args: argparse.Namespace) -> int:
    print("Fictional wholesalers (none of these are real):\n")
    for p in PROFILES.values():
        print(f"  {p.id:<22} {p.protocol:<9} account {p.account}   {p.blurb}")
    print("\nScenarios:\n")
    for name, text in SCENARIOS.items():
        print(f"  {name:<14} {text}")
    print("\nFake catalog:\n")
    for item in CATALOG.values():
        print(f"  {item.sku:<16} {item.cost:>8}  {item.category:<9} {item.description}")
    print(f"\nAny API key that starts with 'demo-' is accepted (for example {DEMO_KEY}).")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    profile = PROFILES[args.wholesaler]
    w = Wholesaler(profile, args.scenario)
    if profile.protocol == "rest":
        server = start_rest(w, port=args.port, verbose=args.verbose)
        print(f"{profile.display_name} (fake) listening on {server.base_url}  scenario={w.scenario}", flush=True)
        print(f"  account {profile.account}, api key: any value starting with 'demo-'")
        print(
            "  try:  curl -s -X POST "
            + server.base_url
            + '/v1/login -d \'{"account":"'
            + profile.account
            + '","api_key":"demo-1"}\''
        )
        print("  send header 'X-Sim-Scenario: partial' (etc.) to change the scenario for one request")
        print('  POST /_sim/ship {"po": "..."} marks an order shipped. Ctrl-C to stop.')
        stopper = server.stop
    else:
        root = Path(args.dir or tempfile.mkdtemp(prefix="order-sim-"))
        fs = FileDropServer(w, root).start()
        print(f"{profile.display_name} (fake) watching {root}  scenario={w.scenario}")
        print(f"  account {profile.account}. Put orders in {root}/inbox, read answers in {root}/replies,")
        print(f"  the price list is {root}/catalog/price-list.csv.")
        print("  Create inbox/<PO>.ship to ship an order. Ctrl-C to stop.")
        stopper = fs.stop
    sys.stdout.flush()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        stopper()
    return 0


def _client_factory(spec: Optional[str]):  # type: ignore[no-untyped-def]
    return (load_factory(spec), spec) if spec else (reference_client, "reference clients")


def cmd_run(args: argparse.Namespace) -> int:
    factory, name = _client_factory(args.client)
    report = run_matrix(
        factory,
        name,
        protocols=args.protocol,
        wholesalers=args.wholesaler,
        scenarios=args.case,
    )
    for c in report.cases:
        mark = {"pass": "PASS", "fail": "FAIL", "skip": "SKIP"}[c.outcome]
        print(f"{mark}  {c.id:<40} {c.reported or '-'}")
        for k in c.checks:
            if not k.ok:
                print(f"        x {k.what}" + (f" [{k.detail}]" if k.detail else ""))
        if c.outcome == "skip":
            print(f"        {c.note}")
    print(f"\n{report.passed} passed, {report.failed} failed, {report.skipped} skipped ({report.seconds:.1f}s)")
    if args.json:
        Path(args.json).write_text(report.to_json())
    if args.markdown:
        Path(args.markdown).write_text(report.to_markdown())
    return 0 if report.ok else 1


def cmd_demo(_args: argparse.Namespace) -> int:
    print("distributor-order-sim demo: one normal order at each fake wholesaler, then the full matrix.\n")
    with tempfile.TemporaryDirectory(prefix="order-sim-demo-") as tmp:
        for p in PROFILES.values():
            with running_endpoint(p, "success", Path(tmp)) as (ep, w, ship):
                client = reference_client(ep)
                po = PurchaseOrder(f"DEMO-PO-{p.id[:3].upper()}", "SIM-MAG-15", 3, "store")
                r = client.place_order(po)
                print(f"{p.display_name} ({p.protocol})")
                print(f"  ordered 3 x SIM-MAG-15 on {po.po}: {r.status.value}, order {r.order_no}")
                print(f"  confirmed {r.qty_confirmed} @ {r.unit_cost}")
                ship(po.po)
                t = client.fetch_tracking(po.po)
                print(f"  shipped: {t.carrier} {t.tracking_number}\n" if t else "  no tracking yet\n")
    report = run_matrix()
    print(f"Scenario matrix with the reference clients: {report.passed} passed, {report.failed} failed")
    return 0 if report.ok else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="distributor-order-sim", description=__doc__)
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="show the fake wholesalers, scenarios and catalog").set_defaults(func=cmd_list)

    s = sub.add_parser("serve", help="run one fake wholesaler until Ctrl-C")
    s.add_argument("--wholesaler", choices=list(PROFILES), default=DEFAULT_PROFILE)
    s.add_argument("--scenario", choices=list(SCENARIOS), default="success")
    s.add_argument("--port", type=int, default=8787, help="web API port (127.0.0.1 only)")
    s.add_argument("--dir", help="folder for the file-based wholesalers (default: a temp folder)")
    s.add_argument("--verbose", action="store_true")
    s.set_defaults(func=cmd_serve)

    r = sub.add_parser("run", help="drive an ordering client through the scenario matrix")
    r.add_argument("--client", help="module:factory or path/to/file.py:factory (default: the reference clients)")
    r.add_argument("--protocol", action="append", choices=["rest", "csv_drop", "po_sheet"])
    r.add_argument("--wholesaler", action="append", choices=list(PROFILES))
    r.add_argument("--case", action="append", choices=list(CASE_NAMES))
    r.add_argument("--json", help="write the full report as JSON")
    r.add_argument("--markdown", help="write the report as a Markdown table")
    r.set_defaults(func=cmd_run)

    sub.add_parser("demo", help="a short tour with the reference clients").set_defaults(func=cmd_demo)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, FileNotFoundError, ImportError, AttributeError, TypeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
