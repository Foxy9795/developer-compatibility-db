"""Read-only audit for a strict, single-target, named-wheel PEP 751 subset."""
import hashlib
import re
from urllib.parse import urlsplit

from .deps import check_dependencies
from .model import (
    HEX, MAX_JSON, RelayError, SpecifierSet, Version, canonicalize_name, digest, lock,
    plain_file, python_full_version_for_audit, require_fields, wheel_identity,
)

LOCK_NAME = re.compile(r"pylock(?:\.[A-Za-z0-9_-]+)?\.toml\Z")


def _table(value, required, optional, label):
    if not isinstance(value, dict) or not required <= value.keys() <= required | optional:
        raise RelayError(f"{label}: missing required or unsupported fields")


def _allows_python(item, version, label):
    if "requires-python" in item:
        rule = item["requires-python"]
        if not isinstance(rule, str) or not rule or not SpecifierSet(rule).contains(version, prereleases=True):
            raise RelayError(f"{label}: requires-python excludes the trusted target")


def _locator(item, label):
    if ("url" in item) == ("path" in item):
        raise RelayError(f"{label}: exactly one artifact locator is required")
    value = item.get("url", item.get("path"))
    if not isinstance(value, str) or not value or len(value) > 4096 or any(c.isspace() for c in value):
        raise RelayError(f"{label}: invalid artifact locator")
    if "url" in item:
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None:
            raise RelayError(f"{label}: expected an HTTPS artifact locator")
    elif "\\" in value or ":" in value or any(part in {"", ".", ".."} for part in value.split("/")):
        raise RelayError(f"{label}: expected a simple relative artifact locator")


def _parse(data, target, version):
    _table(data, {"lock-version", "created-by", "packages"},
           {"requires-python", "extras", "dependency-groups", "default-groups"}, "pylock")
    if data["lock-version"] != "1.0" or not isinstance(data["created-by"], str) or not data["created-by"].strip():
        raise RelayError("pylock: expected lock-version 1.0 and nonempty created-by")
    for field in ("extras", "dependency-groups", "default-groups"):
        if data.get(field, []) != []:
            raise RelayError(f"pylock: {field} is not supported")
    _allows_python(data, version, "pylock")
    rows = data["packages"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1024:
        raise RelayError("pylock: expected 1–1024 exact package rows")
    pins, artifacts, files = [], {}, []
    tags = set(target["tags"])
    for index, row in enumerate(rows, 1):
        label = f"pylock package #{index}"
        _table(row, {"name", "version", "wheels"}, {"requires-python"}, label)
        _allows_python(row, version, label)
        wheels = row["wheels"]
        if not isinstance(wheels, list) or len(wheels) != 1:
            raise RelayError(f"{label}: exactly one named wheel is required")
        item = wheels[0]
        _table(item, {"name", "hashes"}, {"url", "path", "size"}, label)
        _locator(item, label)
        name, ver, _, available = wheel_identity(item["name"])
        if (not isinstance(row["name"], str) or not isinstance(row["version"], str) or
                name != canonicalize_name(row["name"]) or Version(ver) != Version(row["version"])):
            raise RelayError(f"{label}: wheel filename disagrees with package name or version")
        if not tags & available:
            raise RelayError(f"{label}: wheel is incompatible with the trusted target")
        _table(item["hashes"], {"sha256"}, set(), label)
        sha = item["hashes"]["sha256"]
        size = item.get("size")
        if not isinstance(sha, str) or not HEX.fullmatch(sha):
            raise RelayError(f"{label}: expected one lowercase SHA-256")
        if "size" in item and (type(size) is not int or size <= 0):
            raise RelayError(f"{label}: wheel size must be a positive integer")
        pins.append({"name": row["name"], "version": row["version"], "sha256": [sha]})
        artifacts[name] = (item["name"], size)
        files.append({"file": item["name"], "sha256": sha})
    return lock({"schema": 1, "packages": pins}), artifacts, sorted(files, key=lambda row: row["file"])


def audit(bundle, path, target, saved):
    import tomllib

    if not LOCK_NAME.fullmatch(path.name):
        raise RelayError("expected pylock.toml or pylock.<name>.toml")
    plain_file(path)
    with path.open("rb") as source:
        raw = source.read(MAX_JSON + 1)
    if len(raw) > MAX_JSON:
        raise RelayError("pylock exceeds the 1 MiB metadata limit")
    require_fields(saved, "schema target_sha256 environment", "Marker environment")
    if saved["target_sha256"] != digest(target):
        raise RelayError("marker evidence does not match the trusted target")
    requires_python_version, _ = python_full_version_for_audit(saved["environment"])
    version = Version(requires_python_version)
    try:
        parsed = tomllib.loads(raw.decode("utf-8"))
    except RecursionError as exc:
        raise RelayError("pylock TOML nesting exceeds the parser limit") from exc
    trusted_lock, artifacts, files = _parse(parsed, target, version)
    result = check_dependencies(bundle, trusted_lock, saved, trusted_target=target, artifacts=artifacts)
    result.update(scope="pep751-single-target-wheel-only-base-metadata",
                  pylock_sha256=hashlib.sha256(raw).hexdigest(),
                  target_sha256=digest(target), marker_env_sha256=digest(saved), files=files)
    return result
