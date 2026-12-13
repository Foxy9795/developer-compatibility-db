"""Versioned Wheel Relay bundle-verification consumer (not a runtime gate)."""
import argparse
import json
import re
import subprocess
import sys


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate receipt key: {key}")
        obj[key] = value
    return obj


def reject_constant(value):
    raise ValueError(f"nonstandard receipt constant: {value}")


def consume(exit_code, stdout, expected_manifest, expected_target):
    if exit_code != 0:
        raise ValueError(f"Wheel Relay exited {exit_code}; no receipt accepted")
    r = json.loads(stdout, object_pairs_hook=unique_keys, parse_constant=reject_constant)
    if type(r) is not dict or type(r.get("schema")) is not int or r["schema"] != 1:
        raise ValueError("unsupported receipt schema")
    if r.get("scope") != "bundle-verification" or r.get("status") != "pass":
        raise ValueError("not a successful bundle-verification receipt")
    if any(r.get(k) is not True for k in ("matched_trusted_lock", "matched_trusted_target")):
        raise ValueError("both independent trust matches are required")
    if r.get("runtime_proven") is not False:
        raise ValueError("schema-1 verify must explicitly leave runtime unproven")
    if type(r.get("wheels")) is not int or r["wheels"] < 1:
        raise ValueError("wheel count is missing or invalid")
    for k, expected in (("manifest_sha256", expected_manifest),
                        ("target_sha256", expected_target)):
        if not re.fullmatch(r"[0-9a-f]{64}", expected) or r.get(k) != expected:
            raise ValueError(f"{k} does not match the approved handoff")
    keys = ("schema", "scope", "status", "matched_trusted_lock", "matched_trusted_target",
            "runtime_proven", "manifest_sha256", "target_sha256", "wheels")
    return json.dumps({k: r[k] for k in keys}, sort_keys=True, separators=(",", ":"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--relay", default="wheel-relay")
    for name in ("bundle", "trusted-lock", "trusted-target", "expected-manifest", "expected-target"):
        p.add_argument("--" + name, required=True)
    a = p.parse_args()
    try:
        result = subprocess.run([a.relay, "verify", "--bundle", a.bundle, "--trusted-lock",
                                 a.trusted_lock, "--trusted-target", a.trusted_target, "--json"],
                                capture_output=True, encoding="utf-8", timeout=60)
        accepted = consume(result.returncode, result.stdout, a.expected_manifest, a.expected_target)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"Receipt rejected: {exc}", file=sys.stderr)
        return 1
    print(accepted)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
