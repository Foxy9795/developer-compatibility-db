# Verify an offline Spec Kit wheel handoff

A complete, independently trusted, target-specific hash lock and pip’s `--require-hashes` are sufficient to reject a missing wheel or the wrong bytes. Use Wheel Relay only if you also want to check the target and package set before transfer, recheck the unpacked bundle on arrival, or keep a fresh-install receipt.

## Prepare the inputs

Start from the [Spec Kit air-gapped install guide](https://github.github.com/spec-kit/install/air-gapped.html). For this example, use the [v1.5.0 source](https://github.com/github/spec-kit/tree/5e688358d1b016b4ea9ff0c06d463e0a526bdecf) and obtain approved built wheels for your target interpreter, OS and architecture. The test locally built the Spec Kit wheel and used the [upstream audit inputs](https://github.com/github/spec-kit/blob/5e688358d1b016b4ea9ff0c06d463e0a526bdecf/.github/security-audit-requirements.txt) to check selected dependency versions and hashes; that audit file also contains non-runtime packages and is not the target install lock.

Keep the approved wheels in `wheelhouse/` and the complete, flattened `name==version --hash=sha256:...` requirements in a regular `approved-target.txt` file (no URLs, includes or index options). Include all transitive dependencies and dependencies for extras selected on this target. Authenticate the lock separately from the transferred wheelhouse; do not hash received wheels to create their own trust anchor. Prepare a new working directory for each run.

## Install with pip

On the isolated target or a representative disposable Linux environment with networking disabled, set `TARGET_PYTHON` to the absolute path of the actual Python you intend to deploy with, then use a fresh venv. `--no-index` disables index lookups; it is not network isolation. Install trusted code only.

```sh
TARGET_PYTHON=/absolute/path/to/target/python
"$TARGET_PYTHON" -I -m venv spec-kit-check &&
  PIP_CONFIG_FILE=/dev/null spec-kit-check/bin/python -I -m pip \
    --isolated --disable-pip-version-check install --no-index --no-cache-dir \
    --only-binary=:all: --find-links=wheelhouse --require-hashes -r approved-target.txt &&
  PIP_CONFIG_FILE=/dev/null spec-kit-check/bin/python -I -m pip \
    --isolated --disable-pip-version-check check &&
  spec-kit-check/bin/specify --help
```

## Optional: transport and prove with Wheel Relay

Use a trusted installation of [Wheel Relay v0.2.0](https://github.com/Foxy9795/developer-compatibility-db/releases/tag/wheel-relay-v0.2.0). For the target steps below, Wheel Relay must be importable by the actual `TARGET_PYTHON`; do not substitute an unrelated wrapper environment. The target keeps its original profile and sends a copy to the producer over an authenticated channel. Send the reviewed requirements and converted lock to the recipient via an authenticated channel independent of the bundle.

**Target:** Set `TARGET_PYTHON` in this shell even if you skip the pip-only recipe.

```sh
TARGET_PYTHON=/absolute/path/to/target/python
"$TARGET_PYTHON" -I -m wheel_relay target --output target.json
```

**Producer:** Convert the independently trusted requirements, then bundle the approved wheels. Transfer the resulting directory without changing its contents.

```sh
wheel-relay lock --requirements approved-target.txt --output lock.json &&
  wheel-relay bundle --wheelhouse wheelhouse --lock lock.json \
    --target target.json --output spec-kit-bundle
```

**Recipient:** With the unpacked bundle stationary, verify against the independently received lock and the target’s locally saved original `target.json`. Then prove using that same target Python. Netns mode requires working Linux user and network namespaces; it does not fall back to a weaker proof. A network namespace is not a filesystem sandbox.

```sh
"$TARGET_PYTHON" -I -m wheel_relay verify --bundle spec-kit-bundle --trusted-lock lock.json \
    --trusted-target target.json &&
  "$TARGET_PYTHON" -I -m wheel_relay prove --bundle spec-kit-bundle --trusted-lock lock.json \
    --isolation netns --smoke-import specify_cli --receipt spec-kit-proof.json
```

`verify` checks the bundle but does not install it. Wheel Relay 0.2.0’s static `check-deps` stops when a dependency requests an extra (in this test, MCP requested `pyjwt[crypto]`); use target-side `prove` rather than treating static validation as complete. The proof runs a temporary fresh install and imports `specify_cli`; it does not run `specify --help` or leave the venv behind.

## Observed on one target

On Linux x86-64 with CPython 3.12.16, the Spec Kit v1.5.0 wheel and 41 runtime dependencies installed with hash-pinned pip and no network egress. All 42 pins matched; `pip check` and `specify --help` passed. Separately, Wheel Relay verified the same 42 wheels and produced a fresh-install receipt with `network_isolated: true` and a successful `specify_cli` import. Removing the actual `pycparser==3.12` wheel while keeping the trust lock unchanged made Wheel Relay stop before bundling and made pip stop before it installed Spec Kit.

This is a transfer and install check for one configuration, not an official Spec Kit integration, a functional test of its workflows, or evidence of external adoption.
