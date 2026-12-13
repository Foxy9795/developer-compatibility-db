# Verify a Python wheel handoff before installing

Use this when the receiving interpreter cannot resolve packages from an
index. Keep the wheel archive separate from the reviewed lock and target
records. Wheel Relay checks them, but does not authenticate their source,
resolve dependencies, or certify that a package is safe.

## Run a two-wheel rehearsal

From the Wheel Relay source directory, using a fresh virtual environment
with published Wheel Relay 0.3.1 or an approved local 0.3.2 candidate
installed, create a new scratch directory:

    mkdir relay-handoff
    python examples/make_demo.py relay-handoff/source
    wheel-relay target --output relay-handoff/target.json
    wheel-relay marker-env > relay-handoff/markers.json
    wheel-relay bundle --wheelhouse relay-handoff/source/wheelhouse --lock relay-handoff/source/trusted-lock.json --target relay-handoff/target.json --output relay-handoff/bundle
    mv relay-handoff/bundle "relay-handoff/received bundle"
    wheel-relay verify --bundle "relay-handoff/received bundle" --trusted-lock relay-handoff/source/trusted-lock.json --trusted-target relay-handoff/target.json
    wheel-relay check-deps --bundle "relay-handoff/received bundle" --trusted-lock relay-handoff/source/trusted-lock.json --marker-env relay-handoff/markers.json

Expect a clean two-wheel transfer check, then status pass and
runtime_proven false from the dependency audit. In a real handoff, capture
the target and marker environment **on the receiving interpreter**; an
x86_64 Linux resolver won't evaluate Windows-only dependency markers
using Windows values. check-deps is a base-metadata audit. It does not
match a separately supplied --trusted-target; do the verify step first.

On matching Linux with a working user/network namespace, prove it:

    wheel-relay prove --bundle "relay-handoff/received bundle" --trusted-lock relay-handoff/source/trusted-lock.json --smoke-import relay_demo_app --receipt relay-handoff/proof.json

Expected: fresh install, network_isolated true, pip_check pass and successful
smoke import. A valid foreign bundle can pass verify but cannot be proven
on a mismatched current Python/target. Move proof to the destination or a
matching native runner rather than stretching supported tags. The weaker
--isolation pip mode does not block network access at the kernel. Use only
trusted package code; a network namespace is not filesystem isolation.

## Induce one failure

Use a disposable copy and leave the independent records unchanged:

    cp -r "relay-handoff/received bundle" relay-handoff/incomplete
    rm relay-handoff/incomplete/wheels/relay_demo_dep-1.0-py3-none-any.whl
    wheel-relay verify --bundle relay-handoff/incomplete --trusted-lock relay-handoff/source/trusted-lock.json --trusted-target relay-handoff/target.json

Expected: exit 1 and a Missing wheel diagnostic. Restore/rebuild from the
approved wheel sources. Do not edit the trusted record or internal manifest
to make a package pass. Native pip with --no-index and --require-hashes
also rejects an absent or changed required wheel. It doesn't read the
Relay manifest, external target record or marker receipt.

## Read the machine evidence

Version 0.3.1 writes a runtime proof receipt but does not accept
verify --json. Version 0.3.2 adds that flag without changing which
bundle checks pass. Check wheel-relay --version and verify --help before
using it; don't install an unpublished version from quoted examples.
On the candidate only, append --json to the positive verify command and
redirect stdout to a new file outside the bundle. Successful schema 1 output
includes status=pass, scope=bundle-verification, wheel count, manifest and
target SHA-256, two trust-match flags, and runtime_proven=false. If either
trusted argument was omitted the corresponding flag is false, not attested.
Digest hashes represent canonical JSON values, not the hash of arbitrary
whitespace. Verify's digest is not a signature or independent expected
manifest comparator: if your process keeps a trusted digest from the sender,
compare it separately. Failed checks exit nonzero, provide a diagnostic on
stderr and emit no success JSON. Keep dependency audit and native install
proof as separate checks.

## Gate on current process success

The example below is for an installed candidate that supports `verify --json`.
From the Wheel Relay source directory, set `MANIFEST_SHA` and `TARGET_SHA`
from independently approved handoff records; do not take expected digests
from the received bundle or current stdout. These are SHA-256 digests of
canonical JSON values. Then run:

    python examples/receipt-consumer/receipt_consumer.py \
      --bundle "relay-handoff/received bundle" \
      --trusted-lock relay-handoff/source/trusted-lock.json \
      --trusted-target relay-handoff/target.json \
      --expected-manifest "$MANIFEST_SHA" --expected-target "$TARGET_SHA"

Exit 0 emits a single approved transfer receipt; exit 1 emits no accepted
stdout. This consumer captures the current verify process and checks exit
status, schema 1, scope, both independent match flags and both digests.
It does not publish results, authorize installation, or claim runtime proof.
In CI, give each invocation a fresh destination and publish only when it
succeeds; do not publish an old result from an unconditional post-job step.

The included tests use sanitized, synthetic captures. Run them with:

    python -B -m unittest discover -s examples/receipt-consumer -v

For a same-target hash-locked installation without a separate inventory or
receipt requirement, native pip and an application smoke test may be enough.
