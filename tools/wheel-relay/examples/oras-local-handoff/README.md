# Registry-free Wheel Relay delivery using ORAS Go

This example uses the ORAS **Go library** v3.1.0, not the ORAS CLI.
Tested on Linux with Go 1.27.3, CPython 3.12.16 and Bash. It demonstrates
the difference between delivering an intact bundle and verifying that
the bundle contains its active declared dependencies.

## Online preparation (once, before disconnecting)

Run the following from this example directory on a trusted connected machine
with Go 1.27.3, Python, and curl. Use a fresh directory for dependency wheels:

    mkdir tool-wheels
    curl --fail --silent --show-error --location --output tool-wheels/wheel_relay-0.2.0-py3-none-any.whl \
      https://github.com/Foxy9795/developer-compatibility-db/releases/download/wheel-relay-v0.2.0/wheel_relay-0.2.0-py3-none-any.whl
    curl --fail --silent --show-error --location --output tool-wheels/packaging-26.4-py3-none-any.whl \
      https://files.pythonhosted.org/packages/ba/7b/5504f91c9c2733f693d7759e50ede5d27119d4da7e5836c46d3b5ff81d56/packaging-26.4-py3-none-any.whl
    sha256sum --check <<'SUMS'
    420a055a7ed58ab849a5f836f8042b38d2fc3d8d4cd9d2ac6641a80518b178b5  tool-wheels/wheel_relay-0.2.0-py3-none-any.whl
    81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2  tool-wheels/packaging-26.4-py3-none-any.whl
    SUMS
    GOTOOLCHAIN=local go mod download
    GOTOOLCHAIN=local go mod verify

The hashes are taken from the [Wheel Relay GitHub release assets](https://github.com/Foxy9795/developer-compatibility-db/releases/expanded_assets/wheel-relay-v0.2.0)
and [packaging 26.4 PyPI release metadata](https://pypi.org/pypi/packaging/26.4/json).
The Go dependencies are pinned in `go.mod` and `go.sum`. For a separate
disconnected host, transfer the trusted wheel inputs and preloaded Go module
cache as well as the sources; use `GOMODCACHE` if the cache is relocated.

## Offline demonstration (no registry)

Use a fresh scratch copy of these example sources, not a working tree.
Set `RELAY_WHEELS` to the prepared local wheel directory. No command
below queries an index or registry, and the two synthetic fixture wheels
are not installed.

    set -eu
    : "${RELAY_WHEELS:?Set this to the prepared local wheel directory}"
    export GOPROXY=off GOSUMDB=off GOTOOLCHAIN=local
    go build -buildvcs=false -mod=readonly -o local-oci-handoff .
    python3 -m venv env
    env/bin/python -m pip --isolated --disable-pip-version-check install --no-index --no-cache-dir --require-hashes --find-links "$RELAY_WHEELS" -r tool.requirements
    python3 fixture.py
    relay=env/bin/wheel-relay
    "$relay" target --output target.json
    "$relay" marker-env --output markers.json
    for case in complete incomplete; do
      "$relay" lock --requirements "$case.requirements" --output "$case.lock.json"
      "$relay" bundle --wheelhouse wheelhouse --lock "$case.lock.json" --target target.json --output "$case.bundle.zip"
    done
    bash check.sh

The ".zip" suffix in the inner test name is not a file format: this Wheel
Relay version emits a directory. The harness places allowlisted files from
each directory in a tar layer. The ORAS client packs an OCI manifest in a
sender layout, copies it to a separate receiver layout, verifies the
graph, and retrieves the layer. The fresh extraction uses only the exact
synthetic member names. This is deliberately a fixture-specific reader,
not arbitrary archive extraction or a production integration.

A complete producer supplies both synthetic wheels. The deliberately
incomplete producer supplies just one, and honestly builds a corresponding
one-entry trusted lock: this is not data loss in transport. In both cases
the local ORAS graph passes and the received tar matches the original.
Wheel Relay verify also passes both individually valid locked bundles.
The distinct check-deps command passes the complete bundle with one active
base dependency edge and runtime_proven:false, but rejects the incomplete
one with exit 1. This checks declared base metadata, not runtime imports,
extras, installation success, authorization, or artifact signatures.
In real use obtain the trusted lock/target/marker evidence independently
of the transported artifact, from an authorized producer.
