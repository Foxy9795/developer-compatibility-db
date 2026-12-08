# Public roadmap

- **0.1**: Captured pinned public PyPI releases, explicit wheel tags, offline comparison, evidence/exit policy, status diffs, CLI packaging and test CI.
- **0.2 proposal**: Stable matrix schema, target tag export, pip comparison fixtures across Linux, macOS and Windows, and documented quality checks for receipt review.
- **Pilot gate**: Run on two unrelated public release matrices with maintainers' cooperation. Compare results to native CI and pip; explain all disagreements and show at least one missing-wheel issue caught earlier or a measurable triage improvement.
- **0.3 if pilots succeed**: Investigate lockfile ingest, optional signed metadata receipts, and a thin GitHub Action wrapping the package. Avoid claiming CUDA or native runtime support until independently tested.
- **Adoption reporting**: Report measured registry downloads and date windows, observable dependents, reviewed feedback, and external merged PRs separately. No adoption or publishing is claimed in this initial tree.
