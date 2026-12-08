"""Inject a tiny verified runtime ConfigMap into the generated synthetic tasks."""
import json
from pathlib import Path
import sys
from generate import config_map


def patch(resources, wheels, ns):
    if sorted(p.name for p in wheels.iterdir()) != [
        "packaging-25.0-py3-none-any.whl", "wheel_relay-0.2.0-py3-none-any.whl"
    ]:
        raise ValueError("expected exact runtime wheel file set")
    cm, files = config_map("relay-tool-wheels", wheels, ns)
    for task in (item for item in resources["items"] if item["kind"] == "Task"):
        staged, audit = task["spec"]["steps"]
        assert staged["name"] == "stage-fixture" and audit["name"] == "check-dependencies"
        task["spec"]["volumes"].append({"name": "relay-tool-wheels", "configMap": {
            "name": "relay-tool-wheels", "items": files}})
        staged["volumeMounts"].append({
            "name": "relay-tool-wheels", "mountPath": "/fixture/runtime", "readOnly": True})
        prefix = """#!/bin/sh
set -eu
export HOME=/tmp
mkdir /audit-input/runtime /audit-input/local-wheels
cp -L /fixture/runtime/*.whl /audit-input/local-wheels/
python -m pip --disable-pip-version-check install --no-index --no-deps --no-cache-dir --target /audit-input/runtime /audit-input/local-wheels/*.whl
export PYTHONPATH=/audit-input/runtime
"""
        staged["script"] = prefix + staged["script"].split("set -eu\n", 1)[1].replace(
            "wheel-relay --version", "python -m wheel_relay --version")
        audit["script"] = audit["script"].replace(
            "exec wheel-relay", "export PYTHONPATH=/audit-input/runtime\nexec python -m wheel_relay")
    resources["items"].insert(0, cm)
    return resources


if __name__ == "__main__":
    f, wheels, namespace = sys.argv[1:]
    path = Path(f)
    result = patch(json.loads(path.read_text()), Path(wheels), namespace)
    path.write_text(json.dumps(result, indent=2) + "\n")
