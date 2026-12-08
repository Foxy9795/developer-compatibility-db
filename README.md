# Developer Compatibility DB

Know whether your pinned direct Python dependencies publish a wheel for every CI target before a runner burns time. Review one explicit matrix, preserve metadata receipts, and compare old and new results offline.

## Related tools maintained here

Each tool keeps its own interface and setup. Start in its README; it does not need the other tools installed. File issues in this repository and include the tool name.

| Tool | What it does |
| --- | --- |
| [wheel-relay](tools/wheel-relay/README.md) | Build and verify offline Python installation bundles. |
| [checkout-lens](tools/checkout-lens/README.md) | Find cross-platform filename conflicts in Git trees. |
| [env-contract-check](tools/env-contract-check/README.md) | Check environment-key contracts without logging values. |
| [api-breakcheck](tools/api-breakcheck/README.md) | Check backward compatibility of OpenAPI contracts. |

## Try it

```sh
python -m pip install .
compatdb check --matrix examples/pyarrow-matrix.json --snapshot examples/pyarrow-22.0.0.snapshot.json
compatdb explain --matrix examples/pyarrow-matrix.json --snapshot examples/pyarrow-22.0.0.snapshot.json --target windows-arm64 --package pyarrow
```

The included real PyPI example finds matching PyArrow 22.0.0 CPython 3.13 wheels for the specified Linux x86_64 and Windows amd64 tags, but not the specified Linux riscv64 and Windows arm64 tags. The last two targets are advisory in this sample. A source-only result means PyPI exposed an eligible source archive, not that it will build.

## Workflow

1. Record official public release metadata once: `compatdb capture pyarrow 22.0.0 --out pyarrow.json`. Capture does not download wheels and will not replace an existing receipt.
2. Define exact pins and target tags. On a target host run `python -m pip debug --verbose` to inspect compatible tags. Supply all tags relevant to your policy, including stable ABI and pure Python where applicable. Tags shown in the checked-in example deliberately cover only the single native CPython ABI being compared.
3. Use `check --format json` for receipts and reasons or `check --format csv` for a compact summary. Store results from snapshots as CI artifacts. `compatdb diff before.json after.json` reports changed statuses by package and target.
4. Treat exit 0 as all required cells having a matching wheel, 1 as an observed required miss or source-only result, and 2 as a tooling error or missing/invalid evidence in a required cell. All cells are printed even if policy fails.

## Scope

This is an artifact evidence check, not a resolver or installer. It does not prove transitive dependencies, imports, glibc runtime behavior, GPU drivers, source-build success, compatibility with unlisted tags, or private-index parity. Yanked artifacts are excluded by policy even though a resolver such as pip may accept some exact yanked pins. Receipt hashes detect accidental alteration; they are not signatures and do not authenticate edited datasets. Keep your existing CI and use this to explain a specific failure sooner.

[Evidence and comparison](docs/evidence.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)
