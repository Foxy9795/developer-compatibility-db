#!/usr/bin/env bash
set -euo pipefail
unset PYTHONPATH PYTHONHOME PSYCOPG_IMPL
export PIP_CONFIG_FILE=/dev/null PYTHONDONTWRITEBYTECODE=1
case "${PYTHON:?Set PYTHON to the absolute path of the approved interpreter}" in
  /*) ;;
  *) echo "PYTHON must be an absolute path" >&2; exit 2 ;;
esac
"$PYTHON" -I - <<'PY'
import platform
import sys
if not (sys.platform == "linux" and platform.machine() == "x86_64"
        and platform.libc_ver()[0] == "glibc" and sys.implementation.name == "cpython"
        and sys.version_info[:3] == (3, 12, 16)):
    raise SystemExit("this replay requires Linux x86-64/glibc and CPython 3.12.16")
PY
unshare -Urn -- /bin/true
sha256sum -c <<'SUMS'
420a055a7ed58ab849a5f836f8042b38d2fc3d8d4cd9d2ac6641a80518b178b5  bootstrap/wheel_relay-0.2.0-py3-none-any.whl
81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2  bootstrap/packaging-26.4-py3-none-any.whl
f96525a72bcfade6584ab17e89de415ff360748c766f0106959144dcbb38c698  seed/psycopg-3.3.3-py3-none-any.whl
263a24f39f26e19ed7fc982d7859a36f17841b05bebad3eb47bb9cd2dd785351  seed/psycopg_binary-3.3.3-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl
481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8  seed/typing_extensions-4.16.0-py3-none-any.whl
SUMS
mkdir proof-run
cd proof-run
mkdir tmp
export TMPDIR="$PWD/tmp"
"$PYTHON" -I -m venv verifier
verifier/bin/python -I -m pip --isolated --disable-pip-version-check install --no-index --no-cache-dir --no-deps \
  ../bootstrap/packaging-26.4-py3-none-any.whl ../bootstrap/wheel_relay-0.2.0-py3-none-any.whl
relay=(verifier/bin/python -I -B verifier/bin/wheel-relay)
test "$("${relay[@]}" --version)" = 0.2.0
"${relay[@]}" target --output target.json
"${relay[@]}" marker-env --output markers.json

# Use trusted values independent of the incoming seed or bundle contents.
verifier/bin/python -I -B - <<'PY'
import json
from pathlib import Path
pins = [
    ("psycopg", "3.3.3", "f96525a72bcfade6584ab17e89de415ff360748c766f0106959144dcbb38c698"),
    ("psycopg-binary", "3.3.3", "263a24f39f26e19ed7fc982d7859a36f17841b05bebad3eb47bb9cd2dd785351"),
    ("typing-extensions", "4.16.0", "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8"),
]
for name, selection in (("approved", pins), ("TEST-ONLY-helper-alone", pins[1:2])):
    packages = [{"name": n, "version": v, "sha256": [h]} for n, v, h in selection]
    with Path(f"{name}.json").open("x", encoding="utf-8") as out:
        json.dump({"schema": 1, "packages": packages}, out, indent=2)
        out.write("\n")
PY

for name in TEST-ONLY-helper-alone approved; do
  "${relay[@]}" bundle --wheelhouse ../seed --lock "$name.json" --target target.json --output "$name-bundle"
  "${relay[@]}" verify --bundle "$name-bundle" --trusted-lock "$name.json" --trusted-target target.json
  "${relay[@]}" check-deps --bundle "$name-bundle" --trusted-lock "$name.json" --marker-env markers.json
done
status=0
"${relay[@]}" prove --bundle TEST-ONLY-helper-alone-bundle --trusted-lock TEST-ONLY-helper-alone.json \
  --isolation netns --smoke-import psycopg --receipt should-not-exist.json > rejected.log 2>&1 || status=$?
test "$status" -eq 1
grep -F "No module named 'psycopg'" rejected.log
test ! -e should-not-exist.json
"${relay[@]}" prove --bundle approved-bundle --trusted-lock approved.json \
  --isolation netns --smoke-import psycopg --receipt approved-receipt.json
verifier/bin/python -I -B - <<'PY'
import json
from pathlib import Path
receipt = json.loads(Path("approved-receipt.json").read_text(encoding="utf-8"))
if not (receipt.get("network_isolated") is True and receipt.get("pip_check") == "pass"
        and receipt.get("smoke_imports") == ["psycopg"]
        and receipt.get("packages") == {
            "psycopg": "3.3.3", "psycopg-binary": "3.3.3", "typing-extensions": "4.16.0"}):
    raise SystemExit("receipt differs from the expected offline proof")
print("Installed import proved; inspect proof-run/approved-receipt.json locally.")
PY
