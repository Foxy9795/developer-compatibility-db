#!/bin/sh
# Offline incumbent comparison on locally built Windows-marked wheels.
set -eu
cd "$(dirname "$0")/.."
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
mkdir "$d/wheels"
python - "$d" <<'PY'
import sys
from pathlib import Path
from examples.make_demo import wheel
d = Path(sys.argv[1])
wheel(d / "wheels", "relay-app", dep='relay-win>=1; sys_platform == "win32"')
wheel(d / "wheels", "relay-win", tag="cp312-cp312-win_amd64")
(d / "requirements.in").write_text("relay-app==1.0\n")
PY
python -c 'import sys; assert sys.version_info[:2] == (3, 12), "Use Python 3.12 for this benchmark"'
python -m pip --version
uv --version
python -m pip --isolated download --disable-pip-version-check --only-binary=:all: \
    --platform win_amd64 --implementation cp --abi cp312 --python-version 3.12 \
    --no-index --find-links "$d/wheels" --dest "$d/pip" -r "$d/requirements.in"
printf '\npip artifacts:\n'
ls "$d/pip"
printf '\nuv pins:\n'
uv --offline --no-config pip compile --python "$(command -v python)" \
    --python-platform x86_64-pc-windows-msvc --only-binary :all: \
    --no-index --find-links "$d/wheels" --no-header "$d/requirements.in"
