#!/usr/bin/env python3
"""Check dotenv contracts without printing or expanding environment values."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import sys
from typing import Mapping

KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z", re.ASCII)
ASSIGN = re.compile(r"^[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*")
PREFIX = re.compile(r"[A-Za-z_][A-Za-z0-9_]*_\Z", re.ASCII)


@dataclass(frozen=True)
class Issue:
    code: str
    severity: str
    source: str
    key: str | None = None
    line: int | None = None
    first_line: int | None = None


@dataclass(frozen=True)
class Entry:
    line: int
    nonempty: bool


def value_shape(tail: str) -> bool | None:
    """Return nonemptiness, or None for unsupported malformed quoting."""
    if not tail or tail.startswith("#"):
        return False
    if tail[0] not in "'\"":
        # A # inside an unquoted token is literal.
        return bool(re.split(r"[ \t]+#", tail, maxsplit=1)[0].strip(" \t"))
    quote = tail[0]
    escaped = False
    for index in range(1, len(tail)):
        char = tail[index]
        if escaped:
            escaped = False
        elif char == "\\" and quote == '"':
            escaped = True
        elif char == quote:
            after = tail[index + 1 :].strip(" \t")
            if after and not after.startswith("#"):
                return None
            return index > 1
    return None


def parse_file(text: str, label: str) -> tuple[dict[str, Entry], list[Issue]]:
    entries: dict[str, Entry] = {}
    issues: list[Issue] = []
    for line_number, raw in enumerate(text.split("\n"), 1):
        line = raw.removesuffix("\r")
        if not line.strip(" \t") or line.lstrip(" \t").startswith("#"):
            continue
        match = ASSIGN.match(line)
        if not match:
            issues.append(Issue("syntax", "error", label, line=line_number))
            continue
        key = match[1]
        nonempty = value_shape(line[match.end() :])
        if nonempty is None:
            issues.append(Issue("syntax", "error", label, line=line_number))
            continue
        if key in entries:
            issues.append(Issue("duplicate", "error", label, key, line_number, entries[key].line))
            continue
        entries[key] = Entry(line_number, nonempty)
    return entries, issues


def read_file(path: Path, label: str) -> tuple[dict[str, Entry], list[Issue]]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeError:
        return {}, [Issue("encoding", "error", label)]
    except (OSError, ValueError):
        return {}, [Issue("unreadable", "error", label)]
    return parse_file(text, label)


def compare(
    expected: Mapping[str, Entry],
    actual: Mapping[str, Entry],
    *,
    source: str,
    require_nonempty: bool,
    extra_policy: str,
    prefix: str | None = None,
) -> list[Issue]:
    issues = [Issue("missing", "error", source, key) for key in sorted(expected.keys() - actual.keys())]
    if require_nonempty:
        issues.extend(
            Issue("empty", "error", source, key, actual[key].line or None)
            for key in sorted(expected.keys() & actual.keys())
            if not actual[key].nonempty
        )
    if extra_policy != "ignore":
        severity = "error" if extra_policy == "error" else "warning"
        issues.extend(
            Issue("undeclared", severity, source, key, actual[key].line or None)
            for key in sorted(actual.keys() - expected.keys())
            if prefix is None or key.startswith(prefix)
        )
    return issues


def describe(issue: Issue) -> str:
    location = issue.source + (f":{issue.line}" if issue.line is not None else "")
    key = issue.key
    descriptions = {
        "syntax": "expected KEY=VALUE with a supported single-line value",
        "unreadable": "could not read the requested file",
        "encoding": "file is not valid UTF-8",
        "duplicate": f"{key} is declared again (first declaration: line {issue.first_line})",
        "missing": f"{key} is required by the contract but is missing",
        "empty": f"{key} is declared but empty",
        "undeclared": f"{key} is not declared in the contract",
        "empty-contract": "no keys declared; add at least one expected key",
    }
    return f"{issue.severity.upper()} {location}: {descriptions[issue.code]}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare a declared set of dotenv keys with an explicit file or process environment.",
        allow_abbrev=False,
    )
    parser.add_argument("contract", type=Path, help="versioned dotenv example (values are ignored)")
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--dotenv", type=Path, help="actual dotenv file to inspect")
    selector.add_argument("--process", action="store_true", help="inspect inherited environment")
    parser.add_argument("--require-nonempty", action="store_true", help="fail if an expected key is empty")
    parser.add_argument("--extras", choices=("ignore", "warn", "error"), help="policy for undeclared keys")
    parser.add_argument("--prefix", help="only report undeclared keys with this prefix, e.g. MYAPP_")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="report format")
    args = parser.parse_args(argv)
    if args.prefix and not PREFIX.fullmatch(args.prefix):
        parser.error("--prefix must be an identifier prefix ending in _")
    extra_policy = args.extras or ("ignore" if args.process else "warn")
    if args.process and extra_policy != "ignore" and not args.prefix:
        parser.error("--process requires --prefix when reporting undeclared variables")

    expected, issues = read_file(args.contract, "contract")
    if not expected and not issues:
        issues.append(Issue("empty-contract", "error", "contract"))
    source = "process" if args.process else "dotenv"
    if args.process:
        # Do not fetch unrelated environment values even in strict mode.
        names = os.environ.keys() if extra_policy != "ignore" else expected.keys()
        observed = {
            key: Entry(0, bool(os.environ.get(key)) if args.require_nonempty and key in expected else True)
            for key in names
            if KEY.fullmatch(key) and key in os.environ
        }
    else:
        observed, parse_issues = read_file(args.dotenv, source)
        issues.extend(parse_issues)

    if issues:
        code = 2
    else:
        issues.extend(compare(
            expected, observed, source=source, require_nonempty=args.require_nonempty,
            extra_policy=extra_policy, prefix=args.prefix,
        ))
        code = int(any(issue.severity == "error" for issue in issues))

    if args.format == "json":
        print(json.dumps({"schema_version": 1, "status": ("match", "mismatch", "invalid")[code],
                          "issues": [asdict(issue) for issue in issues]}, indent=2))
    else:
        for issue in issues:
            print(describe(issue))
        status = ("Contract matched.", "Contract mismatch.", "Input error; comparison not run.")[code]
        print(status)
    return code


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "typed":
        import envcheck_typed

        sys.exit(envcheck_typed.main(sys.argv[2:], sys.modules[__name__]))
    sys.exit(main())
