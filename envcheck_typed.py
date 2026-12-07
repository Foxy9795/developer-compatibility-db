"""Versioned typed contract validation; reports contain no observed values."""
from __future__ import annotations

import argparse
import json
from decimal import Decimal, InvalidOperation
import os
from pathlib import Path
import re
from typing import NamedTuple

MAX_INPUT = 4 * 1024 * 1024
MAX_KEYS = 2048
MAX_SOURCES = 24
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}\Z")
INTEGER = re.compile(r"-?(?:0|[1-9][0-9]{0,254})\Z")
DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\Z")
TYPES = {"string", "integer", "number", "boolean", "enum"}


class Invalid(Exception):
    """Invalid data expressed as a safe fixed diagnostic code."""


class Rule(NamedTuple):
    kind: str
    required: bool
    allow_empty: bool
    minimum: int | float | None
    maximum: int | float | None
    choices: frozenset[str]


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise Invalid("duplicate-json-key")
        result[key] = value
    return result


def reject_constant(_):
    raise Invalid("invalid-json-number")


def read_text(path):
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(MAX_INPUT + 1)
        if len(data) > MAX_INPUT:
            raise Invalid("input-too-large")
        return data.decode("utf-8-sig")
    except (OSError, ValueError, UnicodeError):
        raise Invalid("unreadable-or-not-utf8") from None


def parse_policy(path, key_pattern):
    try:
        document = json.loads(read_text(path), object_pairs_hook=unique, parse_constant=reject_constant, parse_float=Decimal)
    except (ValueError, RecursionError):
        raise Invalid("policy-invalid-json") from None
    if (not isinstance(document, dict) or set(document) != {"version", "keys"}
            or type(document["version"]) is not int or document["version"] != 1):
        raise Invalid("policy-unsupported-structure")
    keys = document["keys"]
    if not isinstance(keys, dict) or not 1 <= len(keys) <= MAX_KEYS:
        raise Invalid("policy-invalid-key-count")
    rules = {}
    for key, rule in keys.items():
        if not key_pattern.fullmatch(key) or not isinstance(rule, dict):
            raise Invalid("policy-invalid-key")
        if set(rule) - {"type", "required", "allow_empty", "min", "max", "choices"}:
            raise Invalid("policy-unknown-rule-field")
        kind = rule.get("type", "string")
        if not isinstance(kind, str) or kind not in TYPES:
            raise Invalid("policy-unknown-type")
        required = rule.get("required", True)
        allow_empty = rule.get("allow_empty", False)
        if type(required) is not bool or type(allow_empty) is not bool:
            raise Invalid("policy-invalid-boolean")
        minimum = rule.get("min")
        maximum = rule.get("max")
        bounds = {"min", "max"} & rule.keys()
        if bounds and kind not in {"integer", "number"}:
            raise Invalid("policy-bounds-require-numeric-type")
        for field in bounds:
            value = rule[field]
            if (type(value) not in {int, Decimal} or (type(value) is Decimal and not value.is_finite())
                    or (kind == "integer" and type(value) is not int)):
                raise Invalid("policy-invalid-bound")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise Invalid("policy-inverted-bounds")
        choices = rule.get("choices")
        if kind == "enum":
            if (not isinstance(choices, list) or not 1 <= len(choices) <= MAX_KEYS
                    or any(not isinstance(x, str) or not x for x in choices)
                    or len(set(choices)) != len(choices)):
                raise Invalid("policy-invalid-choices")
        elif "choices" in rule:
            raise Invalid("policy-choices-require-enum")
        rules[key] = Rule(kind, required, allow_empty, minimum, maximum, frozenset(choices or ()))
    return rules


