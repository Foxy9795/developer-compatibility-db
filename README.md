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

**Wheel Relay (separate distribution):** Python 3.11+. Install the wheel from the [0.2.0 GitHub release](https://github.com/Foxy9795/developer-compatibility-db/releases/tag/wheel-relay-v0.2.0), or run the matching source from [`tools/wheel-relay`](https://github.com/Foxy9795/developer-compatibility-db/tree/wheel-relay-v0.2.0/tools/wheel-relay). The [two-bundle verification walkthrough](docs/wheel-relay-first-check.md) covers installation and shows exactly what the deployment-target dependency audit catches. For the other tools, follow the instructions in their own directories: Checkout Lens installs from its directory; Env Contract Check and API Breakcheck run as Python scripts there.

The included real PyPI example finds matching PyArrow 22.0.0 CPython 3.13 wheels for the specified Linux x86_64 and Windows amd64 tags, but not the specified Linux riscv64 and Windows arm64 tags. The last two targets are advisory in this sample. A source-only result means PyPI exposed an eligible source archive, not that it will build.

## Workflow

1. Record official public release metadata once: `compatdb capture pyarrow 22.0.0 --out pyarrow.json`. Capture does not download wheels and will not replace an existing receipt.
2. Define exact pins and run `compatdb target --id windows-amd64 --out target.json` on each target interpreter. The command records the interpreter’s Python version and supported tags without network access. Add `--optional` for an advisory target. Run `compatdb matrix --pin pyarrow==22.0.0 --target target.json --out matrix.json` to assemble the matrix. Repeat `--pin` and `--target` for additional releases or exported targets. Tags shown in the checked-in example deliberately cover only the single native CPython ABI being compared.
3. Use `check --format json` for receipts and reasons or `check --format csv` for a compact summary. Store results from snapshots as CI artifacts. `compatdb diff before.json after.json` reports changed statuses by package and target.
4. Treat exit 0 as all required cells having a matching wheel, 1 as an observed required miss or source-only result, and 2 as a tooling error or missing/invalid evidence in a required cell. All cells are printed even if policy fails.

## Scope

This is an artifact evidence check, not a resolver or installer. It does not prove transitive dependencies, imports, glibc runtime behavior, GPU drivers, source-build success, compatibility with unlisted tags, or private-index parity. Yanked artifacts are excluded by policy even though a resolver such as pip may accept some exact yanked pins. Receipt hashes detect accidental alteration; they are not signatures and do not authenticate edited datasets. Keep your existing CI and use this to explain a specific failure sooner.

[Evidence and comparison](docs/evidence.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)
