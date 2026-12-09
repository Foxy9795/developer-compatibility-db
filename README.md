# Developer Compatibility DB

Know whether your pinned direct Python dependencies publish a wheel for every CI target before a runner burns time. Review one explicit matrix, preserve metadata receipts, and compare old and new results offline.

## Related tools maintained here

Each tool keeps its own interface and setup. Choose one; you do not need the rest. File issues in this repository and include the tool name.

| Tool | What it does |
| --- | --- |
| [Wheel Relay 0.2.0 release](https://github.com/Foxy9795/developer-compatibility-db/releases/tag/wheel-relay-v0.2.0) | Build, verify and audit offline Python bundles. |
| [checkout-lens](tools/checkout-lens/README.md) | Find cross-platform filename conflicts in Git trees. |
| [env-contract-check](tools/env-contract-check/README.md) | Check environment-key contracts without logging values. |
| [api-breakcheck](tools/api-breakcheck/README.md) | Check backward compatibility of OpenAPI contracts. |

## Install and verify

**compatdb (repository root):** Python 3.10+. Use a fresh virtual environment and run from the root of this checkout. This installs the current root project, version 0.1.0; it does not install any of the tools above. Building from source may fetch build and runtime dependencies. Both checks use the included metadata receipt and need no network.

```sh
python -m pip install .
compatdb check --matrix examples/pyarrow-matrix.json --snapshot examples/pyarrow-22.0.0.snapshot.json
compatdb explain --matrix examples/pyarrow-matrix.json --snapshot examples/pyarrow-22.0.0.snapshot.json --target windows-arm64 --package pyarrow
```

**Wheel Relay (separate distribution):** Python 3.11+. Install the wheel from the [0.2.0 GitHub release](https://github.com/Foxy9795/developer-compatibility-db/releases/tag/wheel-relay-v0.2.0), or run the matching source from [`tools/wheel-relay`](tools/wheel-relay/README.md). The [two-bundle verification walkthrough](docs/wheel-relay-first-check.md) covers installation and shows exactly what the deployment-target dependency audit catches. For the other tools, follow the instructions in their own directories: Checkout Lens installs from its directory; Env Contract Check and API Breakcheck run as Python scripts there.

The included real PyPI example finds matching PyArrow 22.0.0 CPython 3.13 wheels for the specified Linux x86_64 and Windows amd64 tags, but not the specified Linux riscv64 and Windows arm64 tags. The last two targets are advisory in this sample. A source-only result means PyPI exposed an eligible source archive, not that it will build. The recorded source archive filename must parse as an sdist and match the canonical project name and version. Malformed, unsupported, or mismatched filenames are invalid evidence; without a valid matching wheel or source archive, they produce an unobserved result rather than proving absence. No archive is downloaded or inspected.

## Workflow

1. Record official public release metadata once: `compatdb capture pyarrow 22.0.0 --out pyarrow.json`. Capture does not download wheels and will not replace an existing receipt.
2. Define exact pins and target tags. On a target host run `python -m pip debug --verbose` to inspect compatible tags. Supply all tags relevant to your policy, including stable ABI and pure Python where applicable. Tags shown in the checked-in example deliberately cover only the single native CPython ABI being compared.
3. Use `check --format json` for receipts and reasons or `check --format csv` for a compact summary. Store results from snapshots as CI artifacts. `compatdb diff before.json after.json` reports changed statuses by package and target.

Use `compatdb diff before.json after.json --details` (Python: `diff(before, after, details=True)`) to explain changes even when a target keeps the same status. This adds a `details` array without changing `changes`. It reports exact compatible wheel and source-distribution filenames that are newly matching or no longer matching, recorded SHA-256 and matched-tag changes for common wheels, and pin, Python or required-policy changes when both reports represent the fields. Supply two JSON `check` reports, not raw capture receipts.

Artifact differences compare recorded **compatible candidates**, not a full release inventory, live package metadata, or downloaded contents. A `no_longer_matching` candidate means only that it is no longer recorded as matching in the second report; it might still exist on PyPI. Different receipts may differ only in their timestamp. Each row labels that scope and shows the relationship of the two recorded receipt digests: `same`, `different`, or `unknown`. Target tag policy is `unreported` because the legacy JSON check format does not record the full target tag list. A changed compatible set with the same recorded receipt can result from changed target tags even when the shown policy fields match.

The report distinguishes a missing cell (`absent`), an unreliable or missing observation (`unobserved`), and an older report without both inventories and complete receipt metadata (`legacy-missing`). If either side is not `observed`, artifacts are unknown and `artifacts` is null, not a list of removals. An observed empty list can establish that a candidate is no longer recorded as matching. Present malformed metadata is rejected in detailed mode; incomplete historical metadata does not establish coverage. The comparison does not authenticate receipt metadata or inspect downloaded bytes. Missing hashes or matched tags on a common wheel are labeled `unobserved` for that field. An empty or impossible recorded matched-tag list makes the inventory unobserved. Receipt timestamps, ordering, and equivalent version spellings do not affect the comparison.
4. Treat exit 0 as all required cells having a matching wheel, 1 as an observed required miss or source-only result, and 2 as a tooling error or missing/invalid evidence in a required cell. All cells are printed even if policy fails.

## Scope

This is an artifact evidence check, not a resolver or installer. It does not prove transitive dependencies, imports, glibc runtime behavior, GPU drivers, source-build success, compatibility with unlisted tags, or private-index parity. Yanked artifacts are excluded by policy even though a resolver such as pip may accept some exact yanked pins. Receipt hashes detect accidental alteration; they are not signatures and do not authenticate edited datasets. Keep your existing CI and use this to explain a specific failure sooner.

[Evidence and comparison](docs/evidence.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)

Only each artifact's observed `Requires-Python` controls the index
compatibility check. A missing raw per-file value is captured as null; null
and empty strings add no observed Python constraint. The project-level value
is kept as advisory evidence only. A matching link or tag does not prove
that the downloaded wheel's internal metadata or installation is compatible.
Saved snapshots and their hashes are unchanged. A result change between tool
versions can reflect this policy correction rather than an upload change.
