# Contributing

Small, boring and welcome. A few rules keep this safe to share:

- **Fake data only.** No real distributor names tied to accounts, no real account numbers, price
  files, API keys, passwords, customer data or store URLs. Use `SIM-` SKUs and `DEMO-` accounts.
- **No real endpoints.** Nothing in this repo should connect anywhere but `127.0.0.1`. The harness
  tests this; keep it passing.
- **Standard library only** at runtime. Dev tools are `pytest` and `ruff`.
- Python 3.9 must keep working (CI runs 3.9 to 3.13).
- A new scenario or protocol needs: a test in `tests/`, a row in the README tables, an entry in
  `CHANGELOG.md`, and a case in `harness.EXPECT` so the matrix checks it.
- Run `pytest` and `ruff check . && ruff format --check .` before you open a PR.

This project is not legal or compliance advice, and PRs that read like it will be edited.
