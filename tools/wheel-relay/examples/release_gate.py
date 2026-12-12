"""Smoke-test an installed Wheel Relay wheel using synthetic, network-free bundles."""
import argparse
import hashlib
from importlib.metadata import metadata, version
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


def pylock_fixture(wheelhouse, rows):
    lines = ['lock-version = "1.0"', 'created-by = "wheel-relay-release-gate"']
    files = []
    for row in rows:
        name = row["name"]
        filename = f'{name.replace("-", "_")}-{row["version"]}-py3-none-any.whl'
        sha256 = row["sha256"][0]
        lines.extend((
            "", "[[packages]]", f'name = "{name}"', f'version = "{row["version"]}"',
            "[[packages.wheels]]", f'name = "{filename}"', f'url = "https://example.invalid/{filename}"',
            f"size = {(wheelhouse / filename).stat().st_size}",
            "[packages.wheels.hashes]", f'sha256 = "{sha256}"',
        ))
        files.append({"file": filename, "sha256": sha256})
    return ("\n".join(lines) + "\n").encode("ascii"), sorted(files, key=lambda item: item["file"])


def audit_wheel(expected):
    require(sys.version_info >= (3, 11), "Python 3.11+ is required")
    require(sys.prefix != sys.base_prefix, "Run from the fresh wheel-install virtual environment")
    import wheel_relay
    require(Path(wheel_relay.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()),
            "Wheel Relay was not imported from the active virtual environment")
    require(version("wheel-relay") == wheel_relay.__version__ == expected, "Unexpected installed version")
    package_metadata = metadata("wheel-relay")
    project_urls = package_metadata.get_all("Project-URL", [])
    require(len(project_urls) == 4, "Expected exactly four Wheel Relay Project-URL headers")
    links = dict(value.split(", ", 1) for value in project_urls)
    repo = "https://github.com/Foxy9795/developer-compatibility-db"
    require(links == {
        "Source": repo,
        "Documentation": f"{repo}/tree/main/tools/wheel-relay",
        "Issues": f"{repo}/issues",
        "Changelog": f"{repo}/blob/main/tools/wheel-relay/README.md#changelog",
    }, "Wheel metadata is missing the release's source, documentation or support links")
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
        pylocks = root / "portable pylocks"
        pylocks.mkdir()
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
            target_sha256 = hashlib.sha256(target_bytes).hexdigest()
            marker_bytes = dump(marker_file, dict(actual_saved, target_sha256=target_sha256,
                                                 environment=marker_values))
            for size in (1, 2):
                lock = root / f"{sys_platform}-{size}.json"
                dump(lock, {"schema": 1, "packages": rows[:size]})
                bundle = root / f"{sys_platform}-{size}"
                run("bundle", "--wheelhouse", fixtures, "--lock", lock, "--target", target_file, "--output", bundle)
                run("verify", "--bundle", bundle, "--trusted-lock", lock, "--trusted-target", target_file)
                result = run("verify", "--bundle", bundle, "--trusted-lock", lock,
                             "--trusted-target", target_file, "--json")
                require(json.loads(result.stdout) == {
                    "schema": 1, "status": "pass", "scope": "bundle-verification", "wheels": size,
                    "manifest_sha256": hashlib.sha256((bundle / "manifest.json").read_bytes()).hexdigest(),
                    "target_sha256": target_sha256, "matched_trusted_lock": True,
                    "matched_trusted_target": True, "runtime_proven": False,
                }, "Unexpected installed transfer verification receipt")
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

                pylock = pylocks / f"pylock.{sys_platform}-{size}.toml"
                pylock_bytes, files = pylock_fixture(fixtures, rows[:size])
                pylock.write_bytes(pylock_bytes)
                args = ("check-pylock", "--bundle", bundle, "--pylock", pylock,
                        "--target", target_file, "--marker-env", marker_file)
                result = run(*args, rc=1 if error else 0)
                if error:
                    require(not result.stdout and "missing required relay-release-gate-win" in result.stderr,
                            "Incomplete PEP 751 bundle did not report the missing Windows-active edge")
                else:
                    require(json.loads(result.stdout) == {
                        "status": "pass", "scope": "pep751-single-target-wheel-only-base-metadata",
                        "wheels": size, "active_dependency_edges": int(sys_platform == "win32"),
                        "runtime_proven": False, "pylock_sha256": hashlib.sha256(pylock_bytes).hexdigest(),
                        "target_sha256": target_sha256, "marker_env_sha256": hashlib.sha256(marker_bytes).hexdigest(),
                        "files": files,
                    }, "Unexpected PEP 751 audit receipt")

                if sys_platform == "win32" and size == 2:
                    good_name = b"relay_release_gate_win-1.0-py3-none-any.whl"
                    wrong_name = b"relay_release_gate_win-1.0-1-py3-none-any.whl"
                    require(good_name in pylock_bytes, "PEP 751 name-mismatch fixture is missing the original name")
                    pylock.write_bytes(pylock_bytes.replace(good_name, wrong_name))
                    result = run(*args, rc=1)
                    require(not result.stdout and "bundle wheel filename differs" in result.stderr,
                            "PEP 751 filename mismatch did not reject the renamed pin")
    print(f"Wheel Relay {expected}: installed CLI, four synthetic marker cases and five PEP 751 checks PASS;"
          " no runtime proof")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-version", required=True)
    audit_wheel(parser.parse_args().expect_version)
