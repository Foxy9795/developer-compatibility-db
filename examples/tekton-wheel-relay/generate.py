"""Generate two synthetic, namespace-contained Tekton PipelineRuns for Wheel Relay 0.2.0."""
import argparse
import base64
import json
from pathlib import Path
import re
import subprocess
import sys

VERSION = "0.2.0"
TOOL = ["wheel-relay"]


def relay(*args, expected=0):
    result = subprocess.run([*TOOL, *args], capture_output=True, text=True)
    if result.returncode != expected:
        raise ValueError(f"unexpected exit {result.returncode}: {result.args!r}\n{result.stderr}")
    return result.stdout if not expected else result.stderr


def obj(kind, name, namespace, **values):
    return dict(apiVersion="v1" if kind in {"ConfigMap", "ServiceAccount"} else "tekton.dev/v1",
                kind=kind, metadata={"namespace": namespace, "name": name}, **values)


def config_map(name, root, namespace):
    files = sorted(x for x in root.rglob("*") if x.is_file())
    mappings = [(f"file-{idx}", f.relative_to(root).as_posix(), f.read_bytes())
                for idx, f in enumerate(files)]
    if sum(len(b) for _, _, b in mappings) > 256_000:
        raise ValueError("ConfigMap fixture is intentionally tiny")
    cm = obj("ConfigMap", name, namespace, immutable=True,
             binaryData={key: base64.b64encode(b).decode() for key, _, b in mappings})
    return cm, [{"key": key, "path": filename} for key, filename, _ in mappings]


def stage_and_check(namespace, case, image, bundle, trust):
    name = f"wheel-relay-{case}"
    cm_bundle, items_bundle = config_map(name+"-bundle", bundle, namespace)
    cm_trust, items_trust = config_map(name+"-trust", trust, namespace)
    task = obj("Task", name, namespace, spec={
        "volumes": [
            {"name": "fixture-bundle", "configMap": {"name": name+"-bundle", "items": items_bundle}},
            {"name": "fixture-trust", "configMap": {"name": name+"-trust", "items": items_trust}},
            {"name": "stage", "emptyDir": {"sizeLimit": "10Mi"}},
        ],
        "steps": [
            {"name": "stage-fixture", "image": image,
             "volumeMounts": [
                 {"name": "fixture-bundle", "mountPath": "/fixture/bundle", "readOnly": True},
                 {"name": "fixture-trust", "mountPath": "/fixture/trust", "readOnly": True},
                 {"name": "stage", "mountPath": "/audit-input"}],
             "script": """#!/bin/sh
set -eu
mkdir /audit-input/bundle /audit-input/trust
# ConfigMap's atomic-writer symlinks are expected; only stage these immutable,
# synthetic, namespaced fixture ConfigMaps, not arbitrary user-controlled trees.
cp -RL /fixture/bundle/* /audit-input/bundle/
cp -L /fixture/trust/trusted-lock.json /fixture/trust/markers.json /audit-input/trust/
test "$(wheel-relay --version)" = '0.2.0'
""" },
            {"name": "check-dependencies", "image": image,
             "volumeMounts": [{"name": "stage", "mountPath": "/audit-input", "readOnly": True}],
             "script": """#!/bin/sh
set -eu
exec wheel-relay check-deps --bundle /audit-input/bundle \\
  --trusted-lock /audit-input/trust/trusted-lock.json \\
  --marker-env /audit-input/trust/markers.json
""" }]
    })
    pipeline = obj("Pipeline", name, namespace,
                   spec={"tasks": [{"name": "audit", "taskRef": {"name": name}}]})
    run = obj("PipelineRun", name, namespace, spec={
        "pipelineRef": {"name": name},
        "taskRunTemplate": {"serviceAccountName": "wheel-relay-test",
                            "podTemplate": {"securityContext":
                                            {"runAsUser": 1000, "runAsGroup": 1000, "fsGroup": 1000}}},
        "timeouts": {"pipeline": "8m"},
    })
    return cm_bundle, cm_trust, task, pipeline, run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo-helper", type=Path, required=True,
                        help="examples/make_demo.py from Wheel Relay 0.2.0")
    parser.add_argument("--module-source", type=Path,
                        help="stable Wheel Relay source parent, instead of installed wheel-relay")
    parser.add_argument("--runner-image", required=True)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--out", required=True, type=Path)
    a = parser.parse_args()
    if not re.fullmatch(r"wheel-relay-e2e-[a-z0-9][a-z0-9-]{0,39}", a.namespace) or a.namespace.endswith("-"):
        parser.error("use a fresh namespace named wheel-relay-e2e-<unique suffix>")
    if not re.fullmatch(r"[a-zA-Z0-9.:/_-]+@sha256:[a-f0-9]{64}", a.runner_image):
        parser.error("pass a reviewed runner image reference pinned by sha256 digest")
    if not a.demo_helper.is_file():
        parser.error("demo helper is missing")
    if a.module_source:
        import os
        os.environ["PYTHONPATH"] = str(a.module_source.resolve())
        TOOL[:] = [sys.executable, "-B", "-m", "wheel_relay"]
    if relay("--version").strip() != VERSION:
        parser.error("Wheel Relay must be 0.2.0")
    o = a.out.resolve()
    o.mkdir()
    f = o/"fixture"
    subprocess.run([sys.executable, "-B", str(a.demo_helper.resolve()), str(f)], check=True)
    relay("target", "--output", f/"target.json")
    relay("marker-env", "--output", f/"markers.json")
    resources = [obj("ServiceAccount", "wheel-relay-test", a.namespace,
                     automountServiceAccountToken=False)]
    runs = []
    for case in ("complete", "incomplete"):
        d = o/case
        d.mkdir()
        trust, bundle = d/"trust", d/"bundle"
        trust.mkdir()
        (trust/"markers.json").write_bytes((f/"markers.json").read_bytes())
        lock = json.loads((f/"trusted-lock.json").read_text())
        if case == "incomplete":
            lock["packages"] = [p for p in lock["packages"] if p["name"] == "relay-demo-app"]
        trusted = trust/"trusted-lock.json"
        trusted.write_text(json.dumps(lock) + "\n")
        relay("bundle", "--wheelhouse", f/"wheelhouse", "--lock", trusted,
              "--target", f/"target.json", "--output", bundle)
        print(case, relay("verify", "--bundle", bundle, "--trusted-lock", trusted).strip())
        args = ["check-deps", "--bundle", bundle, "--trusted-lock", trusted,
                "--marker-env", trust/"markers.json"]
        if case == "complete":
            receipt = json.loads(relay(*args))
            if receipt["runtime_proven"] is not False or receipt["active_dependency_edges"] != 1:
                raise ValueError(f"unexpected receipt: {receipt!r}")
        else:
            stderr = relay(*args, expected=1)
            if "missing required relay-demo-dep==1.0" not in stderr:
                raise ValueError(f"the wrong condition failed: {stderr}")
        print(case, "metadata control passed")
        *specs, run = stage_and_check(a.namespace, case, a.runner_image, bundle, trust)
        resources.extend(specs)
        runs.append(run)

    for name, items in (("resources", resources), ("runs", runs)):
        (o/(name+".json")).write_text(json.dumps(
            {"apiVersion": "v1", "kind": "List", "items": items}, indent=2) + "\n")


if __name__ == "__main__":
    main()

