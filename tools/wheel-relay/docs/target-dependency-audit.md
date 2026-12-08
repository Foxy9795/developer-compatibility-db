# Catch incomplete offline Python bundles before transfer

Wheel tags and hashes identify the artifacts you have, not the dependency edges you may have missed. With a Linux download runner and a disconnected Windows workstation, a Windows-only dependency can be absent even though the Linux-run `pip download` succeeds and the bundle passes `wheel-relay verify`.

On the target interpreter (or a representative runner with the same Python and marker values):

```sh
wheel-relay target --output target.json
wheel-relay marker-env --output markers.json
```

Transfer these two files to the preparation machine over your normal trusted channel. The marker file can contain OS and kernel version details; review it before sharing. A matching digest binds the marker document to the bundle profile but is not a signature or independent attestation.

After preparing the reviewed, exact hashed lock and local wheelhouse:

```sh
wheel-relay bundle --wheelhouse ./wheels --lock ./trusted-lock.json \
  --target ./target.json --output ./bundle
wheel-relay check-deps --bundle ./bundle --trusted-lock ./trusted-lock.json \
  --marker-env ./markers.json
```

The audit verifies the bundle against the separate lock first, evaluates base `Requires-Dist` markers against the captured target values (never the build host), then checks active dependency versions and `Requires-Python`. A pass only means the **base wheel metadata** is internally satisfiable by these pins; the output explicitly sets `runtime_proven: false`. Requirements for extras are outside the base scope, and active requirements that themselves specify extras are refused. Continue to use target-side `prove` for a real install, import checks and the actual workload. This is not a resolver, a replacement for uv, or a Windows runtime test.

## Evidence and plausible downstream pilot

[pip #12466](https://github.com/pypa/pip/issues/12466) describes a real `jupyter_core` download involving Windows-only `pywin32`; [pip #11664](https://github.com/pypa/pip/issues/11664) covers the broader host-versus-target marker behavior. A plausible first user is a Jupyter deployment packager preparing disconnected Windows CPython workstations from Linux CI. Pilot with their own trusted wheelhouse in staging, not an endorsement from Project Jupyter or the issue reporter.

In a network-free fixture, pip 26.2.2 with explicit Windows tags downloaded only the root wheel but uv 0.13.9 targeting Windows included the second wheel. Use uv to resolve where possible; this audit independently checks the final shipped bytes and lock after the resolver and copy steps. The checked bundle rejects the one-wheel fixture and accepts a hash-valid bundle containing both wheels. The commands for the comparison are in [the standalone benchmark](../examples/compare_target_markers.sh).
