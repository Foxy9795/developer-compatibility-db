"""Certified, fresh offline installation with explicit isolation guarantees."""
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile

from .bundle import inspect_wheel, verify
from .model import RelayError, SpecifierSet, digest, plain_directory, sha256, sys_tags, wheel_identity

SMOKE = re.compile(r"[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*\Z", re.ASCII)
NET_GUARD = r"""
import os, sys
original = sys.argv[1]
current = os.readlink('/proc/self/ns/net')
with open('/proc/net/dev', encoding='ascii') as f:
    interfaces = sorted(line.split(':', 1)[0].strip() for line in f.readlines()[2:] if ':' in line)
if current == original or interfaces != ['lo']:
    raise SystemExit("Not a fresh loopback-only network namespace; refusing to run")
os.execv(sys.argv[2], sys.argv[2:])
"""
INVENTORY = r"""
import importlib.metadata, json
print(json.dumps([{"name": d.metadata["Name"],"version":d.version}
                   for d in importlib.metadata.distributions()]))
"""
IMPORT_CHECK = r"""
import importlib, json, sys
for name in sys.argv[1:]:
    importlib.import_module(name)
print(json.dumps({"imports":sys.argv[1:]}))
"""

def target_here():
    return {"schema": 1, "implementation": sys.implementation.name,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "platform": sysconfig.get_platform(), "tags": [str(t) for t in sys_tags()]}

def environment():
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR", "LANG"}
    return {k: v for k, v in os.environ.items() if k.upper() in allowed or k.upper().startswith("LC_")} | {
        "PIP_CONFIG_FILE": os.devnull, "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    }

def offline_runner(isolation):
    base = []
    if isolation == "netns":
        unshare = shutil.which("unshare")
        if sys.platform != "linux" or unshare is None:
            raise RelayError("Hard isolation requires Linux unshare with user namespaces; no automatic downgrade")
        try:
            original = os.readlink("/proc/self/ns/net")
        except OSError as e:
            raise RelayError("Cannot identify the current Linux network namespace") from e
        base = [unshare, "-Urn", "--", sys.executable, "-I", "-c", NET_GUARD, original]
    elif isolation != "pip":
        raise RelayError("Unknown isolation mode")
    def run(command, timeout=300):
        try:
            result = subprocess.run(base + [str(x) for x in command], env=environment(), text=True,
                                    encoding="utf-8", errors="replace", capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            raise RelayError("Offline subprocess timed out") from e
        if result.returncode:
            detail = (result.stderr or result.stdout).strip()[-2800:]
            # Display control characters escaped by the caller, not interpreted by a terminal.
            raise RelayError(f"{command[1:4]} exited {result.returncode}: {detail}")
        return result.stdout
    run([sys.executable, "-I", "-c", "pass"], timeout=10)
    return run

def _check_staged_requires_python(path):
    name, version, _, _ = wheel_identity(path.name)
    headers = inspect_wheel(path, name, version).get_all("Requires-Python", [])
    if len(headers) > 1:
        raise RelayError(f"{path.name}: multiple Requires-Python fields")
    if headers:
        try:
            SpecifierSet(str(headers[0]))
        except ValueError as exc:
            raise RelayError(f"{path.name}: invalid Requires-Python: {exc}") from exc


def certify(bundle, manifest_lock, isolation="netns", destination=None, imports=()):
    manifest, target = verify(bundle, manifest_lock)
    actual = target_here()
    for k in ("implementation", "python", "platform"):
        if actual[k] != target[k]:
            raise RelayError(f"Target mismatch for {k}: bundle={target[k]}, interpreter={actual[k]}; use the actual target")
    actual_tags = set(actual["tags"])
    for e in manifest["entries"]:
        if not (actual_tags & wheel_identity(e["file"])[3]):
            raise RelayError(f"Target interpreter will not accept {e['file']}")
    if any(not SMOKE.fullmatch(name) for name in imports):
        raise RelayError("Smoke imports must be Python dotted names")
    if destination is not None:
        plain_directory(destination.absolute().parent)
        if destination.exists() or destination.is_symlink():
            raise RelayError("Install requires a new environment path (does not overwrite)")
    made = False
    try:
        with tempfile.TemporaryDirectory(prefix="wheel-relay-proof-") as scratch:
            workspace = Path(scratch)
            wheel_dir = workspace / "wheels"
            wheel_dir.mkdir()
            for e in manifest["entries"]:
                f = wheel_dir / e["file"]
                shutil.copyfile(bundle / "wheels" / e["file"], f)
                if sha256(f) != e["sha256"]:
                    raise RelayError(f"{f.name}: changed during authenticated staging")
                # pip can ignore malformed metadata with a warning and exit zero.
                _check_staged_requires_python(f)
            run = offline_runner(isolation)
            reqs = workspace / "requirements.txt"
            reqs.write_text("".join(f"{e['name']}=={e['version']} --hash=sha256:{e['sha256']}\n"
                                    for e in manifest["entries"]), encoding="ascii")
            dest = workspace / "env" if destination is None else destination.absolute()
            dest.mkdir(exist_ok=False)
            made = True
            run([sys.executable, "-I", "-m", "venv", str(dest)])
            py = dest / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            base = [py, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check", "--no-cache-dir"]
            # Remove inherent setuptools from Python <= 3.11 if present; don't let bootstrap
            # prepackages mask an omitted dependency or make a pinned wheel appear installed.
            before = json.loads(run([py, "-I", "-c", INVENTORY]))
            extra_bootstrap = [e["name"] for e in before if e["name"].lower() != "pip"]
            if extra_bootstrap:
                run(base + ["uninstall", "--yes", *extra_bootstrap])
            run(base + ["install", "--no-index", "--only-binary=:all:", "--require-hashes",
                        "--find-links", str(wheel_dir), "--requirement", str(reqs)])
            run(base + ["check"])
            inventory = json.loads(run([py, "-I", "-c", INVENTORY]))
            from .model import canonicalize_name, Version
            observed = {canonicalize_name(i["name"]): str(Version(i["version"])) for i in inventory
                        if canonicalize_name(i["name"]) != "pip"}
            expected = {e["name"]: e["version"] for e in manifest["entries"]}
            if set(observed) != set(expected) or any(Version(observed[k]) != Version(v) for k,v in expected.items()):
                raise RelayError("Fresh installed inventory does not equal the manifest")
            if imports:
                run([py, "-I", "-c", IMPORT_CHECK, *imports])
            return {"schema": 1, "result": "pass", "isolation": isolation,
                    "network_isolated": isolation == "netns",
                    "mode": "prove" if destination is None else "install",
                    "manifest_sha256": digest(manifest), "actual_target_sha256": digest(actual),
                    "runtime": {"implementation": actual["implementation"], "python": platform.python_version(),
                                "platform": actual["platform"]},
                    "packages": observed, "smoke_imports": list(imports), "pip_check": "pass"}
    except (RelayError, OSError, ValueError) as e:
        # Don't recursively delete an explicitly named output after a partial install.
        if made and destination is not None:
            raise RelayError(f"{e}; incomplete environment left at {str(destination)!r}, do not use it") from e
        raise