def value_from_tail(tail):
    # Legacy parser already verified syntax. Never perform interpolation.
    if not tail or tail.startswith("#"):
        return ""
    if tail[0] not in "'\"":
        return re.split(r"[ \t]+#", tail, maxsplit=1)[0].strip(" \t")
    quote, result, escaped = tail[0], [], False
    for char in tail[1:]:
        if escaped:
            result.append({"n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"'}.get(char, "\\" + char))
            escaped = False
        elif char == "\\" and quote == '"':
            escaped = True
        elif char == quote:
            return "".join(result)
        else:
            result.append(char)
    raise Invalid("dotenv-invalid-quoting")


def issue(source, code, severity="error", key=None, line=None, first_line=None):
    return dict(source=source, code=code, severity=severity, key=key, line=line, first_line=first_line)


def file_observations(path, label, rules, extras, prefix, legacy):
    data = read_text(path)
    entries, errors = legacy.parse_file(data, label)
    if errors:
        return {}, [issue(label, e.code, key=e.key, line=e.line, first_line=e.first_line) for e in errors]
    lines = data.split("\n")
    observations = {}
    for key, entry in entries.items():
        if key in rules:
            raw = lines[entry.line - 1].removesuffix("\r")
            tail = raw[legacy.ASSIGN.match(raw).end():]
            observations[key] = (entry.line, value_from_tail(tail))
        elif extras != "ignore" and (prefix is None or key.startswith(prefix)):
            observations[key] = (entry.line, None)
    return observations, []


def process_observations(rules, extras, prefix, key_pattern):
    observations = {key: (None, os.environ[key]) for key in rules if key in os.environ}
    if extras != "ignore":
        observations.update({key: (None, None) for key in os.environ.keys()
                             if key not in rules and key.startswith(prefix) and key_pattern.fullmatch(key)})
    return observations


def evaluate(value, rule):
    if value == "":
        return None if rule.allow_empty else "empty"
    if rule.kind == "string":
        return None
    if rule.kind == "enum":
        return None if value in rule.choices else "enum"
    if rule.kind == "boolean":
        return None if value in {"true", "false"} else "type-boolean"
    if rule.kind == "integer":
        if not INTEGER.fullmatch(value):
            return "type-integer"
        number = int(value)
    else:
        if len(value) > 256 or not DECIMAL.fullmatch(value):
            return "type-number"
        # Exact decimal comparisons avoid rounding around thresholds.
        try:
            number = Decimal(value)
        except InvalidOperation:
            return "type-number"
        if not number.is_finite() or abs(number.adjusted()) > 10000:
            return "type-number"
        if rule.minimum is not None and number < Decimal(str(rule.minimum)):
            return "below-min"
        if rule.maximum is not None and number > Decimal(str(rule.maximum)):
            return "above-max"
        return None
    if rule.minimum is not None and number < rule.minimum:
        return "below-min"
    if rule.maximum is not None and number > rule.maximum:
        return "above-max"
    return None


def source_arg(text):
    name, sep, path = text.partition("=")
    if not sep or not path or not NAME.fullmatch(name):
        raise argparse.ArgumentTypeError("expected NAME=PATH with a short identifier")
    return name, path


def process_arg(text):
    if not NAME.fullmatch(text):
        raise argparse.ArgumentTypeError("expected a short environment identifier")
    return text


MESSAGES = {
    "missing": "required key missing", "empty": "present but empty",
    "undeclared": "key not defined in policy", "syntax": "invalid single-line assignment",
    "duplicate": "duplicate assignment", "enum": "not an allowed option",
    "type-boolean": "expected true or false", "type-integer": "expected an integer",
    "type-number": "expected a finite decimal number", "below-min": "below the minimum",
    "above-max": "above the maximum",
}


def main(argv, legacy):
    parser = argparse.ArgumentParser(prog="envcheck.py typed", allow_abbrev=False,
                                    description="Validate explicit environments against a typed JSON policy.")
    parser.add_argument("policy", type=Path, help="versioned JSON policy (do not include credentials)")
    parser.add_argument("--env", action="append", default=[], type=source_arg, metavar="NAME=PATH",
                        help="explicit dotenv source; repeatable")
    parser.add_argument("--process", action="append", default=[], type=process_arg, metavar="NAME",
                        help="explicitly read declared keys from the inherited process")
    parser.add_argument("--extras", choices=("ignore", "warn", "error"), default="ignore")
    parser.add_argument("--prefix", help="restrict undeclared name reporting to this prefix")
    parser.add_argument("--drift", choices=("ignore", "warn", "error"), default="warn",
                        help="policy for differences in declared key presence")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    sources = args.env + [(name, None) for name in args.process]
    names = [name for name, _ in sources]
    if not 1 <= len(set(names)) == len(names) <= MAX_SOURCES or "policy" in names:
        parser.error("provide 1–24 uniquely named sources; policy is reserved")
    if args.prefix is not None and not legacy.PREFIX.fullmatch(args.prefix):
        parser.error("--prefix must be an identifier prefix ending in _")
    if args.process and args.extras != "ignore" and not args.prefix:
        parser.error("--process requires --prefix when reporting undeclared names")

    issues, summary, present, drifts = [], [], {}, []
    invalid = False
    try:
        rules = parse_policy(args.policy, legacy.KEY)
    except Invalid as e:
        invalid = True
        issues.append(issue("policy", e.args[0]))
        rules = {}
    if rules:
        for name, path in sources:
            try:
                if path is None:
                    observed, errors = process_observations(rules, args.extras, args.prefix, legacy.KEY), []
                else:
                    observed, errors = file_observations(path, name, rules, args.extras, args.prefix, legacy)
            except Invalid as e:
                observed, errors = {}, [issue(name, e.args[0])]
            if errors:
                invalid = True
                issues.extend(errors)
                summary.append(dict(source=name, status="invalid", declared_present=None))
                continue
            present[name] = set(observed) & rules.keys()
            source_issues = []
            for key in sorted(rules):
                rule = rules[key]
                if key not in observed:
                    if rule.required:
                        source_issues.append(issue(name, "missing", key=key))
                else:
                    line, value = observed[key]
                    code = evaluate(value, rule)
                    if code:
                        source_issues.append(issue(name, code, key=key, line=line))
            for key in sorted(observed.keys() - rules.keys()):
                source_issues.append(issue(name, "undeclared", "error" if args.extras == "error" else "warning",
                                           key, observed[key][0]))
            issues.extend(source_issues)
            summary.append(dict(source=name, declared_present=len(present[name]),
                                status="mismatch" if any(x["severity"] == "error" for x in source_issues) else "match"))
        if len(present) > 1 and args.drift != "ignore":
            for key in sorted(rules):
                yes = [name for name in present if key in present[name]]
                no = [name for name in present if key not in present[name]]
                if yes and no:
                    drifts.append(dict(key=key, present_in=yes, missing_in=no,
                                       severity="error" if args.drift == "error" else "warning"))
    code = 2 if invalid else int(any(x["severity"] == "error" for x in issues + drifts))
    status = ("match", "mismatch", "invalid")[code]
    if args.format == "json":
        print(json.dumps(dict(schema_version=2, status=status, sources=summary, issues=issues,
                              presence_drift=drifts), indent=2))
    else:
        for item in issues:
            position = ":" + str(item["line"]) if item["line"] else ""
            key = item["key"] + ": " if item["key"] else ""
            print(f'{item["severity"].upper()} {item["source"]}{position}: {key}'
                  + MESSAGES.get(item["code"], item["code"]))
        for item in drifts:
            print(f'{item["severity"].upper()} drift {item["key"]}: present in '
                  + ", ".join(item["present_in"]) + "; absent in " + ", ".join(item["missing_in"]))
        print(f"Typed contract: {status} ({len(summary)} source(s) assessed).")
    return code
