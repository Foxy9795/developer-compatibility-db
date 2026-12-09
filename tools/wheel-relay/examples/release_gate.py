"""Smoke-test an installed Wheel Relay wheel using synthetic, network-free bundles."""
import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile

from make_demo import wheel


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def dump(path, obj):
    raw = canonical(obj)
    path.write_bytes(raw)
    return raw


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def audit_wheel(expected):
    require(sys.version_info >= (3, 11), "Python 3.11+ is required")
    require(sys.prefix != sys.base_prefix, "Run from the fresh wheel-install virtual environment")
    import wheel_relay
    require(Path(wheel_relay.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()),
            "Wheel Relay was not imported from the active virtual environment")
    require(version("wheel-relay") == wheel_relay.__version__ == expected, "Unexpected installed version")
    command = Path(sysconfig.get_path("scripts")) / ("wheel-relay.exe" if os.name == "nt" else "wheel-relay")
    env = os.environ.copy()
    for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"):
        env.pop(name, None)
    env["PYTHONNOUSERSITE"] = "1"
    with tempfile.TemporaryDirectory(prefix="wheel-relay-gate-") as tmp:
        root = Path(tmp)

        def run(*args, rc=0):
            result = subprocess.run([command, *map(str, args)], cwd=root, env=env,
                                    capture_output=True, text=True, encoding="utf-8", timeout=30)
            require(result.returncode == rc, f"Unexpected exit for {args[0]}: {result.returncode}: {result.stderr}")
            return result

        require(run("--version").stdout.strip() == expected, "Console script version differs from wheel")
        actual_target = json.loads(run("target").stdout)
        actual_saved = json.loads(run("marker-env").stdout)
        require(actual_saved["target_sha256"] == hashlib.sha256(canonical(actual_target)).hexdigest(),
                "Actual marker receipt does not match actual target")
        fixtures = root / "wheels"
        fixtures.mkdir()
        rows = [
            wheel(fixtures, "relay-release-gate-app", dep='relay-release-gate-win==1.0; sys_platform == "win32"'),
            wheel(fixtures, "relay-release-gate-win"),
        ]
        for platform, system, os_name, sys_platform in (
            ("win_amd64", "Windows", "nt", "win32"), ("linux_x86_64", "Linux", "posix", "linux")
        ):
            target = dict(actual_target, platform=platform, tags=["py3-none-any"])
            target_file = root / f"{sys_platform}-target.json"
            target_bytes = dump(target_file, target)
            marker_values = dict(actual_saved["environment"], platform_system=system, os_name=os_name,
                                 sys_platform=sys_platform, platform_machine="AMD64" if os_name == "nt" else "x86_64",
                                 platform_release="", platform_version="")
            marker_file = root / f"{sys_platform}-markers.json"
            dump(marker_file, dict(actual_saved, target_sha256=hashlib.sha256(target_bytes).hexdigest(),
                                   environment=marker_values))
            for size in (1, 2):
                lock = root / f"{sys_platform}-{size}.json"
                dump(lock, {"schema": 1, "packages": rows[:size]})
                bundle = root / f"{sys_platform}-{size}"
                run("bundle", "--wheelhouse", fixtures, "--lock", lock, "--target", target_file, "--output", bundle)
                run("verify", "--bundle", bundle, "--trusted-lock", lock, "--trusted-target", target_file)
                error = sys_platform == "win32" and size == 1
                result = run("check-deps", "--bundle", bundle, "--trusted-lock", lock, "--marker-env", marker_file,
                             rc=1 if error else 0)
                if error:
                    require(not result.stdout and "missing required relay-release-gate-win" in result.stderr,
                            "Missing Windows-active edge was not diagnosed")
                else:
                    require(json.loads(result.stdout) == {"status": "pass", "scope": "base-metadata-only",
                            "wheels": size, "active_dependency_edges": int(sys_platform == "win32"),
                            "runtime_proven": False}, "Unexpected dependency audit receipt")
    print(f"Wheel Relay {expected}: installed CLI, four synthetic marker cases PASS; no runtime proof")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-version", required=True)
    audit_wheel(parser.parse_args().expect_version)
