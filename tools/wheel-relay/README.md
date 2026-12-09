# Wheel Relay

**Prove a Python app installs offline before sending it to an offline machine.**

A dependency lock tells you which versions to install. It doesn't tell you whether the artifacts you packed are usable on your actual deployment target. Wheel Relay turns an exact, trusted lock and a local wheelhouse into a movable, content-checked bundle. Its strongest check installs the bundle into a blank environment with networking isolated by the Linux kernel, runs `pip check`, confirms the installed inventory, and writes a receipt.

A motivating case is [uv #15519](https://github.com/astral-sh/uv/issues/15519): artifacts that are prepared on one machine still fail in a different offline environment. Wheel Relay is a separate deployment and verification tool. It does not modify uv or claim to resolve that issue upstream.

## Quick start

Python 3.11+ with pip, venv, and packaging. For a source checkout, Python's bundled pip copy of packaging is a fallback if the public package is not installed. From the Developer Compatibility DB checkout root, change into `tools/wheel-relay` as shown below. A strict proof also requires Linux with working `unshare -Urn` (new user/network namespaces). Use a **new** `demo-run` directory.

```sh
cd tools/wheel-relay
python -m wheel_relay --version  # expected: 0.2.0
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

### Experimental opt-in extras metadata audit

`check-deps --extra-intent trusted-extra-intent.json` checks pinned wheel
metadata under the explicit `metadata-scalar-packaging-26.4-v1` profile. Supply the intent,
trusted lock and saved target marker environment independently of the incoming
bundle. A digest binds approval to reviewed bytes/values; it is not a signature.
Obtain the target digest from a trusted captured target, not from the received bundle.

This opt-in profile requires standalone `packaging==26.4` in the environment
running Wheel Relay. Version and prerelease semantics are part of the profile;
other packaging versions and pip's vendored copy are not interchangeable.
For an isolated auditor environment, provision the approved, hash-pinned
`packaging==26.4` wheel independently. This restriction is not imposed on
normal base auditing, verification, or installation.

The intent is a JSON object with exactly these fields:

- `schema`: integer `1`
- `profile`: `"metadata-scalar-packaging-26.4-v1"`
- `trusted_lock_sha256`: Wheel Relay canonical digest of the normalized trusted lock
- `target_sha256`: Wheel Relay canonical digest of the captured target
- `marker_env_sha256`: Wheel Relay canonical digest of its saved marker document
- `roots`: explicitly reviewed mapping of pinned distribution names to requested extra
  names, for example `{"my-app": ["feature"], "base-only": []}`

Wheel Relay's canonical encoding sorts JSON keys, uses two-space indentation,
ASCII escapes and one trailing newline. Hash that encoding; for the lock use
`wheel_relay.model.digest(wheel_relay.model.lock(data))`.

Every pinned wheel's base metadata is checked, then extras propagate along
active requirements, evaluating each extra independently in its source
distribution. This profile requires each marker comparison to contain one
variable and one literal. For `extra`, only a left-hand variable compared with
`==` or `!=` is supported, with canonical strings rather than numeric version
coercion. Python and implementation version fields use left-hand PEP 440
single-specifier comparisons, not lists. Other fields use exact string equality/inequality and
substring containment only. The mixed platform release/version fields, string
ordering and version containment are unsupported. Unknown extra names, unsupported marker contexts, oversized
metadata/graph work, malformed UTF-8 or encoded-word syntax in structured
core metadata headers, and mismatched evidence fail closed. Ordinary description
text is not parsed as dependency metadata. No wheels are fetched, executed or installed. This mode
does not prove pip behavior or installability. The existing base-only check and
`prove`/`install` behavior are unchanged and do not consume extra intent.
