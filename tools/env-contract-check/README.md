# Env Contract Check

Catch the missing `APP_TOKEN` that makes a fresh checkout fail, or the misspelled `APP_P0RT` that silently falls back to a default. Compare the **names** of expected environment variables against one explicit dotenv file or the running shell. No dependencies, uploads, config execution, or secret values in reports.

## Typed policies and multi-environment drift

Use the typed mode to prevent misconfigured releases, not just missing keys. Define required or optional keys, strict types, range and enum checks in one JSON policy. Check named staging and production snapshots together and get an actionable, value-free report. A ready-to-run passing and failing comparison are in the [typed contract guide](docs/typed-contract.md).

## Try it

Requires Python 3.10 or newer. No installation beyond cloning this repository.

```sh
python envcheck.py examples/contract.env.example --dotenv examples/working.env.example --require-nonempty
python envcheck.py examples/contract.env.example --dotenv examples/broken.env.example --require-nonempty --extras error
```

The second command reports errors for the missing `APP_TOKEN`, the empty `APP_PORT`, and the undeclared `APP_P0RT`. It does not echo any value or file path.

## Use in your project

1. Commit a **values-safe** `.env.example` with one expected key per line. Blank placeholders are fine. Do not commit actual secrets.
2. Run against the actual file explicitly before launching your app:
   ```sh
   python envcheck.py .env.example --dotenv .env.local --require-nonempty
   ```
3. Validate an inherited process environment in CI:
   ```sh
   python envcheck.py .env.example --process --require-nonempty --format json
   ```
   To report only unrecognized names in your application's namespace, add `--extras error --prefix APP_`.

| Exit | Meaning |
| --- | --- |
| 0 | Match; extra keys may produce warnings |
| 1 | Contract mismatch: missing, empty when required, or extra in strict mode |
| 2 | Invalid input: unsupported syntax, duplicate key, empty contract, unreadable file, or CLI usage error |

- File mode warns on undeclared keys by default; process mode ignores extra names by default. Set `--extras ignore\|warn\|error` to override. In process mode, warning about or rejecting extras requires an explicit prefix ending in `_`.
- All contract keys are required. Contract **values** are never compared. In `--require-nonempty` mode empty assignments, empty quotes and comment-only assignments fail for declared keys. Quoted whitespace is not empty. Names are compared as provided; Windows already normalizes inherited environment names to uppercase.
- Files accept UTF-8 with optional BOM, CRLF/LF, blank lines, comments, optional `export`, whitespace around `=`, and single-line quoted/unquoted values. Whitespace before `#` starts a comment in unquoted values; a leading `#` is also a comment. Double-quoted backslash escapes are recognized when locating the end quote. A single-quoted value is literal.
- This is a key/shape check, **not an environment loader**. It doesn't expand variables, evaluate shell syntax, load fallback files, support multiline quoted values, recognize optional keys, or verify that credentials are valid. If your loader expands a right-hand side to an empty string, file mode cannot observe that; check the inherited environment instead. Diagnostics may reveal names and line numbers, so review those before sharing. Input files are read whole; use ordinary configuration-sized files.
- `--format json` reports a schema version, status and issue objects. For command-line usage errors, argparse writes ordinary usage text to stderr.

## Test

```sh
python -m unittest discover -s tests -v
```

The tests use synthetic values only and exercise the real CLI. MIT licensed.
