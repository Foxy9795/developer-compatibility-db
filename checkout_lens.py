"""Audit Git tree path compatibility before a checkout has to happen."""
from __future__ import annotations
import argparse
from collections import defaultdict
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

PROFILES = ("windows", "mac-default")
WINDOWS_FORBIDDEN = set('<>:"\\|?*')
WINDOWS_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", re.IGNORECASE)

@dataclass(frozen=True, order=True)
class Finding:
    profile: str
    rule: str
    paths: tuple[str, ...]

def read_git(repo, *args):
    p = subprocess.run(["git", "-C", os.fspath(repo), *args], capture_output=True, timeout=120)
    if p.returncode:
        raise ValueError(p.stderr.decode("utf-8", "replace").strip() or f"Git exited {p.returncode}")
    return p.stdout

def tree_paths(repo, ref):
    tree = read_git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{tree}").strip().decode("ascii")
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", tree):
        raise ValueError("unexpected Git tree object ID")
    # The only argv value from tree resolution is a validated object ID. NUL records
    # and full-tree paths keep filenames with tabs, newlines and Unicode unambiguous.
    raw = read_git(repo, "ls-tree", "-z", "-r", "-t", "--full-tree", tree)
    for record in raw.split(b"\0"):
        if record:
            fields, path = record.split(b"\t", 1)
            mode, _, _ = fields.split()
            yield path.decode("utf-8", "surrogateescape"), mode == b"040000"

def canonical(part, profile):
    if profile == "windows":
        # A deliberately conservative case-folding policy, not the exact NTFS table.
        return part.rstrip(" .").casefold()
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", part).casefold())

def component_issues(part, profile):
    if any(0xDC80 <= ord(c) <= 0xDCFF for c in part):
        yield "not-utf8"
    if profile == "windows":
        if any(ord(c) < 32 or c in WINDOWS_FORBIDDEN for c in part):
            yield "windows-invalid-character"
        if part.endswith((".", " ")):
            yield "windows-trailing-dot-or-space"
        if WINDOWS_RESERVED.fullmatch(part.rstrip(" .").split(".", 1)[0].rstrip(" ")):
            yield "windows-device-name"

def audit(entries, profiles):
    findings = set()
    for profile in profiles:
        aliases = defaultdict(list)
        for path, is_dir in entries:
            parts = tuple(path.split("/"))
            prefix = tuple(canonical(p, profile) for p in parts[:-1])
            key = prefix + (canonical(parts[-1], profile),)
            aliases[key].append((path, is_dir))
            for rule in component_issues(parts[-1], profile):
                findings.add(Finding(profile, rule, (path,)))
        for colliding in aliases.values():
            # Do not double-report descendants whose spellings match: the ancestor
            # collision already explains the problem. Distinct leaf spellings under
            # colliding ancestors are extra hazards and should still be reported.
            if len({p.rsplit("/", 1)[-1] for p, _ in colliding}) < 2:
                continue
            kinds = {is_dir for _, is_dir in colliding}
            findings.add(Finding(profile, "file-directory-collision" if len(kinds)>1 else "alias-collision",
                                 tuple(sorted(p for p, _ in colliding))))
    return findings

def main(argv=None):
    p = argparse.ArgumentParser(prog="checkout-lens", description=__doc__)
    p.add_argument("--repo", type=Path, default=Path("."), help="worktree or bare repository path")
    p.add_argument("--ref", default="HEAD", help="candidate tree-ish (default HEAD)")
    p.add_argument("--base", help="only fail for findings absent from this baseline tree-ish")
    p.add_argument("--profile", action="append", choices=PROFILES, help="repeat to select profiles (default both)")
    p.add_argument("--format", choices=("text", "json"), default="text")
    args = p.parse_args(argv)
    profiles = tuple(dict.fromkeys(args.profile or PROFILES))
    try:
        current = audit(list(tree_paths(args.repo, args.ref)), profiles)
        base = audit(list(tree_paths(args.repo, args.base)), profiles) if args.base is not None else set()
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        print(f"checkout-lens: {e}", file=sys.stderr)
        return 2
    new, existing, resolved = sorted(current-base), sorted(current&base), sorted(base-current)
    if args.format == "json":
        print(json.dumps({"new": [asdict(f) for f in new], "existing": [asdict(f) for f in existing],
                          "resolved": [asdict(f) for f in resolved], "profiles": profiles}, ensure_ascii=True))
    else:
        print(f"{len(new)} new, {len(existing)} existing, {len(resolved)} resolved path findings.")
        for f in new:
            print(f"{f.profile}: {f.rule}: " + ", ".join(ascii(path) for path in f.paths))
    return 1 if new else 0

if __name__ == "__main__":
    sys.exit(main())
