#!/usr/bin/env bash
set -euo pipefail
relay=${RELAY:-env/bin/wheel-relay}
for case in complete incomplete; do
  python3 carrier.py pack "$case.bundle.zip" "$case"
  ./local-oci-handoff "$case.bundle.tar" "$case.received.tar" "$case.oci"
  python3 carrier.py unpack "$case.received.zip" "$case"
  cmp "$case.bundle.tar" "$case.received.tar"
  sha256sum "$case.bundle.tar" "$case.received.tar"
  for route in bundle received; do
    "$relay" verify --bundle "$case.$route.zip" --trusted-lock "$case.lock.json" --trusted-target target.json > "$case.$route.verify.json"
    rc=0
    "$relay" check-deps --bundle "$case.$route.zip" --trusted-lock "$case.lock.json" --marker-env markers.json > "$case.$route.deps.json" 2> "$case.$route.deps.stderr" || rc=$?
    if [[ "$case" == complete ]]; then
      test "$rc" -eq 0
    else
      test "$rc" -eq 1
      test ! -s "$case.$route.deps.json"
      printf '%s\n' 'FAILED: Target dependency metadata check failed: example-relay-root: missing required example-relay-leaf==1.0; python_version >= "3.11"' | cmp - "$case.$route.deps.stderr"
    fi
    printf '%s %s dependency-audit exit %s\n' "$case" "$route" "$rc"
  done
  cmp "$case.bundle.verify.json" "$case.received.verify.json"
  cmp "$case.bundle.deps.json" "$case.received.deps.json"
  cmp "$case.bundle.deps.stderr" "$case.received.deps.stderr"
done
python3 - <<'PY'
import json
from pathlib import Path
report=json.loads(Path('complete.received.deps.json').read_text())
assert type(report['wheels']) is int and report['wheels'] == 2
assert type(report['active_dependency_edges']) is int and report['active_dependency_edges'] == 1
assert report['status'] == 'pass'
assert report['scope'] == 'base-metadata-only'
assert report['runtime_proven'] is False
print(report)
PY
cat incomplete.received.deps.stderr
