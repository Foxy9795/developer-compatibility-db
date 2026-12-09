"""Console interface for portable, proven offline Python deployments."""
import argparse
import json
from pathlib import Path
import sys
import zipfile

from . import __version__
from .bundle import build, verify
from .deps import check_dependencies, marker_environment
from .extras import PROFILE
from .install import certify, target_here
from .model import RelayError, canonical, lock, plain_directory, plain_file, profile, read_json
from .requirements import from_requirements

def emit(data, output=None):
    raw = canonical(data)
    if output:
        with output.open("xb") as f:
            f.write(raw)
    else:
        sys.stdout.write(raw.decode("ascii"))

def path_arg(p, name, optional=False, help=None):
    p.add_argument(name, type=Path, required=not optional, help=help)

def parser():
    root = argparse.ArgumentParser(prog="wheel-relay", description="Bundle hash-pinned Python wheels and prove that a fresh offline installation works.")
    root.add_argument("--version", action="version", version=__version__)
    s = root.add_subparsers(required=True, dest="command")
    p = s.add_parser("target", help="capture the tags of this actual Python interpreter")
    path_arg(p, "--output", optional=True)
    p = s.add_parser("marker-env", help="capture marker values for this exact interpreter and target profile")
    path_arg(p, "--output", optional=True)
    p = s.add_parser("check-deps", help="audit base wheel dependencies without running or installing the wheels")
    for arg in ("--bundle", "--trusted-lock", "--marker-env"):
        path_arg(p, arg)
    path_arg(p, "--extra-intent", optional=True,
             help=f"independently reviewed {PROFILE} extra intent (never a runtime proof)")
    p = s.add_parser("lock", help="convert the exact, hashed subset of a target-flattened requirements file")
    path_arg(p, "--requirements")
    path_arg(p, "--output", optional=True)
    p = s.add_parser("bundle", help="assemble one deterministic bundle from a trusted lock and local wheels")
    for arg in ("--wheelhouse", "--lock", "--target", "--output"):
        path_arg(p, arg)
    p = s.add_parser("verify", help="verify manifest, wheel hashes, archive layout, and target selection without installing")
    path_arg(p, "--bundle")
    path_arg(p, "--trusted-lock", optional=True, help="independently sourced trusted lock; otherwise only consistency is checked")
    path_arg(p, "--trusted-target", optional=True)
    for cmd, description in (("prove", "prove a fresh offline installation without keeping the venv"),
                             ("install", "verify then install into a new user-selected venv")):
        p=s.add_parser(cmd, help=description)
        path_arg(p, "--bundle")
        path_arg(p, "--trusted-lock")
        path_arg(p, "--receipt", optional=True, help="new JSON file to write after success")
        if cmd == "install":
            path_arg(p, "--venv")
        p.add_argument("--isolation", choices=("netns", "pip"), default="netns",
                       help="netns: require verified Linux isolation (default); pip: no indexes, not network isolation")
        p.add_argument("--smoke-import", action="append", default=[], help="explicitly import this trusted module, within the selected isolation")
    return root

def main(argv=None):
    p=parser()
    a=p.parse_args(argv)
    try:
        if a.command == "target":
            emit(target_here(), a.output)
        elif a.command == "marker-env":
            emit(marker_environment(target_here()), a.output)
        elif a.command == "check-deps":
            extra_intent = None
            try:
                if a.extra_intent is not None:
                    plain_directory(a.bundle)
                    root = a.bundle.resolve(strict=True)
                    for evidence in (a.extra_intent, a.trusted_lock, a.marker_env):
                        plain_file(evidence)
                        if evidence.resolve(strict=True).is_relative_to(root):
                            raise RelayError("Extra intent and trusted inputs must be stored outside the incoming bundle")
                    extra_intent = read_json(a.extra_intent)
                    if not isinstance(extra_intent, dict):
                        raise RelayError("Extra intent must be an object")
                report = check_dependencies(a.bundle, lock(read_json(a.trusted_lock)),
                                            read_json(a.marker_env), extra_intent=extra_intent)
            except RecursionError as exc:
                if a.extra_intent is None:
                    raise
                raise RelayError("Extra dependency metadata or marker nesting is too deep") from exc
            emit(report)
        elif a.command == "lock":
            emit(from_requirements(a.requirements), a.output)
        elif a.command == "bundle":
            m=build(a.wheelhouse, a.output, lock(read_json(a.lock)), profile(read_json(a.target)))
            print(f"Built {len(m['entries'])} hash-verified wheels at {str(a.output)!r}. Runtime install not yet proven.")
        elif a.command == "verify":
            m,_=verify(a.bundle,
                       lock(read_json(a.trusted_lock)) if a.trusted_lock else None,
                       profile(read_json(a.trusted_target)) if a.trusted_target else None)
            trust = "matched independent lock" if a.trusted_lock else "internal consistency only"
            print(f"PASS: {len(m['entries'])} wheels; {trust}. Runtime install not yet proven.")
        else:
            if a.receipt:
                plain_directory(a.receipt.absolute().parent)
                if a.receipt.exists() or a.receipt.is_symlink():
                    raise RelayError("Receipt path already exists")
            result=certify(a.bundle, lock(read_json(a.trusted_lock)), a.isolation, getattr(a,"venv",None), tuple(a.smoke_import))
            emit(result, a.receipt)
            if a.receipt:
                print(f"PASS: fresh install; mode {a.isolation}; receipt {str(a.receipt)!r}")
        return 0
    except (RelayError, ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile) as e:
        msg=str(e).encode("unicode_escape").decode("ascii")
        print(f"FAILED: {msg}", file=sys.stderr)
        return 1
