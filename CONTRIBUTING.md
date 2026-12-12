# Contributing

For **compatdb**, run `python -m pip install .` and `python -m unittest discover -s tests -v` from the repository root. For the sibling tools, start in their own directory. Use the [Wheel Relay development setup and test command](tools/wheel-relay/README.md#development) for current source. The [release walkthrough](docs/wheel-relay-first-check.md) is deliberately pinned to 0.2.0; include the tested tag or commit and `wheel-relay --version` when reporting packaging behavior. No account, token, or network is needed to run the root tests after dependencies are installed.

Start a contribution with one small fixture and an independent expected result. For a dependency check, put a valid bundle beside an intentionally incomplete one, note which trusted pins and target markers were used, and record both exit codes. If making a claim about installability, add a separate run on the actual target rather than inferring it from the receipt.

Useful first contributions:

- Compare the existing `wheel-relay target` output against pip-supported tags on a real Windows or macOS interpreter. Submit a small fixture if the rankings differ; remove device details from logs.
- Add an independently verified musllinux or macOS universal2 receipt and compare the applicable tags with pip.
- Propose a report annotation showing why a candidate's Python requirement failed. Keep changes additive to the result contract.
- Report a false positive or negative with a pin, complete tag list, a public metadata source, and a minimal independent comparator. Remove unrelated personal information from reproduction logs.

Don’t submit private package metadata, wheel binaries, tokens or bulk auto-generated snapshots. A reproducible discrepancy is more useful than a large pull request.
