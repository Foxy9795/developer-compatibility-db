#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -eu
if [ "$#" -ne 3 ]; then
  printf 'usage: bash smoke-local.sh WHEEL_RELAY_0_2_0 MAKE_DEMO_PY VERIFIER_WHEELS\n' >&2
  exit 2
fi
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
python3 -I -B - "$here" "$@" <<'PY'
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

here, relay, demo, tools = (Path(x).resolve(strict=True) for x in sys.argv[1:])
assert subprocess.check_output([relay, "--version"], text=True).strip() == "0.2.0"
assert hashlib.sha256(demo.read_bytes()).hexdigest() == "f6589983a7e33cf650215599898f4027933e0b63ca6594716d2549fc5882714f"

with TemporaryDirectory(prefix="wheel local gate ") as tmp:
    d = Path(tmp)
    fixture = d / "fixture"
    subprocess.run([sys.executable, "-I", "-B", demo, fixture], check=True,
                   stdout=subprocess.DEVNULL)
    approved = d / "approved"
    approved.mkdir()
    target, markers = approved / "target.json", approved / "markers.json"
    subprocess.run([relay, "target", "--output", target], check=True)
    subprocess.run([relay, "marker-env", "--output", markers], check=True)
    good = approved / "good.json"
    shutil.copyfile(fixture / "trusted-lock.json", good)
    incomplete = approved / "incomplete.json"
    spec = json.loads(good.read_text())
    spec["packages"] = [p for p in spec["packages"] if p["name"] == "relay-demo-app"]
    incomplete.write_text(json.dumps(spec) + "\n")
    full, partial = d / "bundle full", d / "bundle partial"
    for lock, bundle in ((good, full), (incomplete, partial)):
        subprocess.run([relay, "bundle", "--wheelhouse", fixture / "wheelhouse",
                        "--lock", lock, "--target", target, "--output", bundle],
                       check=True, stdout=subprocess.DEVNULL)

    def audit(bundle, lock, marker=markers, verifier=tools, expected_target=target):
        return subprocess.run(["bash", here / "check.sh", bundle, lock, expected_target, marker, verifier],
                              text=True, capture_output=True, cwd=d, timeout=75)

    checksums = {p: hashlib.sha256(p.read_bytes()).hexdigest()
                 for root in (full, partial, approved) for p in root.rglob("*") if p.is_file()}
    ok = audit(full, good)
    assert ok.returncode == 0, ok.stderr
    assert json.loads(ok.stdout) == {"status": "pass", "scope": "base-metadata-only",
                                    "wheels": 2, "active_dependency_edges": 1,
                                    "runtime_proven": False}
    missing = audit(partial, incomplete)
    assert missing.returncode == 1 and missing.stdout == "", missing
    assert "missing required relay-demo-dep==1.0" in missing.stderr, missing.stderr
    conflicting = approved / "conflicting.json"
    bad = json.loads(markers.read_text())
    bad["target_sha256"] = "0" * 64
    conflicting.write_text(json.dumps(bad))
    wrong_marker = audit(full, good, marker=conflicting)
    assert wrong_marker.returncode != 0 and wrong_marker.stdout == "", wrong_marker
    assert "Marker environment was not captured for the bundle target" in wrong_marker.stderr, wrong_marker.stderr
    other_target = approved / "other-target.json"
    t = json.loads(target.read_text())
    t["tags"] = ["py3-none-any"]
    assert t != json.loads(target.read_text())
    other_target.write_text(json.dumps(t))
    wrong_target = audit(full, good, expected_target=other_target)
    assert wrong_target.returncode == 1 and wrong_target.stdout == "", wrong_target
    assert "trusted target" in wrong_target.stderr.lower(), wrong_target.stderr
    internal = full / "internally-trusted.json"
    shutil.copyfile(good, internal)
    internal_result = audit(full, internal)
    assert internal_result.returncode == 2 and internal_result.stdout == "", internal_result
    assert "independent evidence outside the bundle" in internal_result.stderr
    internal.unlink()
    bad_tools = d / "bad wheels"
    bad_tools.mkdir()
    for name in ("wheel_relay-0.2.0-py3-none-any.whl", "packaging-26.4-py3-none-any.whl"):
        shutil.copyfile(tools / name, bad_tools / name)
    (bad_tools / "packaging-26.4-py3-none-any.whl").write_bytes(b"not a wheel")
    counterfeit = audit(full, good, verifier=bad_tools)
    assert counterfeit.returncode == 2 and counterfeit.stdout == "", counterfeit
    assert "verifier wheel checksum mismatch" in counterfeit.stderr
    assert all(hashlib.sha256(p.read_bytes()).hexdigest() == digest for p, digest in checksums.items())
    print("6 controls passed: full, incomplete, wrong marker, wrong target, in-bundle trust, wrong verifier SHA")
PY
