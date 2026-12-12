# Contributing

Start with one tool and one small fixture. Nothing needs an API token or a
production dataset. CI runs the suites separately; running discovery at the
repository root does **not** run all sibling suites. Use Python 3.11+ to work
on everything, or Python 3.10+ for compatdb / Checkout Lens. Git is needed
for Checkout Lens. Set up a clean virtual environment from the checkout root:

    python -m venv .venv

Activate it with `. .venv/bin/activate` on POSIX or
`.venv\Scripts\Activate.ps1` on PowerShell. You can also invoke that environment's
Python directly. Run only the rows for the tools you change:

| Tool | Directory | Install into the venv | Test |
| --- | --- | --- | --- |
| compatdb | root | `python -m pip install .` | `python -B -m unittest discover -s tests -v` |
| Wheel Relay | `tools/wheel-relay` | `python -m pip install .` | `python -B -m unittest discover -s tests -v` |
| Checkout Lens | `tools/checkout-lens` | `python -m pip install .` | `python -B -m unittest -v` |
| Env Contract Check | `tools/env-contract-check` | not needed | `python -B -m unittest discover -s tests -v` |
| API Breakcheck | `tools/api-breakcheck` | not needed | `python -B -m unittest discover -s tests -v` |

Install may fetch build/runtime dependencies. The fixture suites do not
require public services after setup. Some strict Wheel Relay tests need Linux
with working `unshare -Urn`; read skip messages and do not treat skipped tests
as offline-install evidence. Check the installed environment with `python -m pip check`.

For a first change, see the [contributor workbench](docs/contributor-workbench.md)
for independently checkable tasks. Start with a good and a bad fixture and
record why their expected results differ. For a host-compatibility claim,
use that host and its independent comparator (for example pip), not merely
the generated profile. For release behavior, include the exact tag/commit and
`wheel-relay --version`. The older
[0.2.0 walkthrough](docs/wheel-relay-first-check.md) is a historical check;
the [published-release tutorial](docs/wheel-relay-quick-proof.md) is pinned to 0.3.1.

Share just the smallest reproduction. Don't submit private package metadata,
wheel binaries, environment values, tokens, customer OpenAPI documents or bulk
generated snapshots. Before building a change, check existing issues and PRs
or ask in this repository whether someone is already working on it.
