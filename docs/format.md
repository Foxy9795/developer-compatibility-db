# Bundle protocol (schema 1)

## Independent deployment inputs

- `lock.json`: one exact PEP 440 version for every resolved distribution, and one or more approved SHA-256 hex digest per distribution. Normalized aliases (e.g. `RELAY_app` and `relay-app`) may not occur twice. Direct URLs, ranges, dependent wheels with URL requirements, extras, and requirement markers must be handled before producing a target-specific lock. Pip still checks the installed packages' declared runtime dependencies; a missing chosen optional feature may require a smoke check.
- `target.json`: the selected interpreter's implementation, major/minor version, platform, and the ordered tags it accepts. Capture via `target`; do not synthesize a profile and call it verified.
- Wheelhouse: a flat directory of wheel files. Source archives are ignored, not built.

```json
{
  "schema": 1,
  "packages": [
    {
      "name": "package",
      "version": "1.2.3",
      "sha256": ["0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"]
    }
  ]
}
```

The digest above is a format illustration, not a real package hash.

Existing exact requirements can be translated with `wheel-relay lock --requirements requirements.txt`. Accepted syntax is one exact `name==version` and one or more `--hash=sha256:<digest>` tokens on logical lines. Backslash continuations, comments and blank lines work. Includes, environment markers, extras, URLs and index flags are intentionally rejected. This is not a replacement for lockfile generation.

## Output directory

```text
bundle/
  lock.json
  manifest.json
  target.json
  wheels/
    package-1.2.3-py3-none-any.whl
```

Digest inputs are canonical ASCII JSON (JSON key ordering, two-space indent, and a single final newline). Bundle manifests contain the digests for lock and target, plus one entry per package: package name, exact version, relative wheel filename, size in bytes, and SHA-256. No timestamp or absolute location participates in the bundle identity. The runner checks any separately supplied target profile in `verify`; `prove` independently checks actual interpreter compatibility.

A receipt contains the manifest digest, capture of the actual interpreter profile digest, Python version, isolation mode, inventory, smoke imports and `pip_check`. It is a local record of a verification run, not an externally signed attestation. Bad checks exit 1 and produce no success receipt; malformed command-line usage exits 2. For a pip install failure, the resolver's last diagnostic text is reported inline with terminal control characters escaped.

## Troubleshooting

- **No target-compatible wheel**: verify that you exported from the deployment interpreter. Bring the correct wheel and its independently pinned hash. If no wheel exists, produce a reviewed wheel on a compatible build machine and update the approved lock first.
- **Target-compatible hash not in lock**: fetch the approved artifact or use the normal approval process for a different exact binary. Don't replace a trusted lock just to make a receipt green.
- **Untracked file or changed byte**: rebuild or retransmit the bundle. Don't use a modified copy.
- **Missing dependency during prove**: the package list omitted part of the target-specific closure. Resolve the full closure and add all approved pins; `verify` doesn't execute pip and cannot establish this by itself.
- **No user namespaces**: prove on a Linux target where hard isolation is available, or choose the explicitly weaker `pip` mode on a machine or VM you independently disconnected.
