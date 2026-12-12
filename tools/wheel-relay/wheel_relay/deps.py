"""Advisory, non-installing audit of target-active base wheel dependencies."""
from .bundle import verify
from .model import (
    RelayError, Requirement, SpecifierSet, UndefinedComparison,
    UndefinedEnvironmentName, Version, canonicalize_name, default_environment,
    digest, python_full_version_for_audit, require_fields,
)


def marker_environment(target):
    return {"schema": 1, "target_sha256": digest(target), "environment": default_environment()}


def check_dependencies(bundle, trusted_lock, saved, *, trusted_target=None, artifacts=None):
    require_fields(saved, "schema target_sha256 environment", "Marker environment")
    env = saved["environment"]
    require_fields(env, " ".join(default_environment()), "Marker values")
    if not all(isinstance(value, str) and len(value) <= 4096 for value in env.values()):
        raise RelayError("Marker values must be bounded strings")
    requires_python_version, marker_version = python_full_version_for_audit(env)
    version = Version(requires_python_version)
    metadata = {}
    manifest, target = verify(bundle, trusted_lock, trusted_target, inspect=metadata.__setitem__)
    if artifacts is not None:
        for entry in manifest["entries"]:
            filename, size = artifacts[entry["name"]]
            if entry["file"] != filename:
                raise RelayError(f"{entry['name']}: bundle wheel filename differs from pylock")
            if size is not None and entry["bytes"] != size:
                raise RelayError(f"{entry['name']}: bundle wheel size differs from pylock")
    if saved["target_sha256"] != manifest["target_sha256"]:
        raise RelayError("Marker environment was not captured for the bundle target")
    if (env["implementation_name"] != target["implementation"] or
        env["python_version"] != target["python"] or
        f"{version.major}.{version.minor}" != target["python"]):
        raise RelayError("Marker Python version or implementation disagrees with bundle target")
    configured_env = dict(env, python_full_version=marker_version, extra="")
    installed = {p["name"]: Version(p["version"]) for p in trusted_lock["packages"]}
    active = 0
    problems = []
    for name, fields in sorted(metadata.items()):
        requires_python = fields.get_all("Requires-Python", [])
        if len(requires_python) > 1:
            raise RelayError(f"{name}: multiple Requires-Python fields")
        if requires_python and not SpecifierSet(str(requires_python[0])).contains(version, prereleases=True):
            problems.append(f"{name}: Requires-Python {requires_python[0]} excludes {version}")
        for raw in fields.get_all("Requires-Dist", []):
            req = Requirement(str(raw))
            try:
                applies = req.marker is None or req.marker.evaluate(configured_env)
            except (UndefinedComparison, UndefinedEnvironmentName) as exc:
                raise RelayError(f"{name}: unsupported dependency marker: {exc}") from exc
            if not applies:
                continue
            active += 1
            dep = canonicalize_name(req.name)
            if req.extras:
                problems.append(f"{name}: dependency {req} requests extras; use target-side prove")
            elif dep not in installed:
                problems.append(f"{name}: missing required {req}")
            elif not req.specifier.contains(installed[dep], prereleases=True):
                problems.append(f"{name}: {req} is not satisfied by {dep}=={installed[dep]}")
    if problems:
        sample = "; ".join(problems[:10])
        more = f"; {len(problems) - 10} more" if len(problems) > 10 else ""
        raise RelayError(f"Target dependency metadata check failed: {sample}{more}")
    return {"status": "pass", "scope": "base-metadata-only", "wheels": len(installed),
            "active_dependency_edges": active, "runtime_proven": False}
