# Verification notes

Measured release candidate: Python 3.12.16 on Linux x86-64. These are checks performed on real inputs and a real installer, not a claim about all packages or platforms.

## End-to-end test with public wheels

1. Retrieved public release metadata for Rich 14.2.0, markdown-it-py 4.0.0, mdurl 0.1.2, and Pygments 2.19.2 from PyPI. Compared each downloaded artifact to the SHA-256 listed in its release metadata. The resulting independent input is [public-rich-lock.json](../examples/public-rich-lock.json). These fixed versions are a test snapshot, not a recommendation to adopt them.
2. Built a bundle from the approved inputs, moved the built directory to a path containing spaces, and ran `prove` against the independent lock and relocated bundle.
3. The Linux guard verified a different network namespace from the launcher's, with only its loopback interface present, for each subprocess. A fresh venv installed all four wheels with indexes and caching disabled. Pip dependency validation and smoke imports of `rich`, `markdown_it`, and `pygments` succeeded. The tool produced [the unchanged proof receipt](../examples/public-rich-receipt.json).
4. In a disposable copy, removed the mdurl wheel. Verification exited 1 and named the missing file and exactly which locked version it belonged to.

The test does not redistribute wheels or private content. The repository demo builds synthetic wheels without a network connection. To manually reproduce the public run, fetch only the wheels in the independent lock from their PyPI release pages, check their digests, and follow the normal bundle/prove workflow.

## Automated suite

`python -B -m unittest discover -s tests -v` passed **17 tests, zero skipped in this run**. The suite exercises the actual CLI for deterministic manifests, relocation, refusal to overwrite, no independent trust vs. matched trust, missing and corrupt files, target matching, no extra artifacts, rejected archive paths and URL dependencies, strict hashed requirements conversion, real namespace-protected installation, explicitly weaker offline flags, and rejection of a missing transitive dependency. The weak-mode test leaves a real venv in an isolated temporary test directory and writes its clearly labeled receipt.

## Not verified

Windows, macOS, ARM targets, manylinux compatibility beyond this machine, private registries, platform-specific native dependencies at runtime, remote execution, package signature verification, and external app functionality were not tested. Strict mode requires Linux network namespaces. No production use, performance, or security certification is claimed.
