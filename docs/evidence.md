# What we checked

The sample was captured from [PyPI's pinned public API](https://pypi.org/pypi/pyarrow/22.0.0/json). The JSON receipt records the observation time, response SHA-256, normalized snapshot SHA-256, and artifact SHA-256 values. These are upstream artifact digest claims; no wheel binaries ship here. The source may change independently of the checked-in receipt.

In the initial comparison, we independently queried the official PyPI JSON and queried `pip index versions pyarrow` in binary-only mode for each of the four targets using Python 3.13, CPython and cp313, and checked for the exact pin in the returned versions. Pip included the pin on Linux x86_64 (manylinux_2_28) and Windows amd64; it reported no matching distribution on the specified Linux riscv64 and Windows arm64 targets. We made no claim that the selected wheels were installed or executed on foreign platforms. Pip is the better authority for a complete single-target resolution; this MVP adds retained offline evidence, a multi-target view in one command and explicit policy/diff. No speed results are claimed.

## Native Windows comparison

On 12 December 2026, an x64 Windows host running CPython 3.12.9 exported 42 tags with `compatdb target`. All 42 tags matched the order in `python -m pip debug --verbose`. One matrix used that exported target, exact pins and fresh PyPI snapshots. The independent comparator was `python -m pip index versions PACKAGE --index-url https://pypi.org/simple --only-binary=:all:` on the same interpreter.

| Pin | CompatDB | Exact pin in pip’s binary results |
| --- | --- | --- |
| `pyarrow==22.0.0` | Matching wheel, `pyarrow-22.0.0-cp312-cp312-win_amd64.whl` | Yes |
| `uvloop==0.22.1` | Source-only | No |

This comparison checks artifact availability. It does not install either package or measure independent adoption.

To repeat the live comparison, run the following for each platform, replacing PLATFORM with manylinux_2_28_x86_64, manylinux_2_28_riscv64, win_amd64 or win_arm64. This checks public registry metadata; it does not install or run a wheel.

```sh
python -m pip index versions pyarrow --index-url https://pypi.org/simple --only-binary=:all: --platform PLATFORM --implementation cp --python-version 3.13 --abi cp313
```

JSON snapshot schema v1 includes the canonical pin, source, input kind, UTC observation, raw-response and normalized hashes, project-level Requires-Python, and a sorted artifact list. Per-artifact records have filename, kind, Requires-Python, yanked and SHA-256 fields. Matrix schema v1 requires unique exact pins and unique targets with a Python version, a nonempty list of PyPA tags, and an optional required boolean (default true). Consult [PyPA wheel tags](https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/) for their meaning.
