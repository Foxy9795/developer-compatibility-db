# Cross-target wheelhouses: CPython's implementation name is not its wheel tag

If a Windows x64 wheelhouse is built on Linux, `cpython` is the Python marker value, but pip's `--implementation` expects the wheel-tag prefix `cp`. Confusing the two can produce a misleading “No matching distribution found” even when PyPI ships the exact wheel. [BlueprintX #1379](https://github.com/guilhermegor/blueprintx/issues/1379) documents this failure and its correction.

We checked the exact [CFFI 2.1.1 PyPI files](https://pypi.org/project/cffi/2.1.1/):

- Windows x64: `cffi-2.1.1-cp312-cp312-win_amd64.whl`, SHA-256 `f53e442b08449d42821fa4a4fba000095af9f62742a500f978a9f557ec44339a`.
- Linux x64: `cffi-2.1.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl`, SHA-256 `c1453022f490d2459a11819d83ad1d586e9ff65a12ac3e705ffebd46d3685dcf`.

With both verified files in `wheels/`, the following copy-only run exits 0 and selects the Windows wheel. Change `--implementation cp` to `--implementation cpython` and use a new output directory to reproduce the error without contacting an index:

```sh
python -I -m pip --isolated --disable-pip-version-check download \
  --no-index --find-links wheels --platform win_amd64 \
  --python-version 3.12 --abi cp312 --only-binary=:all: --no-deps \
  --implementation cp -d cp-download cffi==2.1.1
```

For the handoff, Wheel Relay 0.2.0 selected and hash-verified only the Windows file against a reviewed single-pin fixture and rejected the Linux-only wheelhouse with “no target-compatible wheel,” naming the file it found. That diagnostic establishes that the required Windows wheel is missing from the supplied input. It does not by itself identify the pip implementation argument as the cause. The test used a **synthetic two-tag Windows profile** (`cp312-cp312-win_amd64`, `py3-none-any`) on a Linux host. It did not install on Windows or verify dependency closure: CFFI also declares `pycparser` on CPython, which this one-wheel experiment intentionally did not include. For real deployment, capture the target profile on the Windows interpreter, lock all active dependencies, and run `wheel-relay prove --bundle PATH --trusted-lock LOCK --isolation pip` on that target. This mode uses a local wheelhouse and disables package-index access for pip; it does not enforce OS-level network isolation. Do not use this fixture as a deployment bundle.
