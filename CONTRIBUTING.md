# Contributing

Run `python -m pip install .` and `python -m unittest discover -s tests -v`. No account, token, or network is needed for the test run after dependency installation. Use synthetic fixtures for bugs unless a small normalized public receipt makes a stronger case.

Useful first contributions:

- Add a target-tag export command using packaging.tags.sys_tags(), with a Windows or macOS fixture.
- Add an independently verified musllinux or macOS universal2 receipt and compare the applicable tags with pip.
- Propose a report annotation showing why a candidate's Python requirement failed. Keep changes additive to the result contract.
- Report a false positive or negative with a pin, complete tag list, a public metadata source, and a minimal independent comparator. Remove unrelated personal information from reproduction logs.

Don’t submit private package metadata, wheel binaries, tokens or bulk auto-generated snapshots. A reproducible discrepancy is more useful than a large pull request.
