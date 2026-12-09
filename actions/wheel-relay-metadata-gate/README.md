# Reusable Wheel Relay metadata gate (private review)

A composite action for consumers who already have an **unpacked, stationary** bundle and independently trusted lock, deployment target, and target-bound marker receipts. This checks a received bundle, unlike the repository's installed-package release CI or its publisher example that creates one. It verifies the bundle against the caller's lock and target before checking active declared base dependencies.

The caller prepares four inputs (bundle plus three JSON files) and separately prepares a verifier wheel directory with the exact [GitHub release wheel](https://github.com/Foxy9795/developer-compatibility-db/releases/tag/wheel-relay-v0.2.0) and [PyPI packaging 26.4 wheel](https://pypi.org/project/packaging/26.4/#files). SHA-256 checks are pinned inside the helper and checked on private copies before installation. Use Python 3.11+ with venv/ensurepip, Bash and a trusted POSIX runner; only Linux tested here. No bundled workload wheels are installed or executed. The action does not obtain data, download executables, access a package index, use GitHub credentials, upload outputs, or mutate GitHub state. The only installed packages are the pinned verifier and its dependency in a temporary environment. No network isolation is asserted.

In an existing caller job **after** obtaining independently authenticated inputs, use this step (replace the placeholder with a reviewed immutable commit if approved for publication; the example is currently private):

```yaml
# Declare permissions: {} in the job or workflow if other steps need none.
- uses: Foxy9795/developer-compatibility-db/actions/wheel-relay-metadata-gate@<reviewed-commit-sha>
  with:
    bundle: incoming/bundle
    trusted-lock: approved/lock.json
    trusted-target: approved/target.json
    marker-env: approved/markers.json
    verifier-wheels: approved/verifier
```

The action cannot set the caller's permissions. Grant separate preparation steps only the permissions they need; no secrets or special permissions are needed by this gate. Do not derive approval inputs from the received bundle or an untrusted pull request. The caller is responsible for independent provenance and keeping inputs stationary. Output is the audit JSON on stdout after structural verification; diagnostics may include local filenames or package identifiers, so keep sensitive logs private. Exit nonzero fails the step. A pass is **not** installability, runtime imports, extras, provenance of the producer, or a target deployment test.

Local entry point:

```sh
bash check.sh incoming/bundle approved/lock.json approved/target.json approved/markers.json approved/verifier
```

For the synthetic smoke test, use the pinned 0.2.0 example generator from [the release source](https://github.com/Foxy9795/developer-compatibility-db/blob/8b36922a73731208a07dd074ff0c59f042e5eb5e/tools/wheel-relay/examples/make_demo.py) and point the smoke test at an independently verified installed Wheel Relay 0.2.0 executable. The generator makes synthetic fixture wheels; they are never installed. Run `bash smoke-local.sh /path/to/wheel-relay /path/to/make_demo.py /path/to/verifier-wheels`.
