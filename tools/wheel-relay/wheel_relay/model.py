"""Strict, versioned interchange models for Wheel Relay."""
import hashlib
import json
import re
from pathlib import Path

try:
    from packaging.markers import default_environment, UndefinedEnvironmentName, UndefinedComparison
    from packaging.specifiers import SpecifierSet
    from packaging.tags import parse_tag, sys_tags
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name, parse_wheel_filename
    from packaging.version import Version
except ModuleNotFoundError:
    # Python distributions with pip can run the source checkout without installing extras.
    from pip._vendor.packaging.markers import default_environment, UndefinedEnvironmentName, UndefinedComparison
    from pip._vendor.packaging.specifiers import SpecifierSet
    from pip._vendor.packaging.tags import parse_tag, sys_tags
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name, parse_wheel_filename
    from pip._vendor.packaging.version import Version

MAX_JSON = 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?\Z", re.ASCII)
HEX = re.compile(r"[a-f0-9]{64}\Z", re.ASCII)
VERSION = re.compile(r"[A-Za-z0-9.!+_-]{1,90}\Z", re.ASCII)
WHEEL = re.compile(r"[A-Za-z0-9_.!+-]{1,250}\.whl\Z", re.ASCII)
_UNTAGGED_CPYTHON = re.compile(
    r"(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){2}\+",
    re.ASCII,
)
ATOMIC_TAG = re.compile(r"[a-z0-9_]+-[a-z0-9_]+-[a-z0-9_]+\Z", re.ASCII)

class RelayError(Exception):
    """A user-correctable rejected input or failed verification."""

def python_full_version_for_audit(env):
    """Return the Requires-Python and marker versions, leaving saved evidence alone."""
    value = env["python_full_version"]
    if (env.get("implementation_name") == "cpython" and isinstance(value, str)
            and _UNTAGGED_CPYTHON.fullmatch(value)):
        # Untagged final CPython: pip uses its release tuple for Requires-Python;
        # packaging treats the bare '+' as '+local' for marker evaluation.
        return value[:-1], value + "local"
    return value, value


def canonical(data):
    return (json.dumps(data, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")

def plain_file(path):
    if path.is_symlink() or not path.is_file():
        raise RelayError(f"Expected a regular non-symlink file: {str(path)!r}")
    if getattr(path.stat(), "st_file_attributes", 0) & 1024:
        raise RelayError(f"Reparse point is not portable: {str(path)!r}")

def plain_directory(path):
    if path.is_symlink() or not path.is_dir() or getattr(path.stat(), "st_file_attributes", 0) & 1024:
        raise RelayError(f"Expected a regular non-symlink directory: {str(path)!r}")

def read_json(path):
    plain_file(path)
    if path.stat().st_size > MAX_JSON:
        raise RelayError("JSON file exceeds the 1 MiB metadata limit")
    def no_duplicates(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise RelayError(f"Duplicate JSON member: {k!r}")
            obj[k] = v
        return obj
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=no_duplicates)

def sha256(path):
    plain_file(path)
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()

def require_fields(obj, exact, label):
    if not isinstance(obj, dict) or set(obj) != set(exact.split()):
        raise RelayError(f"{label} requires exactly these fields: {exact}")
    if "schema" in obj and (type(obj["schema"]) is not int or obj["schema"] != 1):
        raise RelayError(f"Unsupported {label} schema")

def lock(data):
    require_fields(data, "schema packages", "Lock")
    p = data["packages"]
    if not isinstance(p, list) or not 1 <= len(p) <= 1024:
        raise RelayError("Lock needs 1–1024 exact package pins")
    out = {}
    for item in p:
        require_fields(item, "name version sha256", "Package pin")
        name, ver, hashes = (item[k] for k in ("name", "version", "sha256"))
        if not isinstance(name, str) or len(name) > 128 or not NAME.fullmatch(name):
            raise RelayError(f"Invalid package name: {name!r}")
        name = canonicalize_name(name)
        if name == "pip":
            raise RelayError("pip is the installation bootstrap and cannot be in the application lock")
        if not isinstance(ver, str) or not VERSION.fullmatch(ver):
            raise RelayError(f"{name}: use one exact PEP 440 version, no URL/marker/range")
        ver = str(Version(ver))
        if name in out:
            raise RelayError(f"Duplicate normalized package name: {name}")
        if not isinstance(hashes, list) or not 1 <= len(hashes) <= 128 or any(not isinstance(h, str) or not HEX.fullmatch(h) for h in hashes):
            raise RelayError(f"{name}: supply 1–128 lowercase SHA-256 digests")
        out[name] = {"name": name, "version": ver, "sha256": sorted(set(hashes))}
    return {"schema": 1, "packages": [out[k] for k in sorted(out)]}

def profile(data):
    require_fields(data, "schema implementation python platform tags", "Target profile")
    for key in ("implementation", "python", "platform"):
        if not isinstance(data[key], str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,90}", data[key]):
            raise RelayError(f"Invalid target {key}")
    if not re.fullmatch(r"\d{1,3}\.\d{1,3}", data["python"]):
        raise RelayError("Target python must be a major.minor version")
    tags = data["tags"]
    if not isinstance(tags, list) or not 1 <= len(tags) <= 4096 or any(
        not isinstance(t, str) or len(t) > 200 or not ATOMIC_TAG.fullmatch(t) or len(parse_tag(t)) != 1 for t in tags
    ) or len(set(tags)) != len(tags):
        raise RelayError("Provide one nonempty ordered list of unique, atomic wheel tags")
    return data

def wheel_identity(filename):
    if not isinstance(filename, str) or not WHEEL.fullmatch(filename):
        raise RelayError(f"Unsafe or invalid wheel filename: {filename!r}")
    name, ver, build, tags = parse_wheel_filename(filename)
    return str(name), str(ver), build, {str(t) for t in tags}
