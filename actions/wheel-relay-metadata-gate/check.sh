#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -eu
exec python3 -I -B - "$@" <<'PY'
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

WHEELS = {
    "wheel_relay-0.2.0-py3-none-any.whl": "420a055a7ed58ab849a5f836f8042b38d2fc3d8d4cd9d2ac6641a80518b178b5",
    "packaging-26.4-py3-none-any.whl": "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2",
}


def run():
    if len(sys.argv) != 6 or sys.version_info < (3, 11):
        raise ValueError("use Python 3.11+ and pass BUNDLE LOCK TARGET MARKERS VERIFIER_WHEELS")
    bundle, lock, target, markers, tools = (Path(x).resolve(strict=True) for x in sys.argv[1:])
    if not bundle.is_dir() or not tools.is_dir() or not all(
        p.is_file() for p in (lock, target, markers)
    ):
        raise ValueError("expected two directories and three evidence files")
    if any(p.is_relative_to(bundle) for p in (lock, target, markers, tools)):
        raise ValueError("supply verifier and independent evidence outside the bundle")

    with TemporaryDirectory(prefix="wheel-relay-gate-") as d:
        work = Path(d)
        env = {"PATH": os.defpath, "HOME": str(work), "TMPDIR": str(work),
               "PIP_CONFIG_FILE": os.devnull}
        private_wheels = []
        for name, expected in WHEELS.items():
            wheel = (tools / name).resolve(strict=True)
            if wheel.is_relative_to(bundle) or not wheel.is_file():
                raise ValueError("verifier wheels must be ordinary files outside the bundle")
            copy = work / name
            shutil.copyfile(wheel, copy)
            with copy.open("rb") as f:
                observed = hashlib.file_digest(f, "sha256").hexdigest()
            if observed != expected:
                raise ValueError(f"verifier wheel checksum mismatch: {name}")
            private_wheels.append(str(copy))

        subprocess.run([sys.executable, "-I", "-B", "-m", "venv", str(work / "env")],
                       check=True, env=env, cwd=work)
        py = str(work / "env" / "bin" / "python")
        subprocess.run([py, "-I", "-B", "-m", "pip", "install", "--no-index", "--no-deps",
                        "--no-cache-dir", "--disable-pip-version-check", "--quiet", *private_wheels],
                       check=True, env=env, cwd=work)
        relay = [py, "-I", "-B", "-m", "wheel_relay"]
        subprocess.run([*relay, "verify", "--bundle", str(bundle),
                        "--trusted-lock", str(lock), "--trusted-target", str(target)],
                       check=True, env=env, cwd=work, stdout=sys.stderr)
        subprocess.run([*relay, "check-deps", "--bundle", str(bundle),
                        "--trusted-lock", str(lock), "--marker-env", str(markers)],
                       check=True, env=env, cwd=work)
    return 0


try:
    raise SystemExit(run())
except subprocess.CalledProcessError as exc:
    raise SystemExit(exc.returncode if exc.returncode > 0 else 2)
except (OSError, ValueError) as exc:
    print(f"wheel-relay-gate: {exc.strerror if isinstance(exc, OSError) else exc}", file=sys.stderr)
    raise SystemExit(2)
PY
