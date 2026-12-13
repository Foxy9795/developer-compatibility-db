# API Breakcheck

An offline release gate for comparing the last shipped OpenAPI contract with a release candidate. It finds compatibility changes, explains what old consumers could lose, and produces auditable evidence for a release decision. No server, credentials, dependencies, or network calls.

## Quick start

Requires Python 3.10+. Clone the repository; no package installation is required.
From the repository root, enter the tool directory before running the examples.
Keep both Python modules together.
The two blocking examples intentionally exit 1. Run them separately if your
shell stops on a nonzero status.

```sh
cd tools/api-breakcheck
python api_breakcheck.py examples/before.json examples/additive.json
python api_breakcheck.py examples/before.json examples/breaking.json
python api_breakcheck.py examples/fallback-before.json examples/fallback-shadowed.json --format markdown
```

- **Additive:** accepts another request input and adds an optional parameter without weakening the documented output.
- **Breaking:** adds a required parameter and body, removes an accepted request value, and weakens response guarantees.
- **Fallback shadowing:** a new exact `202` response overrides `2XX` and loses a required header and body field. Both regressions are visible, not just the added status.

## Make it a release gate

1. Save your **previously shipped** OpenAPI 3.0 JSON artifact as the baseline, and generate the candidate JSON.
2. Run `python api_breakcheck.py previous.json candidate.json --format json` in CI. Archive stdout as release evidence. Use `--format markdown` to attach a human-readable checklist to the release. Output includes file hashes, stable finding IDs, and open/approved findings.
3. Fix open findings, use a new API version, or record a reviewed exception for intentionally approved changes.

| Exit | Meaning |
| --- | --- |
| 0 | No open findings within scope; may include reviewed exceptions |
| 1 | At least one breaking or review finding remains open |
| 2 | Invalid/unsupported input or policy; no verdict |

### Explicit exceptions

The tool never assumes approvals. Run once without a policy to get a JSON report, then create a separate policy file in your reviewed release workflow:

```json
{
  "report_version": 1,
  "baseline_sha256": "<baseline_sha256 from report>",
  "candidate_sha256": "<candidate_sha256 from report>",
  "approvals": [{"id": "<id from an issue>", "reason": "Integration owners approved the documented migration."}]
}
```

Run `python api_breakcheck.py previous.json candidate.json --format json --policy reviewed.json`. Partial approvals leave other findings open. A changed byte, unknown/duplicate finding, or blank reason invalidates the policy. Approval does not disable unsupported-input checks. Approval files are not signed, so protect their review and provenance in your release process; never accept an approval file from an untrusted branch.

## Coverage

- OpenAPI **3.0.x JSON**, not YAML/3.1. Matches literal route and verb; checks inherited parameters, operation overrides, requiredness, parameter serialization and request body requirements.
- Checks exact media types, response headers and effective response selection (`201` overrides `2XX`, which overrides `default`). Added or removed selectors require review. Response header names are case-insensitive, and a `Content-Type` header definition is ignored in favor of response content. Checks simple schema-backed headers, not content-based headers.
- Requests must still accept previously valid inputs; responses must fit previous client expectations. Supported schema rules include type, format, nullable, scalar enums, basic bounds, unique arrays, nested properties and items, required fields, and boolean additional-properties. Matched request schema defaults are reviewed. Effective auth, scheme definitions, server URLs and operation IDs are compared for change, not analyzed for equivalence.
- Resolves local object JSON Pointer references without network access. External/cyclic/deep references, unsupported schema constructs such as composition or patterns, media ranges or parameters, response links, and callbacks return exit 2 where encountered rather than passing. Unused schema components, vendor extensions, examples, live service behavior, undocumented constraints and actual authorization behavior are outside scope. This is not a full OpenAPI validator or compatibility proof: equivalent rewrites can still block. Validate specs and test actual consumers separately.
- Inputs are read only. Spec limit 8 MiB each; policy limit 1 MiB. Reports may contain your internal route and field names. Outer review should store them only where appropriate.

Rules follow the official [OpenAPI 3.0.3 specification](https://spec.openapis.org/oas/v3.0.3).

```sh
python -m unittest discover -s tests -v
```

[MIT license](LICENSE).
