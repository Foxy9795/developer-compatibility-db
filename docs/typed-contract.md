# Typed configuration and drift gate

Run this before promotion or startup to catch a typo, a missing setting, an invalid port, or settings that exist in staging but not production. The tool reads only sources you explicitly name. It does not contact services, expand dotenv variables, validate credentials, or print file paths, values, or the contract's accepted values.

```sh
python envcheck.py typed examples/typed-policy.json --env staging=examples/typed-staging.env.example --env production=examples/typed-production.env.example --extras error --drift error --format json
python envcheck.py typed examples/typed-policy.json --env staging=examples/typed-staging.env.example --env production=examples/typed-broken.env.example --extras error --drift error --format json
```

The first command exits 0. The second exits 1 and reports the misspelled and missing token keys, invalid mode, out-of-range port, invalid boolean, and presence drift; none of their values appears in the report. Both commands use synthetic files.

## Define the contract

JSON policy version 1 has a `version` integer and a nonempty `keys` object. Names are case-sensitive ASCII dotenv identifiers. Every rule can set `required` (default true) and `allow_empty` (default false). Optional keys are checked whenever present. An allowed empty value bypasses other constraints.

| Type | Accepted values |
| --- | --- |
| `string` (default) | Nonempty text unless explicitly allowed empty |
| `integer` | Canonical signed base-10 integers, no prefix, leading zero, plus sign, or decimal point |
| `number` | Finite signed base-10 decimals, optionally with exponent; no NaN or Infinity |
| `boolean` | Lowercase `true` or `false` |
| `enum` | One of the unique nonempty strings in `choices` |

Numeric rules can specify inclusive JSON `min`/`max` thresholds. Enum choices are appropriate for public settings like deployment mode; never store actual credentials in a policy. Dotenv supports UTF-8, BOM, comments, and single-line assignments as in legacy mode. Typed mode strips outer quotes and recognizes escaped newline, return, tab, backslash and double quote inside a double-quoted value. Other escapes remain literal. It does not interpret shell commands, references, or multiline statements. If a deployment loader uses different rules, validate what the app will actually inherit using `--process release`.

Use repeatable `--env NAME=PATH` to pass named snapshots, or `--process NAME` to explicitly opt in to the process environment. Reporting undeclared process key names requires an explicit `--prefix APP_`. Process mode does not fetch unrelated values. The usual Windows uppercase normalization of inherited environment names still applies.

## Gate releases

- `--extras` ignores undeclared names by default; set it to `warn` or `error`.
- `--drift warn` (default) reports declared keys present in some valid sources but absent in others. Use `--drift error` to block or `ignore` to suppress. Intentional differences in values do not constitute drift, and the tool never hashes them.
- Exit `0`: every valid input matched, with possible warnings. Exit `1`: policy mismatch or fatal drift. Exit `2`: malformed input or invalid CLI usage.
- JSON schema version 2 has `status`, per-source `sources`, key-level `issues`, and `presence_drift`. Input errors are explicit; a malformed environment is not treated like a valid empty configuration.
- Reports reveal names, labels, and line numbers. Choose non-sensitive labels and review the output before sharing.

Each input is limited to 4 MiB, with a maximum of 24 sources and 2,048 policy keys. Continue to test service connectivity and authentication separately.
