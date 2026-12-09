# Verify a Wheel Relay 0.2.0 delivery

A bundle can satisfy its exact trusted lock and still omit an active dependency if that lock is incomplete. This fixture shows both outcomes without using any private package data or installing either fixture wheel.

## Prepare the verifier

Use Python 3.11 or later and a fresh virtual environment. Download `wheel_relay-0.2.0-py3-none-any.whl` from the [Wheel Relay 0.2.0 GitHub release](https://github.com/Foxy9795/developer-compatibility-db/releases/tag/wheel-relay-v0.2.0) and compare its SHA‑256 with the [release's asset digests](https://github.com/Foxy9795/developer-compatibility-db/releases/expanded_assets/wheel-relay-v0.2.0): `420a055a7ed58ab849a5f836f8042b38d2fc3d8d4cd9d2ac6641a80518b178b5`. This is a GitHub release asset, not a requirement that assumes a registry publication. In the directory with the verified wheel, run:

```sh
python -m pip install ./wheel_relay-0.2.0-py3-none-any.whl
wheel-relay --version
```

The version should be `0.2.0`. This installation may fetch the separate `packaging>=24` dependency.

### Prepare an offline verifier

The GitHub wheel alone cannot be installed in a fresh offline environment. Before disconnecting, put the verified Wheel Relay wheel and an independently trusted, target-compatible `packaging>=24` wheel from your approved index in a directory named `wheels`. Transfer both files to the offline machine. With the offline virtual environment active, run from the parent directory:

```sh
python -m pip --isolated install --no-index --find-links ./wheels ./wheels/wheel_relay-0.2.0-py3-none-any.whl
wheel-relay --version
```

If pip reports `No matching distribution found for packaging>=24`, check that the `wheels` directory contains a compatible packaging wheel. No index access is needed to run the checks below once installed.

## Check a complete and an incomplete delivery

Save the [0.2.0 fixture generator](https://raw.githubusercontent.com/Foxy9795/developer-compatibility-db/8b36922a73731208a07dd074ff0c59f042e5eb5e/tools/wheel-relay/examples/make_demo.py) from the tagged source as `make_demo.py` in a fresh scratch directory. Run the following there with the virtual environment active (POSIX shell):

```sh
python make_demo.py fixture
wheel-relay target --output target.json
wheel-relay marker-env --output markers.json
wheel-relay bundle --wheelhouse fixture/wheelhouse --lock fixture/trusted-lock.json --target target.json --output complete
wheel-relay verify --bundle complete --trusted-lock fixture/trusted-lock.json
wheel-relay check-deps --bundle complete --trusted-lock fixture/trusted-lock.json --marker-env markers.json

python - <<'PYTHON'
import json
from pathlib import Path

lock = json.loads(Path("fixture/trusted-lock.json").read_text(encoding="utf-8"))
lock["packages"] = [row for row in lock["packages"] if row["name"] == "relay-demo-app"]
assert len(lock["packages"]) == 1
Path("incomplete-lock.json").write_text(json.dumps(lock), encoding="utf-8")
PYTHON

wheel-relay bundle --wheelhouse fixture/wheelhouse --lock incomplete-lock.json --target target.json --output incomplete
wheel-relay verify --bundle incomplete --trusted-lock incomplete-lock.json
wheel-relay check-deps --bundle incomplete --trusted-lock incomplete-lock.json --marker-env markers.json
```

The complete bundle passes both checks: the dependency receipt has two wheels, one active dependency edge and `runtime_proven: false`. The incomplete bundle passes `verify`, because it honestly contains everything in its one-entry lock, but the last command exits 1 and identifies the missing `relay-demo-dep==1.0`. The incomplete lock is only a negative control. Do not derive production trust evidence from a possibly incomplete delivery.

For a real cross-platform workflow, collect `target` and `marker-env` from the intended target interpreter, then move them to the packing machine with your normal trusted process. Marker documents can contain OS and kernel details; review them before sharing. See the [0.2.0 dependency-audit guide](https://github.com/Foxy9795/developer-compatibility-db/blob/wheel-relay-v0.2.0/tools/wheel-relay/docs/target-dependency-audit.md) for marker handling. This audit checks declared base dependencies, not extras, runtime imports, or a real application installation. Keep target-side proof and workload tests.
