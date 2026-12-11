# Wheel Relay

**Prove a Python app installs offline before sending it to an offline machine.**

A dependency lock tells you which versions to install. It doesn't tell you whether the artifacts you packed are usable on your actual deployment target. Wheel Relay turns an exact, trusted lock and a local wheelhouse into a movable, content-checked bundle. Its strongest check installs the bundle into a blank environment with networking isolated by the Linux kernel, runs `pip check`, confirms the installed inventory, and writes a receipt.

A motivating case is [uv #15519](https://github.com/astral-sh/uv/issues/15519): artifacts that are prepared on one machine still fail in a different offline environment. Wheel Relay is a separate deployment and verification tool. It does not modify uv or claim to resolve that issue upstream.

## Changelog

### 0.3.0

- Added `check-pylock` for reviewed single-target PEP 751 v1.0 locks with one named, SHA-256-pinned wheel per package. It checks an existing local bundle against the lock and the trusted target and reports base dependency coverage without downloading or installing wheels.
- Added installed-console smoke checks for complete bundles, a missing Windows-active dependency, and a mismatched wheel filename. An audit pass is not runtime proof; use `prove` for an offline install test.

Wheel Relay 0.3.0 is [published on PyPI](https://pypi.org/project/wheel-relay/0.3.0/). The [historical 0.2.0 GitHub release](https://github.com/Foxy9795/developer-compatibility-db/releases/tag/wheel-relay-v0.2.0) does not include `check-pylock`.

## Quick start

### Install from PyPI

Use Python 3.11 or newer with pip and venv. Run these commands in a fresh directory on a machine with PyPI access:

```sh
python -m venv .venv
. .venv/bin/activate
PIP_CONFIG_FILE=/dev/null python -I -m pip --isolated --disable-pip-version-check install --index-url https://pypi.org/simple --only-binary=:all: "wheel-relay==0.3.0"
wheel-relay --version  # expected: 0.3.0
wheel-relay check-pylock --help
```

In Windows PowerShell, activate with `.\.venv\Scripts\Activate.ps1` instead of the POSIX activation line. Set `$env:PIP_CONFIG_FILE = "nul"` separately and omit the `PIP_CONFIG_FILE=/dev/null` prefix. If activation is blocked, call `.\.venv\Scripts\python.exe` and `.\.venv\Scripts\wheel-relay.exe` directly instead.

`--only-binary=:all:` selects wheels instead of source distributions. It does not verify hashes against an independently trusted list.

### Install without an index

On a trusted connected machine, prepare a wheelhouse and a reviewed, hash-pinned requirements file named `offline-requirements.txt` with `wheel-relay==0.3.0` and an exact Python-compatible `packaging` version satisfying `packaging>=24`. Independently verify the wheel SHA-256 digests, then transfer the files and authenticate the requirements file separately. In a fresh activated virtual environment, install using only the local wheelhouse:

```sh
PIP_CONFIG_FILE=/dev/null python -I -m pip --isolated --disable-pip-version-check install --no-index --find-links wheelhouse --only-binary=:all: --require-hashes -r offline-requirements.txt
wheel-relay --version  # expected: 0.3.0
```

Use the same `PIP_CONFIG_FILE` adjustment on Windows. `--no-index` disables package indexes; it is not operating-system-level network isolation. Keep the requirements file limited to exact named pins and hashes, without URL or index directives.

### Run the repository demo

Python 3.11+ with pip, venv, and packaging. For a source checkout, Python's bundled pip copy of packaging is a fallback if the public package is not installed. From the Developer Compatibility DB checkout root, change into `tools/wheel-relay` as shown below. A strict proof also requires Linux with working `unshare -Urn` (new user/network namespaces). Use a **new** `demo-run` directory.

```sh
cd tools/wheel-relay
python -m wheel_relay --version  # expected: 0.3.0 for this checkout
mkdir demo-run
python examples/make_demo.py demo-run/source
python -m wheel_relay target --output demo-run/target.json
python -m wheel_relay bundle --wheelhouse demo-run/source/wheelhouse \
  --lock demo-run/source/trusted-lock.json --target demo-run/target.json \
  --output demo-run/bundle
mv demo-run/bundle "demo-run/a different path"
python -m wheel_relay verify --bundle "demo-run/a different path" \
  --trusted-lock demo-run/source/trusted-lock.json
python -m wheel_relay prove --bundle "demo-run/a different path" \
  --trusted-lock demo-run/source/trusted-lock.json --smoke-import relay_demo_app \
  --receipt demo-run/proof.json
```

The demo builds two tiny local fixture wheels, including a real dependency, without accessing any package registry. The receipt includes `"network_isolated": true`, `"pip_check": "pass"`, the package inventory, and the manifest digest. Change or remove a wheel in a **disposable copy** of the demo bundle and repeat `verify`; it should identify the filename and refuse it.

On Windows, rename the bundle with PowerShell's `Rename-Item` and choose `--isolation pip` only if you accept the weaker check. It disables indexes and uses local pinned wheels but **does not isolate networking**. The receipt will say `"network_isolated": false`. Linux hard isolation does not silently fall back.

## Audit a single-target pylock

When you already have a Wheel Relay bundle, pass the independently approved
`pylock.toml` and the target profile and marker environment captured on the
same trusted interpreter. The bundle must use precisely the selected SHA-256
for each lock pin.

```sh
wheel-relay check-pylock --bundle bundle --pylock pylock.toml \
  --target trusted-target.json --marker-env saved-markers.json
```

This read-only audit supports PEP 751 version 1.0 with one explicitly named,
SHA-256-pinned wheel per package. It checks the local filename and artifact
hash and verifies base wheel dependencies. It refuses package markers,
environment selection, alternatives, source/direct archives, extras and
groups; export a reviewed single-target wheel-only lock instead. Locator
fields are not followed, and no wheels are fetched, imported or installed.
A success covers only the pinned artifact set and its base metadata, not
project roots omitted from the lock or a runtime installation. Keep inputs
stable during the audit; this is not a filesystem snapshot. Use `prove`
on the target for a real offline install.

## Real deployments

1. **Collect the target profile.** Run `target` using the Python interpreter you intend to deploy with. Recording the real interpreter (or a representative CI image) is better than guessing the ABI from an OS name.
2. **Prepare an independent lock and wheelhouse.** Resolve and review one exact version per package for that target, including transitive packages and dependencies for any extras in use. Use a trusted artifact source for digests. The source machine may fetch approved wheels with a regular package manager; Wheel Relay itself doesn't resolve new versions, build source archives, or download anything. Use `lock --requirements pinned.txt --output lock.json` for the target-flattened, hashed pip subset, or hand it [the strict JSON format](docs/format.md).
3. **Build and transfer.** `bundle` selects a compatible wheel for each pin using the target's ranked wheel tags. It copies only selected wheels, verifies metadata and hashes, and emits a deterministic manifest. Zip the resulting directory with a normal archive tool if desired; Wheel Relay expects an extracted directory. Keep the separately trusted lock (and optionally the separately trusted target profile) for verification. A bundle's own copy of a lock is not a trust anchor.
4. **Prove on the target.** Run `prove` with the target interpreter and the separate trusted lock. It creates and removes a temporary venv. Use `--smoke-import` for specific application modules if appropriate. A compatible tag or passing `verify` alone is not a runtime claim.
5. **Install.** Run `install` with the same options plus `--venv /new/path` to keep the verified environment. It refuses to overwrite an existing venv. The bundle can be moved; a created venv should not be moved.

### What a pass buys you

| Gate | Evidence | What it does **not** prove |
| --- | --- | --- |
| `bundle` / `verify` | Exact filenames, package versions, compatible tags, SHA-256, no untracked files | Target compatibility at runtime |
| `prove --isolation netns` | Fresh real venv installed with Linux networking isolated, pinned inventory, `pip check` and requested imports | Other targets, external native libraries, or arbitrary application behavior |
| `prove --isolation pip` | The same install with local artifacts and no configured package index | Operating-system-level network isolation |

The hash is not a signature. Use an independently authenticated lock and **trusted package code only**. A network namespace is not a filesystem sandbox. Running imports and starting a Python with installed packages can execute code. A venv is not a container. See [design and boundaries](docs/design.md).

To validate base dependency metadata for a captured target before transferring a bundle, see [target dependency audit](docs/target-dependency-audit.md).

## Development

From the Developer Compatibility DB checkout root:

```sh
cd tools/wheel-relay
python -B -m unittest discover -s tests -v
```

The integration suite exercises the CLI in fresh, synthetic directories. Its netns test explicitly skips where hard isolation is unavailable. Maintainer notes and measured runs are in [verification evidence](docs/verification.md).

- [Protocol and examples](docs/format.md)
- [Design, security model, and scope](docs/design.md)
- [Measured validation and what remains untested](docs/verification.md)
- [MIT license](LICENSE)
