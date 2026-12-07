# API Breakcheck

An offline release gate that compares the last release's OpenAPI JSON with the candidate. See which endpoint and field could break existing callers before deploying. No dependencies, network calls, credentials, or running API required.

## Try it

Requires Python 3.10 or later.

```sh
python api_breakcheck.py examples/before.json examples/additive.json
python api_breakcheck.py examples/before.json examples/breaking.json
python api_breakcheck.py previous-release.json candidate.json --format json
```

The first example adds an optional parameter, accepts another request value, and emits fewer possible enum values. The second example adds requirements, removes an accepted request value, and weakens the response. In CI, compare with your actual published contract, not another file generated from the current branch.

| Exit | Meaning |
| --- | --- |
| 0 | No blocking finding within supported scope; not a compatibility guarantee |
| 1 | Breaking change or change requiring human review |
| 2 | Invalid input, unsupported construct, or CLI usage error; no verdict |

JSON contains a `status` of `pass`, `blocked`, or `unsupported` and an `issues` array. Issues have a location, rule, detail, and severity: `breaking` or `review`. Both block the gate. A changed operation ID, security definition, effective server or authentication setting, removed optional output field, and changed set of status codes are examples of review findings.

## What is checked

- OpenAPI **3.0.x JSON** (not YAML or 3.1), literal operation paths and methods, inherited path parameters and overrides, parameter requiredness and serialization, and request body requiredness.
- Exact media types and HTTP status codes. Requests must still accept previous inputs; responses must still fit previous client expectations. Type, format, nullable, scalar enum, basic bounds, unique arrays, nested properties/items, required fields, and boolean additional-properties rules are compared conservatively. Input defaults on matched schemas are reviewed.
- Local object JSON Pointer refs are resolved. External/cyclic or deeply chained refs, composition, unsupported schema keywords such as pattern and exclusive limits, media ranges and parameters, response headers/links, ranged or default statuses, and callback objects report exit 2 where encountered instead of passing.
- This does **not** validate all OpenAPI requirements or prove full schema inclusion. It does not assess actual API behavior, perform semantic auth equivalence, interpret vendor extensions, inspect unused schemas, implement content negotiation, or check real integrations. Equivalent rewrites can conservatively block. Run full spec validation and consumer tests separately. Limit: 8 MiB per input file.

See the official [OpenAPI 3.0.3 specification](https://spec.openapis.org/oas/v3.0.3) for path inheritance, parameter semantics, and Schema Objects.

```sh
python -m unittest discover -s tests -v
```

[MIT license](LICENSE).
